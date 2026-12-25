"""L'intégration en marche : simulation, ordres, coordination, réparations, réglages, mémoire, rechargement."""
import datetime as dt
import math

import pytest
from homeassistant.core import CoreState
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr, entity_registry as er, issue_registry as ir
from pytest_homeassistant_custom_component.common import async_fire_time_changed, async_mock_service

from custom_components.protection_thermique import diagnostics
from custom_components.protection_thermique.const import CLE_COORDINATION, DOMAIN

from .conftest import (ETAT, METEO, MIDI, NORD, OUEST, PYSCRIPT, REEL, SOLEIL_PASSE, SUD, THERMOMETRE, creer_entree, fenetre,
                       monter, passer, piece)

ACTIF = {"pilotage_reel": True}
MAXIMUM = "sensor.salon_maximum_prevu"
LIMITE = "number.salon_limite"


def cibles(appels):
    return [a.data["entity_id"] for a in appels]


async def basculer(hass, entite, service):
    await hass.services.async_call("switch", service, {"entity_id": entite}, blocking=True)
    await hass.async_block_till_done(wait_background_tasks=True)


# ------------------------------------------------------------------ simulation
async def test_simulation_par_defaut_aucun_ordre(hass, monde, freezer):
    c = await monter(hass, creer_entree())
    assert hass.states.get(REEL).state == "off" and hass.states.get(ETAT).state == "simulation"
    for _ in range(4):
        await passer(hass, freezer, c, secondes=300)
    await passer(hass, freezer, c, SOLEIL_PASSE)
    assert monde.fermer == [] and monde.ouvrir == []
    journal = hass.states.get(ETAT).attributes["journal"]
    assert len(journal) == 2                                    # une seule ligne par décision, la plus récente d'abord
    assert "Aurait rouvert « Volet sud »" in journal[0] and "Aurait fermé « Volet sud »" in journal[1]
    assert hass.data[CLE_COORDINATION]["soleil"]["reel"] is False and hass.data[CLE_COORDINATION]["ordres"] == {}
    assert "simulation" in hass.states.get(ETAT).attributes["sans_commande"][0]


async def test_maximum_prevu(hass, monde):
    await monter(hass, creer_entree())
    etat = hass.states.get(MAXIMUM)
    a = etat.attributes
    assert a["sans_protection"] > a["avec_protection"] > 25 and float(etat.state) == a["sans_protection"]
    assert a["volets_a_fermer"][0]["volet"] == "Volet sud" and a["volets_a_fermer"][0]["de"] < a["volets_a_fermer"][0]["a"]
    assert "limite 25 °C" in a["raison"]


# ------------------------------------------------------------------ pilotage réel
async def test_reel_ferme_puis_rouvre(hass, monde, freezer):
    c = await monter(hass, creer_entree(reglages=ACTIF))
    assert cibles(monde.fermer) == [SUD] and hass.states.get(ETAT).state == "reel"
    ordre = hass.data[CLE_COORDINATION]["ordres"][SUD]
    assert ordre["etat"] == "closed" and ordre["par"] == DOMAIN and ordre["h"].tzinfo is not None
    assert hass.data[CLE_COORDINATION]["soleil"] == {"par": DOMAIN, "reel": True, "pilotes": [SUD], "fermes": [SUD]}
    freezer.tick(30)
    monde.volet(SUD, "closed")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert c.memoire["volets"][SUD]["notre"] == "soleil"
    await passer(hass, freezer, c, SOLEIL_PASSE)
    assert cibles(monde.ouvrir) == [SUD] and len(monde.fermer) == 1
    assert hass.data[CLE_COORDINATION]["soleil"]["fermes"] == []


async def test_temps_froid_et_volet_non_pilote(hass, monde, freezer):
    monde.degres = 5.0
    c = await monter(hass, creer_entree([piece(fenetres=[fenetre(), fenetre(OUEST, piloter=False)])], ACTIF))
    monde.degres = 29.0
    assert monde.fermer == [] and "froid" in hass.states.get(MAXIMUM).attributes["raison"]
    await passer(hass, freezer, c, secondes=1900)               # nouvelle lecture des prévisions
    assert cibles(monde.fermer) == [SUD]                        # jamais le volet « ne pas piloter »


