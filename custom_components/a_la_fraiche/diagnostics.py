"""Diagnostics : configuration, mémoire et dernier calcul, coordonnées et notifications masquées."""
from homeassistant.components.diagnostics import async_redact_data

from . import coeur, maison
from .const import ENTITE_AUTRE_PILOTE

# La météo porte souvent le nom de la commune.
A_MASQUER = {"latitude", "longitude", "notification", "meteo", "entite"}


async def async_get_config_entry_diagnostics(hass, entry):
    c = entry.runtime_data
    memoire = {k: v for k, v in c.memoire.items() if k != "dehors"}
    return async_redact_data({
        "latitude": hass.config.latitude, "longitude": hass.config.longitude,
        "options": dict(entry.options), "pieces": maison.pieces_entree(entry), "reel": c.reel,
        "autre_pilote_present": hass.states.get(ENTITE_AUTRE_PILOTE) is not None,
        "modeles": {p: dict(coeur.modele_appris(m["apprentissage"]), observations=m["apprentissage"]["n"])
                    for p, m in c.memoire["pieces"].items()},
        "resultats": c.resultats, "sans_commande": c.sans_commande, "raisons": c.raisons, "memoire": memoire}, A_MASQUER)
