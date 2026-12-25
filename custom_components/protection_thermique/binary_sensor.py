"""Aérer : par pièce, et « C'est le moment d'aérer » pour la maison (vérifié sur les mesures)."""
from homeassistant.components.binary_sensor import BinarySensorEntity

from .entite import EntiteAeration, EntitePiece, ajouter_par_piece

PARALLEL_UPDATES = 0


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([MomentAerer(entry.runtime_data, "moment_aerer")])
    ajouter_par_piece(entry, async_add_entities, lambda c, p: Aerer(c, p, "aerer"))


class MomentAerer(EntiteAeration, BinarySensorEntity):
    @property
    def is_on(self):
        return self.coordinateur.creneau_ouvert


class Aerer(EntitePiece, BinarySensorEntity):
    @property
    def available(self):
        return self.resultat.get("mesure") is not None

    @property
    def is_on(self):
        return self.coordinateur.memoire["pieces"][self.piece].get("avis") == "ouvrir"