async def test_geste_d_une_personne_vu_par_evenement(hass, monde, freezer):
    c = await monter(hass, creer_entree(reglages=ACTIF))
    freezer.tick(30)
    monde.volet(SUD, "closed")
    await hass.async_block_till_done(wait_background_tasks=True)
    freezer.tick(1500)
    await passer(hass, freezer, c)
    monde.volet(SUD, "open")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert "manœuvré par vous" in c.memoire["journal"][0]
    await passer(hass, freezer, c, MIDI + dt.timedelta(hours=2, minutes=45))
    assert len(monde.fermer) == 1 and hass.data[CLE_COORDINATION]["soleil"]["fermes"] == []


async def test_ordre_de_redoux_n_est_pas_un_geste(hass, monde, freezer):
    c = await monter(hass, creer_entree([piece(fenetres=[fenetre(NORD, orientation=0.0)])], ACTIF))
    hass.data[CLE_COORDINATION]["ordres"][NORD] = {"h": dt.datetime.now(dt.timezone.utc), "etat": "closed",
                                                   "par": "chauffage_predictif"}
    freezer.tick(60)
    monde.volet(NORD, "closed")
    await hass.async_block_till_done(wait_background_tasks=True)
    mem = c.memoire["volets"][NORD]
    assert mem["geste"] is None and mem["notre"] is None
    await passer(hass, freezer, c, secondes=7200)
    assert monde.ouvrir == []


async def test_redoux_referme_apres_nous_on_ne_rouvre_pas(hass, monde, freezer):
    c = await monter(hass, creer_entree(reglages=ACTIF))
    freezer.tick(30)
    monde.volet(SUD, "closed")
    await hass.async_block_till_done(wait_background_tasks=True)
    freezer.tick(3600)
    hass.data[CLE_COORDINATION]["ordres"][SUD] = {"h": dt.datetime.now(dt.timezone.utc), "etat": "closed",
                                                  "par": "chauffage_predictif"}
    await passer(hass, freezer, c, SOLEIL_PASSE)
    assert monde.ouvrir == []


async def test_coordination_deja_creee_par_l_autre(hass, monde):
    commun = hass.data[CLE_COORDINATION] = {"ordres": {NORD: {"h": MIDI, "etat": "open", "par": "chauffage_predictif"}}}
    entree = creer_entree(reglages=ACTIF)
    await monter(hass, entree)
    assert hass.data[CLE_COORDINATION] is commun and set(commun["ordres"]) == {NORD, SUD} and commun["soleil"]["reel"]
    assert await hass.config_entries.async_unload(entree.entry_id)
    assert "soleil" not in commun and set(commun["ordres"]) == {NORD, SUD}


async def test_panne_d_un_volet_n_empeche_pas_les_autres(hass, monde, freezer):
    pieces = [piece(fenetres=[fenetre(SUD), fenetre(OUEST, orientation=170.0)])]
    recus = []

    async def fermer(appel):
        recus.append(appel.data["entity_id"])
        if appel.data["entity_id"] == SUD:
            raise RuntimeError("panne simulée")
    hass.services.async_register("cover", "close_cover", fermer)
    c = await monter(hass, creer_entree(pieces, ACTIF))
    assert sorted(recus) == [OUEST, SUD]
    monde.volet(OUEST, "closed")
    await passer(hass, freezer, c, secondes=185)
    assert sorted(recus) == [OUEST, SUD, SUD]                   # un seul nouvel essai
    await passer(hass, freezer, c, secondes=185)
    await passer(hass, freezer, c, secondes=3600)
    assert len(recus) == 3
    probleme = ir.async_get(hass).async_get_issue(DOMAIN, "volet_sans_reponse_exemple_sud")
    assert probleme.translation_placeholders == {"volet": "Volet sud"}
    monde.volet(SUD, "closed")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert ir.async_get(hass).async_get_issue(DOMAIN, "volet_sans_reponse_exemple_sud") is None


async def test_service_absent(hass, monde):
    hass.services.async_remove("cover", "close_cover")
    c = await monter(hass, creer_entree([piece(fenetres=[fenetre(SUD), fenetre(OUEST, orientation=170.0)])], ACTIF))
    assert c.memoire["volets"][OUEST]["ordre"] and c.memoire["volets"][SUD]["ordre"]


# ------------------------------------------------------------------ autre pilote
async def test_refus_si_un_autre_moteur_pilote(hass, monde):
    hass.states.async_set(PYSCRIPT, "reel")
    await monter(hass, creer_entree())
    with pytest.raises(ServiceValidationError):
        await basculer(hass, REEL, "turn_on")
    assert hass.states.get(REEL).state == "off"
    hass.states.async_set(PYSCRIPT, "simulation")
    await basculer(hass, REEL, "turn_on")
    assert hass.states.get(REEL).state == "on" and cibles(monde.fermer) == [SUD]


