"""One update entity for each component of the house (docs/updates.md).

The versions come from:
  - the report that .github/workflows/updates.yaml publishes: everything pinned
    in git, and the rules of config/updates.toml;
  - HA's device registry: the ESPHome boards and the Echos;
  - Matter's public ledger (DCL): the firmware of the Matter devices;
  - .dsm-updates.json, which backup/dsm-updates.sh writes every night;
  - .deployed-commit, which scripts/deploy.sh writes: a commit and its time.

It only reports. Nothing here installs an update.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta
import json
import logging
from pathlib import Path
import re

from homeassistant.components.matter.helpers import get_node_from_device_entry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.discovery import async_load_platform
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.typing import ConfigType
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

DOMAIN = "eltaller_updates"
CONFIG_SCHEMA = cv.empty_config_schema(DOMAIN)
_LOGGER = logging.getLogger(__name__)

REPO = "https://github.com/Thunkar/eltaller-automation"
REPORT = "https://raw.githubusercontent.com/Thunkar/eltaller-automation/updates-report/updates.json"
LEDGER = "https://on.dcl.csa-iot.org/dcl/model/versions"
STALE = timedelta(days=2)
# sw_version of a board built here: "2026.11.2 (2026-12-07 11:50:53 +0000)".
# Of an Echo: "2026.12.22.184047 (ESPHome 2026.11.2)".
BUILT_HERE = re.compile(r"(\d{4}\.\d+\.\d+\w*) \(\d{4}-")
HASSMIC = re.compile(r"([\d.]+)\S* \(ESPHome ")


@dataclass
class Component:
    """Something with a version."""

    name: str
    group: str
    installed: str | None
    latest: str | None
    url: str | None = None
    note: str | None = None
    files: list[str] = field(default_factory=list)


def _numbers(version: str) -> list[int]:
    return [int(n) for n in re.findall(r"\d+", version)]


def _dsm_latest(answer: str, installed: str) -> str:
    """Return the version that DSM offers, or the installed one if there is none.

    The answer is what synowebapi prints: a line about the call, then JSON. Raise
    an error unless it says clearly that Synology was asked and what it offers.
    """
    if not (start := re.search(r"^\{", answer, re.M)):
        raise ValueError("no JSON")
    data = json.JSONDecoder().raw_decode(answer, start.start())[0]["data"]
    # An update of this DSM version, then a newer DSM version.
    for offer in (data["update"], data.get("promotion") or {"available": False, "rss_result": "success"}):
        if offer["rss_result"] != "success" or not isinstance(offer["available"], bool):
            raise ValueError("the check failed")
        if offer["available"]:
            version = offer["version"].removeprefix("DSM ")
            if _numbers(version) > _numbers(installed):
                return version
    return installed


class UpdatesCoordinator(DataUpdateCoordinator[dict[str, Component]]):
    """Collects the components. A source that fails keeps its last result."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Check every hour."""
        super().__init__(hass, _LOGGER, config_entry=None, name=DOMAIN, update_interval=timedelta(hours=1))
        self.problems: list[str] = []
        self.complete = False
        self.report: dict = {}
        self._last: dict[str, dict[str, Component]] = {}
        self._ledger: dict[tuple[int, int], tuple[date, str | None, int]] = {}

    async def _async_update_data(self) -> dict[str, Component]:
        self.problems = []
        self.complete = True
        sources = {
            "Report": self._from_report,
            "Deployed commit": self._from_deploy,
            "ESPHome": self._from_esphome,
            "Matter": self._from_matter,
            "DSM": self._from_dsm,
        }
        for name, source in sources.items():
            try:
                self._last[name] = await source()
            except Exception as err:  # noqa: BLE001 - one source must not stop the others
                _LOGGER.warning("%s: %r", name, err)
                self.problems.append(f"{name}: could not be read ({type(err).__name__}: {err})")
                self.complete = False
        self._check_integrations()
        return {key: c for found in self._last.values() for key, c in found.items()}

    async def _get(self, url: str) -> dict:
        async with async_get_clientsession(self.hass).get(url, timeout=30) as response:
            response.raise_for_status()
            return json.loads(await response.text())

    async def _read(self, name: str) -> str:
        return await self.hass.async_add_executor_job(Path(self.hass.config.path(name)).read_text)

    async def _from_report(self) -> dict[str, Component]:
        """Everything pinned in git, and the manual reviews."""
        self.report = report = await self._get(REPORT)
        if dt_util.utcnow() - dt_util.parse_datetime(report["generated"], raise_on_error=True) > STALE:
            self.problems.append(f"Report: made on {report['generated'][:10]}. See {REPO}/actions/workflows/updates.yaml")
        self.problems += report["problems"]

        found = {
            i["id"]: Component(i["name"], i["group"], i["installed"], i["latest"], i["url"], i["note"], i["files"])
            for i in report["items"]
        }
        for key, item in report["manual"].items():
            due = date.fromisoformat(item["reviewed"]) + timedelta(days=item["days"])
            reviewed = f"reviewed {item['reviewed']}"
            late = dt_util.now().date() >= due
            found[f"manual_{key.replace('-', '_')}"] = Component(
                item["name"], "manual", reviewed, f"review due {due}" if late else reviewed, None, item["how"],
            )
        return found

    async def _from_deploy(self) -> dict[str, Component]:
        """This repo: what the NAS runs against main."""
        deployed, deployed_time = (await self._read(".deployed-commit")).split()
        commit, commit_time = self.report["commit"].split()
        if int(commit_time) <= int(deployed_time):  # the report is older than the deploy
            commit = deployed
        return {
            "stack": Component(
                "This repo, on the NAS", "stack", deployed, commit,
                f"{REPO}/compare/{deployed.removesuffix('+local')}...main", "Run scripts/deploy.sh",
            )
        }

    def _devices(self, domain: str) -> list[dr.DeviceEntry]:
        registry = dr.async_get(self.hass)
        return [
            device
            for entry in self.hass.config_entries.async_entries(domain)
            for device in dr.async_entries_for_config_entry(registry, entry.entry_id)
            if not device.disabled_by
        ]

    async def _from_esphome(self) -> dict[str, Component]:
        """The boards against the ESPHome image, the Echos against hassmic."""
        image = next(i for i in self.report["items"] if i["id"] == "service_esphome")
        hassmic = self.report["firmware"]["hassmic"]
        found = {}
        for device in self._devices("esphome"):
            name, version = device.name_by_user or device.name, device.sw_version or ""
            if match := BUILT_HERE.match(version):
                found[f"esphome_{device.id}"] = Component(
                    name, "device", match[1], image["installed"], image["url"], "Run scripts/flash-esphome.sh",
                )
            elif match := HASSMIC.match(version):
                newer = _numbers(hassmic["latest"]) > _numbers(match[1])
                found[f"esphome_{device.id}"] = Component(
                    name, "device", match[1], hassmic["latest"].removeprefix("v") if newer else match[1],
                    hassmic["url"], hassmic["note"],
                )
            else:
                self.problems.append(f"{name}: its ESPHome version is not one we know ({version or 'none'})")
        return found

    async def _from_matter(self) -> dict[str, Component]:
        """The firmware of each Matter model against Matter's ledger."""
        models: dict[tuple, list[str]] = {}
        for device in self._devices("matter"):
            name = device.name_by_user or device.name
            if (node := get_node_from_device_entry(self.hass, device)) and (info := node.device_info):
                # HA's device page shows the label too, before the name.
                model = f"{info.vendorName} {info.productLabel or info.productName}"
                key = (info.vendorID, info.productID, info.softwareVersion, model, info.softwareVersionString)
                models.setdefault(key, []).append(name)
            else:
                self.problems.append(f"{name}: the Matter server does not know it")
        found = {}
        for (vendor, product, number, model, version), names in models.items():
            latest, latest_number = await self._ledger_version(vendor, product)
            found[f"matter_{vendor}_{product}_{number}"] = Component(
                f"{model} ({len(names)} device{'s' if len(names) > 1 else ''})", "device", version,
                latest if latest_number > number else version if latest_number else None,
                None, ", ".join(sorted(names)),
            )
        return found

    async def _ledger_version(self, vendor: int, product: int) -> tuple[str | None, int]:
        """Return the newest valid version (its name and number), asked once a day."""
        today = dt_util.now().date()
        if (known := self._ledger.get((vendor, product))) and known[0] == today:
            return known[1:]
        newest: tuple[str | None, int] = (None, 0)
        url = f"{LEDGER}/{vendor}/{product}"
        async with async_get_clientsession(self.hass).get(url, timeout=30) as response:
            if response.status != 404:  # 404: the ledger does not have the model
                response.raise_for_status()
                numbers = json.loads(await response.text())["modelVersions"]["softwareVersions"]
                for number in sorted(numbers, reverse=True):
                    version = (await self._get(f"{url}/{number}"))["modelVersion"]
                    if version["softwareVersionValid"]:
                        newest = version["softwareVersionString"], number
                        break
        self._ledger[vendor, product] = (today, *newest)
        return newest

    async def _from_dsm(self) -> dict[str, Component]:
        """DSM and its packages."""
        dsm = json.loads(await self._read(".dsm-updates.json"))
        if dt_util.utcnow() - dt_util.utc_from_timestamp(dsm["checked"]) > STALE:
            self.problems.append("DSM: its nightly check stopped (backup/dsm-updates.sh)")
        try:
            latest = _dsm_latest(dsm["dsm_check"], dsm["dsm"])
        except (ValueError, KeyError, TypeError, AttributeError):
            latest = None
            self.problems.append(f"DSM: its answer is not one we know ({' '.join(dsm['dsm_check'].split())[:400]})")
        found = {
            "dsm": Component("DSM", "nas", dsm["dsm"], latest, None, "DSM: Control Panel, Update & Restore"),
        }
        newer = {p["id"]: p["version"] for p in dsm["updates"] if not p["beta"]}
        for package, version in dsm["packages"].items():
            found[f"dsm_{package.lower().replace('.', '_')}"] = Component(
                package, "nas", version, newer.get(package, version), None, "DSM: Package Center",
            )
        return found

    def _check_integrations(self) -> None:
        """Report each integration that nothing tracks."""
        if not (rules := self.report.get("integrations")):
            return
        known = {domain for rule in rules.values() for domain in rule}
        domains = {e.domain for e in self.hass.config_entries.async_entries(include_ignore=False, include_disabled=False)}
        self.problems += [
            f"Untracked: the integration {d} has no rule in config/updates.toml" for d in sorted(domains - known)
        ]
        tracked = {
            e.platform
            for e in er.async_get(self.hass).entities.values()
            if e.domain == Platform.UPDATE and not e.disabled_by
        }
        self.problems += [
            f"Untracked: {d} has no enabled update entity" for d in sorted(domains & set(rules["entity"]) - tracked)
        ]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Start when every integration has its devices."""
    coordinator = hass.data[DOMAIN] = UpdatesCoordinator(hass)

    async def start(hass: HomeAssistant) -> None:
        await coordinator.async_refresh()
        for platform in (Platform.UPDATE, Platform.SENSOR):
            await async_load_platform(hass, platform, DOMAIN, {}, config)

    async_at_started(hass, start)
    return True
