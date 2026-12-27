"""The update entities. New components get one by themselves."""

from homeassistant.components.update import UpdateEntity
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import DOMAIN, UpdatesCoordinator


async def async_setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    async_add_entities: AddEntitiesCallback,
    discovery_info: DiscoveryInfoType | None = None,
) -> None:
    """Follow the coordinator's components."""
    coordinator: UpdatesCoordinator = hass.data[DOMAIN]
    added: set[str] = set()

    @callback
    def sync() -> None:
        components = coordinator.data or {}
        if new := components.keys() - added:
            async_add_entities(ComponentUpdate(coordinator, key) for key in sorted(new))
            added.update(new)
        if not coordinator.complete:
            return  # a source failed: its components are not gone
        registry = er.async_get(hass)
        for entry in list(registry.entities.values()):
            if entry.platform == DOMAIN and entry.domain == Platform.UPDATE and entry.unique_id not in components:
                registry.async_remove(entry.entity_id)
                added.discard(entry.unique_id)

    coordinator.async_add_listener(sync)
    sync()


class ComponentUpdate(CoordinatorEntity[UpdatesCoordinator], UpdateEntity):
    """One component."""

    _attr_icon = "mdi:package-variant-closed"

    def __init__(self, coordinator: UpdatesCoordinator, key: str) -> None:
        """Name it after its key, so its entity_id says what it is."""
        super().__init__(coordinator)
        self._key = key
        self._attr_unique_id = key
        self.entity_id = f"{Platform.UPDATE}.eltaller_{key}"
        self._read()

    @property
    def entity_picture(self) -> None:
        """There is no brand icon for this integration."""
        return None

    def version_is_newer(self, latest_version: str, installed_version: str) -> bool:
        """The source already compared them. Some are commits, not numbers."""
        return latest_version != installed_version

    def _read(self) -> None:
        if not (component := self.coordinator.data.get(self._key)):
            return  # about to be removed
        self._attr_name = component.name
        self._attr_title = component.name
        self._attr_installed_version = component.installed
        self._attr_latest_version = component.latest
        self._attr_release_url = component.url
        self._attr_release_summary = component.note
        self._attr_extra_state_attributes = {"group": component.group, "files": component.files}

    @callback
    def _handle_coordinator_update(self) -> None:
        self._read()
        super()._handle_coordinator_update()