async def test_autre_moteur_devenu_reel_suspend_les_ordres(hass, monde, freezer):
    hass.states.async_set(PYSCRIPT, "simulation")
    monde.degres = 5.0
    c = await monter(hass, creer_entree(reglages=ACTIF))
    hass.states.async_set(PYSCRIPT, "reel")
    await hass.async_block_till_done(wait_background_tasks=True)
    monde.degres = 29.0
    await passer(hass, freezer, c, secondes=1900)
    assert monde.fermer == [] and hass.states.get(ETAT).state == "simulation"
    assert hass.data[CLE_COORDINATION]["soleil"]["reel"] is False
    assert ir.async_get(hass).async_get_issue(DOMAIN, "autre_pilote")


# ------------------------------------------------------------------ réglages sans rechargement
async def test_reglages_sans_rechargement(hass, monde):
    entree = creer_entree()
    c = await monter(hass, entree)
    await basculer(hass, "switch.protection_thermique_isolation_de_nuit", "turn_on")
    await basculer(hass, "switch.protection_thermique_protection_solaire", "turn_off")
    await hass.services.async_call("select", "select_option", {"entity_id": "select.protection_thermique_priorite",
                                                               "option": "fraicheur"}, blocking=True)
    await hass.services.async_call("time", "set_value", {"entity_id": "time.protection_thermique_ouverture_au_plus_tot",
                                                         "time": "07:15:00"}, blocking=True)
    await hass.services.async_call("number", "set_value", {"entity_id": LIMITE, "value": 26.5}, blocking=True)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entree.runtime_data is c
    assert entree.options["reglages"] == {"isolation": True, "protection": False, "priorite": "fraicheur", "ouverture": "07:15"}
    assert hass.states.get(LIMITE).state == "26.5" and hass.states.get("time.protection_thermique_ouverture_au_plus_tot").state == "07:15:00"
    assert hass.states.get("select.protection_thermique_priorite").state == "fraicheur"
    assert "25,5 °C" in hass.states.get(MAXIMUM).attributes["raison"]       # 26,5 moins 1 °C avec la priorité Fraîcheur


async def test_protection_eteinte(hass, monde):
    await monter(hass, creer_entree(reglages=dict(ACTIF, protection=False)))
    assert monde.fermer == [] and hass.data[CLE_COORDINATION]["soleil"]["reel"] is False


async def test_isolation_de_nuit(hass, monde, freezer):
    monde.degres = 3.0
    freezer.move_to(dt.datetime(2043, 1, 15, 15, 0, tzinfo=dt.timezone.utc))
    c = await monter(hass, creer_entree(reglages=dict(ACTIF, isolation=True)))
    assert monde.fermer == []
    await passer(hass, freezer, c, dt.datetime(2043, 1, 15, 18, 0, tzinfo=dt.timezone.utc))
    assert cibles(monde.fermer) == [SUD]
    freezer.tick(30)
    monde.volet(SUD, "closed")
    await hass.async_block_till_done(wait_background_tasks=True)
    await passer(hass, freezer, c, dt.datetime(2043, 1, 16, 7, 0, tzinfo=dt.timezone.utc))     # 8 h, avant le lever
    assert monde.ouvrir == []
    await passer(hass, freezer, c, dt.datetime(2043, 1, 16, 8, 15, tzinfo=dt.timezone.utc))
    assert cibles(monde.ouvrir) == [SUD]


# ------------------------------------------------------------------ prévisions et thermomètres
async def test_sans_previsions(hass, monde, freezer):
    monde.panne = True
    c = await monter(hass, creer_entree(reglages=ACTIF))
    registre = ir.async_get(hass)
    assert monde.fermer == [] and registre.async_get_issue(DOMAIN, "meteo_absente") is None
    assert hass.states.get(MAXIMUM).state == "unknown"
    await passer(hass, freezer, c, secondes=3 * 3600)
    assert monde.fermer == [] and registre.async_get_issue(DOMAIN, "meteo_absente")
    monde.panne = False
    await passer(hass, freezer, c, secondes=300)
    assert registre.async_get_issue(DOMAIN, "meteo_absente") is None and cibles(monde.fermer) == [SUD]


