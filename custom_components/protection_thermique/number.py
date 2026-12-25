"""Limite de température de chaque pièce."""
from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.const import EntityCategory, UnitOfTemperature

from .const import LIMITE_MAX, LIMITE_MIN
from .entite import EntitePiece, ajouter_par_piece

PARALLEL_UPDATES = 0


async def async_setup_entry(hass, entry, async_add_entities):
    ajouter_par_piece(entry, async_add_entities, lambda c, p: Limite(c, p, "limite"))


class Limite(EntitePiece, NumberEntity):
    _attr_device_class = NumberDeviceClass.TEMPERATURE
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_native_min_value = LIMITE_MIN
    _attr_native_max_value = LIMITE_MAX
    _attr_native_step = 0.5
    _attr_mode = NumberMode.BOX

    @property
    def native_value(self):
        return self.coordinateur.limite(self.piece)

    async def async_set_native_value(self, value):
        self.coordinateur.regler_limite(self.piece, value)
