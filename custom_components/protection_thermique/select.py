"""Priorité : lumière, équilibre ou fraîcheur."""
from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory

from . import coeur
from .entite import EntiteMaison

PARALLEL_UPDATES = 0


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([Priorite(entry.runtime_data, "priorite")])


class Priorite(EntiteMaison, SelectEntity):
    _attr_options = list(coeur.PRIORITES)
    _attr_entity_category = EntityCategory.CONFIG

    @property
    def current_option(self):
        return self.coordinateur.reglage("priorite")

    async def async_select_option(self, option):
        self.coordinateur.regler("priorite", option)