async def test_dernieres_previsions_servent_six_heures(hass, monde, freezer):
    freezer.move_to(MIDI - dt.timedelta(hours=5))
    c = await monter(hass, creer_entree())
    monde.panne = True
    await passer(hass, freezer, c, secondes=5.9 * 3600)
    assert hass.states.get(MAXIMUM).state != "unknown" and ir.async_get(hass).async_get_issue(DOMAIN, "meteo_absente")
    monde.thermometre(24.0)
    await passer(hass, freezer, c, secondes=0.2 * 3600)
    assert hass.states.get(MAXIMUM).state == "unknown"


async def test_thermometre_muet(hass, monde, freezer):
    bureau = piece("Bureau", [fenetre(OUEST, 270.0)], thermometre="sensor.exemple_bureau")
    c = await monter(hass, creer_entree([piece(), bureau]))
    cle = [p for p, d in c.pieces.items() if d["nom"] == "Bureau"][0]
    assert c.resultats[cle]["source"] == "autres" and "moyenne des autres" in c.resultats[cle]["raison"]
    monde.thermometre(68, "sensor.exemple_bureau")
    hass.states.async_set("sensor.exemple_bureau", "77", {"device_class": "temperature", "unit_of_measurement": "°F"})
    await passer(hass, freezer, c)
    assert c.resultats[cle]["temperature"] == pytest.approx(25.0) and c.resultats[cle]["source"] == "mesure"
    hass.states.async_set("sensor.exemple_bureau", "unavailable")
    await passer(hass, freezer, c, secondes=3600)
    assert c.resultats[cle]["source"] == "derniere"
    assert hass.states.get("binary_sensor.bureau_aerer").state == "unavailable"


# ------------------------------------------------------------------ aération
def nuit_fraiche(moment):
    """24 °C vers 1 h 30 du matin (heure de Paris), au plus chaud à 17 h 30."""
    heure = moment.astimezone(dt.timezone.utc).hour + 2
    return 27.5 + 7 * math.cos(2 * math.pi * (heure - 17.5) / 24)


DEHORS = "sensor.exemple_dehors"
MOMENT_AERER = "binary_sensor.protection_thermique_c_est_le_moment_d_aerer"
DEBUT, FIN = "sensor.protection_thermique_aerer_a_partir_de", "sensor.protection_thermique_aerer_jusqu_a"


async def vivre(hass, freezer, monde, c, debut, fin, dehors=None):
    """Passe toutes les 5 minutes de `debut` à `fin` (heure universelle) ; `dehors` : thermomètre extérieur."""
    moment = debut
    while moment <= fin:
        freezer.move_to(moment)
        monde.thermometre(26.0)
        if dehors:
            monde.thermometre(round(dehors(moment), 1), DEHORS)
        await passer(hass, freezer, c)
        moment += dt.timedelta(minutes=5)


def a_paris(jour, heure, minute=0):
    return dt.datetime(2043, 7, jour, heure, minute, tzinfo=dt.timezone.utc) - dt.timedelta(hours=2)


