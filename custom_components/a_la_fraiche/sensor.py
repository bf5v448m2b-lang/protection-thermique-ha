"""Capteurs : état général avec le journal, et maximum prévu de chaque pièce."""
from datetime import timedelta

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import UnitOfTemperature
from homeassistant.util import dt as dt_util

from .entite import EntiteAeration, EntiteMaison, EntitePiece, ajouter_par_piece

PARALLEL_UPDATES = 0


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([Etat(entry.runtime_data, "etat"), HeureAeration(entry.runtime_data, "aerer_debut", "debut"),
                        HeureAeration(entry.runtime_data, "aerer_fin", "fin")])
    ajouter_par_piece(entry, async_add_entities, lambda c, p: MaximumPrevu(c, p, "maximum_prevu"))


class Etat(EntiteMaison, SensorEntity):
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["simulation", "reel"]
    _unrecorded_attributes = frozenset({"journal", "volets", "sans_commande"})

    @property
    def native_value(self):
        return "reel" if self.coordinateur.reel else "simulation"

    @property
    def extra_state_attributes(self):
        c = self.coordinateur
        return {"sans_commande": list(c.sans_commande), "volets": {c.nom(e): r for e, r in c.raisons.items()},
                "journal": list(c.memoire["journal"])}


class HeureAeration(EntiteAeration, SensorEntity):
    """Début ou fin du créneau d'aération ; inconnu s'il n'y a rien à faire."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, coordinateur, cle, bord):
        super().__init__(coordinateur, cle)
        self.bord = bord

    @property
    def native_value(self):
        creneau = self.creneau
        return None if creneau is None else dt_util.utc_from_timestamp(creneau[self.bord])


class MaximumPrevu(EntitePiece, SensorEntity):
    """Température la plus haute attendue sur deux jours : volets ouverts en simulation, protection comprise en réel."""

    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_suggested_display_precision = 1
    _unrecorded_attributes = frozenset({"volets_a_fermer", "raison"})

    @property
    def native_value(self):
        c = self.coordinateur
        valeur = self.resultat.get("avec" if c.reel and c.reglage("protection") else "sans")
        return None if valeur is None else round(valeur, 1)

    @property
    def extra_state_attributes(self):
        r = self.resultat
        if not r:
            return None
        heures = []
        for volet, blocs in r["prevus"].items():
            for debut, fin in blocs:
                heures.append({"volet": self.coordinateur.nom(volet), "de": self._heure(debut), "a": self._heure(fin)})
        heures.sort(key=lambda x: x["de"])
        return {"sans_protection": None if r["sans"] is None else round(r["sans"], 1),
                "avec_protection": None if r["avec"] is None else round(r["avec"], 1),
                "volets_a_fermer": heures, "raison": r["raison"]}

    def _heure(self, heures):
        """Instant local, au quart d'heure (le calcul avance par demi-heures)."""
        instant = self.coordinateur.instant + timedelta(hours=heures)
        quart = 15 * 60
        return dt_util.as_local(dt_util.utc_from_timestamp(round(instant.timestamp() / quart) * quart)).isoformat(timespec="minutes")
