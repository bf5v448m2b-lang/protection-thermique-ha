"""Protection thermique : garde la maison fraîche en fermant les volets seulement quand le soleil serait de trop."""
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.storage import Store

from . import maison
from .const import DOMAIN, PLATEFORMES, TITRE, VERSION_MEMOIRE
from .coordinateur import Coordinateur


async def async_setup_entry(hass, entry):
    coordinateur = entry.runtime_data = Coordinateur(hass, entry)
    # L'appareil « maison » d'abord : ceux des pièces s'y rattachent.
    coordinateur.appareil = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, entry.entry_id)}, name=TITRE,
        entry_type=dr.DeviceEntryType.SERVICE).id
    entry.async_on_unload(coordinateur.async_arreter)
    await coordinateur.async_demarrer()
    await hass.config_entries.async_forward_entry_setups(entry, PLATEFORMES)
    entry.async_on_unload(entry.add_update_listener(_sur_modification))
    return True


async def _sur_modification(hass, entry):
    """Un réglage ou une limite : rien à recharger. Une pièce, une fenêtre ou la météo : rechargement."""
    if maison.signature(entry) == entry.runtime_data.signature:
        entry.runtime_data.sur_reglage()
    else:
        await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass, entry):
    return await hass.config_entries.async_unload_platforms(entry, PLATEFORMES)


async def async_remove_entry(hass, entry):
    """L'intégration est retirée : sa mémoire aussi."""
    await Store(hass, VERSION_MEMOIRE, DOMAIN).async_remove()