async def test_message_du_soir_puis_silence(hass, monde, freezer):
    monde.courbe = nuit_fraiche
    freezer.move_to(a_paris(15, 20, 30))
    monde.thermometre(26.0)
    entree = creer_entree(notification="notify.mobile_app_exemple", thermometre=DEHORS)
    c = await monter(hass, entree)
    await vivre(hass, freezer, monde, c, a_paris(15, 20, 30), a_paris(15, 20, 55), nuit_fraiche)
    assert monde.messages == []
    lectures = monde.lectures
    await vivre(hass, freezer, monde, c, a_paris(15, 21), a_paris(15, 21), nuit_fraiche)
    assert monde.lectures == lectures + 1                       # prévisions relues juste avant l'envoi
    assert len(monde.messages) == 1 and monde.messages[0].data["message"].startswith("Cette nuit : ouvrez à 1 h")
    debut, fin = hass.states.get(DEBUT), hass.states.get(FIN)
    assert debut.state.startswith("2043-07-15T23") and fin.state > debut.state
    a = hass.states.get(MOMENT_AERER).attributes
    assert hass.states.get(MOMENT_AERER).state == "off" and a["piece"] == "Salon" and a["gain"] > 0.5 and a["minimum_dehors"] < 22
    assert "Salon" in a["par_piece"] and "vérifié avec les mesures" in a["explication"]
    # Rechargement au milieu de la soirée : rien n'est répété.
    assert await hass.config_entries.async_reload(entree.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    c = entree.runtime_data
    await vivre(hass, freezer, monde, c, a_paris(15, 21, 5), a_paris(15, 22, 10), nuit_fraiche)
    assert len(monde.messages) == 1
    await vivre(hass, freezer, monde, c, a_paris(16, 1, 0), a_paris(16, 2, 30), nuit_fraiche)
    assert len(monde.messages) == 1 and hass.states.get(MOMENT_AERER).state == "on"


async def test_ouvrez_maintenant_verifie(hass, monde, freezer):
    monde.degres = 19.0
    monde.thermometre(19.0, DEHORS)
    monde.thermometre(26.0)
    c = await monter(hass, creer_entree(notification="notify.mobile_app_exemple", thermometre=DEHORS))
    assert monde.messages == []                                 # un seul relevé ne suffit pas
    await vivre(hass, freezer, monde, c, MIDI + dt.timedelta(minutes=5), MIDI + dt.timedelta(minutes=15), lambda _m: 19.0)
    assert len(monde.messages) == 1 and "C'est le moment d'ouvrir : 19 °C dehors, 26 °C" in monde.messages[0].data["message"]
    assert hass.states.get(MOMENT_AERER).state == "on"


async def test_sans_thermometre_exterieur_la_meteo_est_relue(hass, monde, freezer):
    relectures = async_mock_service(hass, "homeassistant", "update_entity")
    monde.degres = 19.0
    hass.states.async_set(METEO, "sunny", {"supported_features": 2, "temperature_unit": "°C", "temperature": 19.0})
    monde.thermometre(26.0)
    c = await monter(hass, creer_entree(notification="notify.mobile_app_exemple"))
    await vivre(hass, freezer, monde, c, MIDI + dt.timedelta(minutes=5), MIDI + dt.timedelta(minutes=15))
    assert relectures and relectures[0].data["entity_id"] == [METEO]
    assert len(monde.messages) == 1 and "d'après la météo" in monde.messages[0].data["message"]


async def test_capteur_au_soleil_ecarte(hass, monde, freezer):
    hass.states.async_set(METEO, "sunny", {"supported_features": 2, "temperature_unit": "°C", "temperature": 25.0})
    monde.thermometre(38.0, DEHORS)
    await monter(hass, creer_entree(thermometre=DEHORS))
    assert "semble au soleil" in hass.states.get(MOMENT_AERER).attributes["explication"]


@pytest.mark.parametrize("cas", ["conseils", "message", "destinataire"])
async def test_messages_d_aeration_eteints(hass, monde, freezer, cas):
    monde.courbe = nuit_fraiche
    freezer.move_to(a_paris(15, 21))
    monde.thermometre(26.0)
    reglages = {"conseils": {"aeration": False}, "message": {"message_creneau": False}}.get(cas, {})
    cible = {} if cas == "destinataire" else {"notification": "notify.mobile_app_exemple"}
    await monter(hass, creer_entree(reglages=reglages, **cible))
    assert monde.messages == [] and hass.states.get(DEBUT).state != "unknown"


async def test_heure_du_message_22_h_au_plus_tard(hass, monde):
    await monter(hass, creer_entree())
    entite = "time.protection_thermique_message_d_aeration_du_soir"
    assert hass.states.get(entite).state == "21:00:00"

    async def regler(heure):
        await hass.services.async_call("time", "set_value", {"entity_id": entite, "time": heure}, blocking=True)
    await regler("22:00:00")
    for refusee in ("22:01:00", "23:00:00", "07:00:00"):
        with pytest.raises(ServiceValidationError):
            await regler(refusee)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(entite).state == "22:00:00"


CLIM = "climate.exemple_salon"


def climatiseur(hass, etat, action=None, modes=("off", "heat", "cool")):
    hass.states.async_set(CLIM, etat, {"hvac_modes": list(modes), "hvac_action": action, "friendly_name": "Climatiseur"})


async def test_climatisation_pas_d_aeration(hass, monde, freezer):
    """Conseil d'ouvrir, puis climatisation : un seul message, plus aucun conseil pendant 12 h, puis tout reprend."""
    monde.degres = 19.0
    climatiseur(hass, "off")
    c = await monter(hass, creer_entree(notification="notify.mobile_app_exemple", thermometre=DEHORS, climatiseurs=[CLIM]))
    await vivre(hass, freezer, monde, c, MIDI, MIDI + dt.timedelta(minutes=15), lambda _m: 19.0)
    assert hass.states.get(MOMENT_AERER).state == "on" and hass.states.get("binary_sensor.salon_aerer").state == "on"
    monde.messages.clear()
    climatiseur(hass, "heat", "heating")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(MOMENT_AERER).state == "on"          # elle chauffe : rien à voir avec l'aération
    climatiseur(hass, "cool", "cooling")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [m.data["message"] for m in monde.messages] == ["La climatisation tourne : gardez les fenêtres fermées."]
    a = hass.states.get(MOMENT_AERER)
    assert a.state == "off" and a.attributes["par_piece"] == {} and a.attributes["explication"].startswith("La climatisation tourne")
    assert hass.states.get("binary_sensor.salon_aerer").state == "off" and hass.states.get(DEBUT).state == "unknown"
    climatiseur(hass, "off")
    lectures = monde.lectures
    await vivre(hass, freezer, monde, c, a_paris(15, 20, 50), a_paris(15, 21, 55), lambda _m: 19.0)
    assert len(monde.messages) == 1                             # moins de 12 h après : pas de message du soir
    assert monde.lectures <= lectures + 3                       # ni de relecture de la météo pour lui
    assert "moins de 12 heures" in hass.states.get(MOMENT_AERER).attributes["explication"]
    await vivre(hass, freezer, monde, c, a_paris(16, 8), a_paris(16, 8, 15), lambda _m: 19.0)
    assert len(monde.messages) == 2 and "C'est le moment d'ouvrir" in monde.messages[1].data["message"]


async def test_climatiseur_en_mode_automatique(hass, monde, freezer):
    """« Automatique » peut chauffer : seule son action dit s'il rafraîchit. Sans lui, l'apprentissage continue."""
    climatiseur(hass, "heat_cool", "heating")
    c = await monter(hass, creer_entree(climatiseurs=[CLIM]))
    assert c.vue["clim"] is None
    climatiseur(hass, "heat_cool", "cooling")
    await passer(hass, freezer, c, secondes=300)
    assert c.vue["clim"] == "en_marche" and next(iter(c.memoire["pieces"].values()))["fenetre"] is None
    climatiseur(hass, "heat_cool", "idle")
    await passer(hass, freezer, c, secondes=300)
    assert c.vue["clim"] == "recente"


async def test_piece_jamais_aeree(hass, monde, freezer):
    """Quatre nuits conseillées sans la voir s'ouvrir : l'explication dit qu'elle ne compte plus. La mémoire survit au rechargement."""
    monde.courbe = nuit_fraiche
    freezer.move_to(a_paris(15, 21))
    monde.thermometre(26.0)
    monde.thermometre(26.0, "sensor.exemple_bureau")
    entree = creer_entree([piece(), piece("Bureau", [fenetre(NORD, 0.0)], thermometre="sensor.exemple_bureau")])
    c = await monter(hass, entree)
    bureau = next(cle for cle, p in c.pieces.items() if p["nom"] == "Bureau")
    c.memoire["pieces"][bureau]["nuits_fermees"] = 4
    await passer(hass, freezer, c, secondes=300)
    a = hass.states.get(MOMENT_AERER).attributes
    assert a["piece"] == "Salon" and "Bureau" in a["par_piece"]
    assert "Sans tenir compte de « Bureau »" in a["explication"]
    assert await hass.config_entries.async_reload(entree.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entree.runtime_data.memoire["pieces"][bureau]["nuits_fermees"] == 4


# ------------------------------------------------------------------ mémoire et rechargement
async def test_rechargement_garde_la_memoire(hass, monde, freezer):
    entree = creer_entree(reglages=ACTIF)
    c = await monter(hass, entree)
    freezer.tick(30)
    monde.volet(SUD, "closed")
    await hass.async_block_till_done(wait_background_tasks=True)
    journal = list(c.memoire["journal"])
    assert await hass.config_entries.async_reload(entree.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    nouveau = entree.runtime_data
    assert nouveau is not c and nouveau.memoire["volets"][SUD]["notre"] == "soleil"
    assert nouveau.memoire["journal"] == journal and len(monde.fermer) == 1
    await passer(hass, freezer, nouveau, SOLEIL_PASSE)
    assert cibles(monde.ouvrir) == [SUD]


async def test_aucun_ordre_apres_le_dechargement(hass, monde, freezer):
    entree = creer_entree(reglages=ACTIF)
    c = await monter(hass, entree)
    assert await hass.config_entries.async_unload(entree.entry_id)
    monde.fermer.clear()
    await c.async_passage()
    monde.volet(SUD, "closed")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert monde.fermer == [] and "soleil" not in hass.data[CLE_COORDINATION]


async def test_apprentissage_remis_a_zero_si_la_piece_change(hass, monde):
    entree = creer_entree()
    c = await monter(hass, entree)
    cle = next(iter(c.pieces))
    c.memoire["pieces"][cle]["apprentissage"]["n"] = 12
    sous = entree.subentries[cle]
    hass.config_entries.async_update_subentry(entree, sous, data=dict(sous.data, thermometre="sensor.autre"))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entree.runtime_data is not c                         # rechargée, mais l'apprentissage reste
    assert entree.runtime_data.memoire["pieces"][cle]["apprentissage"]["n"] == 12
    sous = entree.subentries[cle]
    hass.config_entries.async_update_subentry(entree, sous, data=dict(sous.data, surface=30.0))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entree.runtime_data.memoire["pieces"][cle]["apprentissage"]["n"] == 0


async def test_apprentissage_en_marche(hass, monde, freezer):
    c = await monter(hass, creer_entree())
    for _ in range(27 * 12):
        monde.thermometre(24.0)
        await passer(hass, freezer, c, secondes=300)
    mem = next(iter(c.memoire["pieces"].values()))
    assert mem["derniere_observation"] in ("appris", "fenêtre ouverte probable") and len(c.memoire["dehors"]) <= 50
    assert len(c.memoire["journal"]) <= 40


async def test_journal_borne(hass, monde):
    c = await monter(hass, creer_entree())
    for i in range(60):
        c._noter("essai %d" % i)
    assert len(c.memoire["journal"]) == 40 and "essai 59" in c.memoire["journal"][0]


async def test_appareils_et_diagnostics(hass, monde, caplog):
    entree = creer_entree(notification="notify.mobile_app_exemple")
    c = await monter(hass, entree)
    cle = next(iter(c.pieces))
    maison = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, entree.entry_id), entree.entry_id)
    salon = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, cle), entree.entry_id)
    assert salon.via_device_id == maison.id and salon.name == "Salon"
    assert er.async_get(hass).async_get(MAXIMUM).config_subentry_id == cle
    d = await diagnostics.async_get_config_entry_diagnostics(hass, entree)
    assert d["latitude"] == d["longitude"] == d["options"]["notification"] == "**REDACTED**"
    assert "Detected that custom integration" not in caplog.text             # aucun appel déconseillé de Home Assistant
    assert METEO not in repr(d) and d["modeles"][cle]["observations"] == 0
    assert "mobile_app_exemple" not in repr(d)


