"""Interrupteurs : pilotage réel et fonctions."""
from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory

from .entite import EntiteMaison

PARALLEL_UPDATES = 0
INTERRUPTEURS = ("pilotage_reel", "protection", "isolation", "aeration", "message_creneau", "message_ouvrir", "message_fermer")


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([Interrupteur(entry.runtime_data, cle) for cle in INTERRUPTEURS])


class Interrupteur(EntiteMaison, SwitchEntity):
    def __init__(self, coordinateur, cle):
        super().__init__(coordinateur, cle)
        self.cle = cle
        if cle != "pilotage_reel":
            self._attr_entity_category = EntityCategory.CONFIG

    @property
    def is_on(self):
        return bool(self.coordinateur.reglage(self.cle))

    async def async_turn_on(self, **kwargs):
        self.coordinateur.regler(self.cle, True)

    async def async_turn_off(self, **kwargs):
        self.coordinateur.regler(self.cle, False)
