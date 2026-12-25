"""Heures réglables : première réouverture du matin, annonce du créneau d'aération."""
from homeassistant.components.time import TimeEntity
from homeassistant.const import EntityCategory
from homeassistant.util import dt as dt_util

from .entite import EntiteMaison

PARALLEL_UPDATES = 0


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([Heure(entry.runtime_data, cle) for cle in ("ouverture", "heure_annonce")])


class Heure(EntiteMaison, TimeEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinateur, cle):
        super().__init__(coordinateur, cle)
        self.cle = cle

    @property
    def native_value(self):
        return dt_util.parse_time(str(self.coordinateur.reglage(self.cle)))

    async def async_set_value(self, value):
        self.coordinateur.regler(self.cle, value.strftime("%H:%M"))