async def test_passage_toutes_les_cinq_minutes_et_verification(hass, monde, freezer):
    """Les minuteries lancent bien les passages : périodique, et trois minutes après un ordre."""
    await monter(hass, creer_entree(reglages=ACTIF))
    assert len(monde.fermer) == 1
    freezer.tick(190)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(monde.fermer) == 2                               # pas de réponse : second essai
    lectures = monde.lectures
    freezer.tick(1900)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert monde.lectures == lectures + 1


async def test_l_autre_integration_sait_des_le_demarrage(hass, monde, freezer):
    entree = creer_entree(reglages=ACTIF)
    await monter(hass, entree)
    freezer.tick(30)
    monde.volet(SUD, "closed")
    await hass.async_block_till_done(wait_background_tasks=True)
    hass.set_state(CoreState.starting)
    assert await hass.config_entries.async_reload(entree.entry_id)
    assert hass.data[CLE_COORDINATION]["soleil"]["fermes"] == [SUD]


async def test_memoire_retiree_avec_l_integration(hass, monde, hass_storage):
    entree = creer_entree()
    await monter(hass, entree)
    assert await hass.config_entries.async_unload(entree.entry_id)
    assert DOMAIN in hass_storage
    await hass.config_entries.async_remove(entree.entry_id)
    await hass.async_block_till_done()
    assert DOMAIN not in hass_storage


async def test_sans_aucune_piece(hass, monde):
    await monter(hass, creer_entree([]))
    assert "Aucun volet" in " ".join(hass.states.get(ETAT).attributes["sans_commande"])
    assert hass.states.get(THERMOMETRE)
