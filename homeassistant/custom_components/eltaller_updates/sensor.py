"""What keeps the Updates page from being complete."""

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant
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
    """Add the one sensor."""
    async_add_entities([Problems(hass.data[DOMAIN])])


class Problems(CoordinatorEntity[UpdatesCoordinator], SensorEntity):
    """The number of problems, with the list in an attribute."""

    _attr_name = "Update tracking problems"
    _attr_unique_id = "problems"
    _attr_icon = "mdi:package-variant-remove"
    _attr_native_unit_of_measurement = "problems"

    @property
    def available(self) -> bool:
        """Always: a failed source is one of the problems."""
        return True

    @property
    def native_value(self) -> int:
        """Return how many there are."""
        return len(self.coordinator.problems)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return them, and the report's time."""
        return {"problems": self.coordinator.problems, "report": self.coordinator.report.get("generated")}
