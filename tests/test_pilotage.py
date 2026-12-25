"""Règles de pilotage : module pur, sans Home Assistant. Une règle du contrat par test."""
import importlib
import os
import sys
import types
from datetime import datetime, timedelta, timezone

import pytest

DOSSIER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "custom_components", "protection_thermique")


def charger(nom):
    """Charge un module pur sans exécuter le `__init__` de l'intégration (qui a besoin de Home Assistant)."""
    paquet = "protection_thermique_pur"
    if paquet not in sys.modules:
        module = types.ModuleType(paquet)
        module.__path__ = [DOSSIER]
        sys.modules[paquet] = module
    return importlib.import_module(paquet + "." + nom)


P = charger("pilotage")
coeur = charger("coeur")
MIN = 60
H = 3600


def contexte(h=100 * H, **autres):
    c = {"h": h, "jour": "2042-07-15", "heure": 14.0, "ouverture": 8.0, "demande": False, "bientot": False, "en_face": True, "reste_h": 4.0,
         "soleil_leve": True, "depuis_coucher_h": None, "froid": False, "protection": True, "isolation": False}
    c.update(autres)
    return c


def volet(etat="open", h=100 * H, **autres):
    return dict(P.volet_vide(), vu=etat, vu_h=h, **autres)


def ferme_par_nous(h=100 * H, motif="soleil"):
    """Volet fermé pour de vrai par l'intégration à l'instant h, il y a plus de 20 min quand on part de h + 20 min."""
    mem = volet("open", h)
    d = P.decider(mem, "open", contexte(h, demande=True), True)
    assert d["action"] == "fermer"
    assert P.observer(mem, "closed", 0, h + 30) == "nous"
    mem["notre"] = motif
    return mem


# ------------------------------------------------------------------ fermer et rouvrir
def test_ferme_quand_le_plan_le_demande():
    mem = volet()
    d = P.decider(mem, "open", contexte(demande=True), True)
    assert (d["action"], d["motif"]) == ("fermer", "soleil")
    assert mem["ordre"]["etat"] == "closed" and mem["nb"] == 1


def test_ne_ferme_pas_sans_demande_ni_protection_ni_previsions():
    assert P.decider(volet(), "open", contexte(), True)["action"] is None
    assert P.decider(volet(), "open", contexte(demande=True, protection=False), True)["action"] is None
    d = P.decider(volet(), "open", contexte(demande=None), True)
    assert d["action"] is None and "prévisions" in d["raison"]


def test_rouvre_quand_le_soleil_quitte_la_vitre():
    mem = ferme_par_nous()
    d = P.decider(mem, "closed", contexte(103 * H, demande=True), True)
    assert d["action"] is None and "protège" in d["raison"]
    d = P.decider(mem, "closed", contexte(104 * H, en_face=False, reste_h=0), True)
    assert (d["action"], d["motif"]) == ("ouvrir", "soleil")
    assert P.observer(mem, "open", 100, 104 * H + 30) == "nous"
    assert mem["notre"] is None


def test_rouvre_sans_previsions_quand_le_soleil_est_passe():
    mem = ferme_par_nous()
    assert P.decider(mem, "closed", contexte(102 * H, demande=None), True)["action"] is None
    assert P.decider(mem, "closed", contexte(103 * H, demande=None, en_face=False), True)["action"] == "ouvrir"


def test_ne_rouvre_jamais_ce_qu_elle_n_a_pas_ferme():
    assert P.decider(volet("closed"), "closed", contexte(en_face=False), True)["action"] is None


def test_soleil_en_face_attend_soixante_minutes_d_affilee():
    mem = ferme_par_nous()
    t = 101 * H
    for minute in range(0, 60, 5):
        assert P.decider(mem, "closed", contexte(t + minute * MIN), True)["action"] is None, minute
    # Une demande au milieu remet le compte à zéro.
    P.decider(mem, "closed", contexte(t + 58 * MIN, demande=True), True)
    assert P.decider(mem, "closed", contexte(t + 60 * MIN), True)["action"] is None
    assert P.decider(mem, "closed", contexte(t + 119 * MIN), True)["action"] is None
    assert P.decider(mem, "closed", contexte(t + 120 * MIN), True)["action"] == "ouvrir"


def test_soleil_en_face_ne_rouvre_pas_pour_moins_d_une_heure_de_soleil():
    mem = ferme_par_nous()
    P.decider(mem, "closed", contexte(101 * H), True)
    assert P.decider(mem, "closed", contexte(102.5 * H, reste_h=0.5), True)["action"] is None
    assert P.decider(mem, "closed", contexte(102.5 * H, reste_h=1.0), True)["action"] == "ouvrir"


def test_absence_de_previsions_ne_compte_pas_comme_absence_de_besoin():
    mem = ferme_par_nous()
    P.decider(mem, "closed", contexte(101 * H), True)
    P.decider(mem, "closed", contexte(101.5 * H, demande=None), True)
    assert P.decider(mem, "closed", contexte(102.2 * H), True)["action"] is None


def test_jamais_de_reouverture_soleil_couche_ni_avant_l_heure():
    mem = ferme_par_nous()
    nuit = contexte(110 * H, en_face=False, soleil_leve=False, heure=23.0)
    assert P.decider(mem, "closed", nuit, True)["action"] is None
    aube = contexte(118 * H, en_face=False, heure=6.0, jour="2042-07-16")
    assert P.decider(mem, "closed", aube, True)["action"] is None
    assert P.decider(mem, "closed", dict(aube, h=120 * H, heure=8.0), True)["action"] == "ouvrir"


# ------------------------------------------------------------------ gestes
def test_geste_deux_heures():
    mem = volet()
    assert P.observer(mem, "closed", 0, 100 * H + 5 * MIN) == "geste"
    P.observer(mem, "open", 100, 100 * H + 6 * MIN)
    t = 100 * H + 6 * MIN
    assert P.decider(mem, "open", contexte(t + 2 * H - 1, demande=True), True)["action"] is None
    assert P.decider(mem, "open", contexte(t + 2 * H, demande=True), True)["action"] == "fermer"


def test_volet_protecteur_rouvert_par_une_personne_jusqu_a_la_fin_du_passage():
    mem = ferme_par_nous()
    P.decider(mem, "closed", contexte(100 * H + 30 * MIN, demande=True), True)
    P.observer(mem, "closed", 0, 100 * H + 30 * MIN)
    assert P.observer(mem, "open", 100, 100 * H + 35 * MIN) == "geste"
    assert mem["notre"] is None and mem["passage"]
    d = P.decider(mem, "open", contexte(105 * H, demande=True), True)
    assert d["action"] is None and "passage" in d["raison"]
    assert not P.doit_rester_ferme(mem, "open", contexte(105 * H, demande=True))
    P.decider(mem, "open", contexte(106 * H, en_face=False), True)
    assert P.decider(mem, "open", contexte(107 * H, demande=True), True)["action"] == "fermer"


def test_la_fin_du_passage_n_ecourte_pas_les_deux_heures():
    mem = volet("closed", notre="soleil")
    P.observer(mem, "open", 100, 100 * H + MIN)
    assert P.decider(mem, "open", contexte(101 * H, en_face=False), True)["action"] is None
    assert "deux heures" in P.decider(mem, "open", contexte(101 * H, demande=True), True)["raison"]


def test_referme_par_une_personne_n_est_plus_a_nous():
    mem = ferme_par_nous()
    P.observer(mem, "open", 100, 100 * H + 60)       # rouvert aussitôt par la personne
    assert P.observer(mem, "closed", 0, 100 * H + 90) == "geste"     # puis refermé, moins de 3 min après notre ordre
    assert mem["notre"] is None
    assert P.decider(mem, "closed", contexte(110 * H, en_face=False), True)["action"] is None


def test_deplacement_partiel_est_un_geste():
    mem = volet(position=100)
    assert P.observer(mem, "open", 98, 100 * H + MIN) is None        # imprécision du moteur
    assert P.observer(mem, "open", 60, 100 * H + 2 * MIN) == "geste"
    mem = volet(position=100)
    resultats = [P.observer(mem, "open", 100 - i, 100 * H + i) for i in range(1, 21)]
    assert "geste" in resultats                                      # petits pas : le déplacement finit par se voir


def test_course_de_notre_ordre_n_est_pas_un_geste():
    mem = volet(position=100)
    P.decider(mem, "open", contexte(demande=True), True)
    for i, position in enumerate((80, 50, 20)):
        assert P.observer(mem, "open", position, 100 * H + 5 * (i + 1)) == "nous"
    assert P.observer(mem, "closed", 0, 100 * H + 30) == "nous"
    assert mem["notre"] == "soleil" and mem["geste"] is None


def test_personne_qui_inverse_notre_mouvement():
    mem = volet(position=100)
    P.decider(mem, "open", contexte(demande=True), True)
    P.observer(mem, "open", 40, 100 * H + 10)
    assert P.observer(mem, "open", 90, 100 * H + 20) == "geste"
    assert P.decider(mem, "open", contexte(100 * H + 5 * MIN, demande=True), True)["action"] is None


def test_mouvement_renverse_sans_position():
    """Volet qui n'annonce que « en ouverture » : la personne a renversé notre fermeture, on ne la renvoie pas."""
    mem = volet()
    P.decider(mem, "open", contexte(demande=True), True)
    for etat in ("closing", "opening"):
        P.observer(mem, etat, None, 100 * H + 10)
    assert P.observer(mem, "open", None, 100 * H + 20) == "geste"
    assert mem["passage"] and P.decider(mem, "open", contexte(103 * H, demande=True), True)["action"] is None


def test_volet_rouvert_puis_ajuste_reste_libre_jusqu_a_la_fin_du_passage():
    mem = ferme_par_nous()
    P.observer(mem, "closed", 0, 101 * H - 5 * MIN)
    P.observer(mem, "open", 50, 101 * H)
    P.observer(mem, "open", 100, 101 * H + 5 * MIN)
    assert mem["passage"]
    P.observer(mem, "closed", 0, 101 * H + 10 * MIN)
    assert not mem["passage"]


def test_presque_ferme_vaut_ferme():
    assert P.etat_net("open", 2) == "closed" and P.etat_net("open", 4) == "open"
    assert P.etat_net("open", None) == "open" and P.etat_net("opening", 1) == "opening"


# ------------------------------------------------------------------ cadence
def test_vingt_minutes_entre_deux_mouvements():
    mem = ferme_par_nous()
    libre = {"en_face": False, "reste_h": 0}
    assert P.decider(mem, "closed", contexte(100 * H + 20 * MIN, **libre), True)["action"] is None     # a bougé à + 30 s
    assert P.decider(mem, "closed", contexte(100 * H + 21 * MIN, **libre), True)["action"] == "ouvrir"


def test_six_mouvements_par_jour_et_jamais_bloque_ferme():
    mem = volet()
    etat, actions, t = "open", [], 100 * H
    for i in range(20):
        t += H
        c = contexte(t, demande=etat == "open", en_face=etat == "open")
        P.observer(mem, etat, None, t)
        d = P.decider(mem, etat, c, True)
        if d["action"]:
            actions.append(d["action"])
            etat = "closed" if d["action"] == "fermer" else "open"
            assert P.observer(mem, etat, None, t + 20) == "nous"
    assert actions == ["fermer", "ouvrir"] * 3
    assert P.decider(mem, "open", contexte(t + H, demande=True, jour="2042-07-16"), True)["action"] == "fermer"


def test_la_cinquieme_fermeture_garde_la_reouverture():
    mem = volet(jour="2042-07-15", nb=5)
    assert P.decider(mem, "open", contexte(demande=True), True)["action"] is None
    mem = volet("closed", jour="2042-07-15", nb=5, notre="soleil")
    assert P.decider(mem, "closed", contexte(en_face=False), True)["action"] == "ouvrir"


@pytest.mark.parametrize("etat", ["unavailable", "unknown", None, "opening", "closing"])
def test_indisponible_ou_en_course_on_attend(etat):
    mem = volet()
    assert P.observer(mem, etat, None, 100 * H) is None
    assert P.decider(mem, etat, contexte(demande=True), True)["action"] is None
    assert mem["nb"] == 0


# ------------------------------------------------------------------ volet qui ne répond pas
def test_un_seul_nouvel_essai_puis_reparation():
    mem = volet()
    t = 100 * H
    assert P.decider(mem, "open", contexte(t, demande=True), True)["action"] == "fermer"
    assert P.decider(mem, "open", contexte(t + 2 * MIN, demande=True), True)["action"] is None
    d = P.decider(mem, "open", contexte(t + 3 * MIN, demande=True), True)
    assert d["renvoi"] and d["action"] == "fermer"
    d = P.decider(mem, "open", contexte(t + 6 * MIN, demande=True), True)
    assert d["defaut"] and d["action"] is None and mem["defaut"]
    for heures in (1, 2, 5):
        P.observer(mem, "open", None, t + heures * H)
        d = P.decider(mem, "open", contexte(t + heures * H, demande=True), True)
        assert d["action"] is None and not d["defaut"]
    assert mem["nb"] == 1
    assert P.decider(mem, "open", contexte(t + 24 * H, demande=True, jour="2042-07-16"), True)["action"] == "fermer"


def test_volet_muet_qui_bouge_enfin():
    mem = volet()
    t = 100 * H
    for ecart in (0, 3, 6):
        P.decider(mem, "open", contexte(t + ecart * MIN, demande=True), True)
    assert mem["defaut"]
    assert P.observer(mem, "closed", 0, t + 9 * MIN) == "nous"
    assert mem["defaut"] is None and mem["notre"] == "soleil"


def test_nouvel_essai_abandonne_si_plus_utile():
    mem = volet()
    P.decider(mem, "open", contexte(demande=True), True)
    d = P.decider(mem, "open", contexte(101 * H, en_face=False), True)
    assert d["action"] is None and not d["defaut"] and mem["defaut"] is None


# ------------------------------------------------------------------ redémarrage
def test_redemarrage_long_n_est_pas_un_geste():
    mem = volet("open", 100 * H)
    assert P.observer(mem, "closed", 0, 100 * H + 16 * MIN) == "inconnu"
    assert mem["geste"] is None and mem["notre"] is None
    mem = volet("open", 100 * H)
    assert P.observer(mem, "closed", 0, 100 * H + 14 * MIN) == "geste"


def test_redemarrage_pendant_notre_ordre():
    mem = volet()
    P.decider(mem, "open", contexte(demande=True), True)
    assert P.observer(mem, "closed", 0, 102 * H) == "nous"
    assert mem["notre"] == "soleil"


def test_premier_etat_vu():
    mem = P.volet_vide()
    assert P.observer(mem, "closed", 0, 100 * H) is None
    assert P.decider(mem, "closed", contexte(en_face=False), True)["action"] is None


# ------------------------------------------------------------------ autre intégration
def test_ordre_de_l_autre_n_est_pas_un_geste():
    t = 100 * H + 5 * MIN
    mem = volet()
    assert P.observer(mem, "closed", 0, t, {"etat": "closed", "h": t - 179}) == "autre"
    assert mem["geste"] is None
    mem = volet()
    assert P.observer(mem, "closed", 0, t, {"etat": "closed", "h": t - 181}) == "geste"
    mem = volet()
    assert P.observer(mem, "closed", 0, t, {"etat": "open", "h": t - 10}) == "geste"


def test_ne_rouvre_pas_ce_que_l_autre_a_referme():
    mem = ferme_par_nous()
    assert not P.refermer_par_un_autre(mem, {"etat": "closed", "h": 99 * H})
    assert not P.refermer_par_un_autre(mem, {"etat": "open", "h": 101 * H})
    assert P.refermer_par_un_autre(mem, {"etat": "closed", "h": 101 * H})
    assert P.decider(mem, "closed", contexte(104 * H, en_face=False), True)["action"] is None


def test_doit_rester_ferme():
    ferme, ouvert = volet("closed"), volet()
    assert P.doit_rester_ferme(ferme, "closed", contexte(demande=True))
    assert not P.doit_rester_ferme(ferme, "closed", contexte(demande=True, protection=False))
    assert not P.doit_rester_ferme(ferme, "closed", contexte())
    # Le soleil le demandera d'ici deux heures : inutile de l'ouvrir pour le refermer aussitôt.
    assert P.doit_rester_ferme(ferme, "closed", contexte(bientot=True))
    assert not P.doit_rester_ferme(ouvert, "open", contexte(bientot=True))
    mem = ferme_par_nous()
    assert P.doit_rester_ferme(mem, "closed", contexte(101 * H))
    assert not P.doit_rester_ferme(mem, "closed", contexte(101 * H, en_face=False))


# ------------------------------------------------------------------ isolation de nuit
def test_isolation_de_nuit():
    soir = dict(isolation=True, froid=True, soleil_leve=False, en_face=False, heure=18.0, jour="2042-01-15")
    assert P.decider(volet(), "open", contexte(depuis_coucher_h=0.3, **soir), True)["action"] is None
    assert P.decider(volet(), "open", contexte(depuis_coucher_h=0.6, **dict(soir, isolation=False)), True)["action"] is None
    assert P.decider(volet(), "open", contexte(depuis_coucher_h=0.6, **dict(soir, froid=False)), True)["action"] is None
    mem = volet()
    d = P.decider(mem, "open", contexte(depuis_coucher_h=0.6, **soir), True)
    assert (d["action"], d["motif"]) == ("fermer", "nuit")
    P.observer(mem, "closed", 0, 100 * H + 30)
    matin = dict(soir, jour="2042-01-16")
    assert P.decider(mem, "closed", contexte(112 * H, **dict(matin, heure=8.0)), True)["action"] is None      # avant le lever
    matin["soleil_leve"] = True
    assert P.decider(mem, "closed", contexte(113 * H, **dict(matin, heure=7.9)), True)["action"] is None      # avant l'heure
    assert P.decider(mem, "closed", contexte(114 * H, **dict(matin, heure=8.0)), True)["action"] == "ouvrir"


def test_isolation_une_seule_fermeture_par_soir_et_rien_d_autrui():
    soir = dict(isolation=True, froid=True, soleil_leve=False, en_face=False, heure=18.0, depuis_coucher_h=1.0)
    mem = volet()
    P.decider(mem, "open", contexte(**soir), True)
    P.observer(mem, "closed", 0, 100 * H + 30)
    P.observer(mem, "open", 100, 100 * H + 10 * MIN)                 # la personne rouvre : son choix tient toute la soirée
    assert P.decider(mem, "open", contexte(102.4 * H, **soir), True)["action"] is None
    assert P.decider(volet("closed"), "closed", contexte(isolation=True, froid=True, en_face=False), True)["action"] is None


# ------------------------------------------------------------------ simulation
def test_simulation_ne_garde_aucun_ordre_et_ne_se_repete_pas():
    mem = volet()
    assert P.decider(mem, "open", contexte(demande=True), False)["action"] == "fermer"
    assert mem["ordre"] is None and mem["virtuel"]
    P.observer(mem, "open", 100, 100 * H + 5 * MIN)
    assert P.decider(mem, "open", contexte(100 * H + 5 * MIN, demande=True), False)["action"] is None
    assert P.decider(mem, "open", contexte(103 * H, en_face=False), False)["action"] == "ouvrir"
    assert mem["notre"] is None


def test_passage_de_la_simulation_au_reel():
    mem = volet()
    P.decider(mem, "open", contexte(demande=True), False)
    P.quitter_simulation(mem)
    assert mem["notre"] is None
    assert P.decider(mem, "open", contexte(100 * H + MIN, demande=True), True)["action"] == "fermer"


# ------------------------------------------------------------------ température de repli
def test_temperature_de_repli():
    t = 1000 * H
    assert P.temperature_retenue((22.0, t - 5 * H), None, [], None, t)[:2] == (22.0, "mesure")
    figee = (22.0, t - 7 * H)
    assert P.temperature_retenue(figee, list(figee), [25.0], 30, t)[:2] == (22.0, "derniere")
    valeur, source, phrase = P.temperature_retenue(None, [22.0, t - 25 * H], [24.0, 26.0], 30, t)
    assert (valeur, source) == (25.0, "autres") and "25 °C" in phrase
    assert P.temperature_retenue(None, None, [], 30, t)[:2] == (26.0, "previsions")
    assert P.temperature_retenue(None, None, [], 12, t)[:2] == (20.0, "previsions")
    assert P.temperature_retenue(None, None, [], 23.5, t)[0] == 23.5
    assert P.temperature_retenue(None, None, [], None, t)[0] is None


# ------------------------------------------------------------------ calcul complet (avec le cœur)
MOMENT = datetime(2042, 7, 15, 6, 0, tzinfo=timezone.utc)
LAT, LON = 47.0, 0.0


def entrees(moment=MOMENT, base=27.0, mesure=24.0, points=True, fenetres=None):
    h = moment.timestamp()
    liste = [[h + i * H, base, 5.0] for i in range(0, 49)] if points else None
    fenetres = fenetres or [{"surface": 4.0, "orientation": 180.0, "volet": "cover.a", "piloter": True}]
    return {"h": h, "moment": moment, "latitude": LAT, "longitude": LON, "points": liste, "dehors": None, "nuages": None,
            "priorite": "equilibre", "etats": {"cover.a": "open", "cover.b": "open"}, "virtuels": [], "coucher_h": None,
            "matin_h": 12.0,
            "pieces": {"p": {"fenetres": fenetres, "limite": 25.0, "modele": coeur.modele_depart(20, "moyenne"),
                             "k_aeration": 0.05, "ouverte": False,
                             "mesure": None if mesure is None else (mesure, h), "derniere": None}}}


def test_canicule_ferme_avant_le_soleil():
    r = P.calculer(entrees())
    assert r["volets"]["cover.a"]["demande"] is False                # 6 h : le soleil n'est pas encore au sud
    assert r["pieces"]["p"]["prevus"]["cover.a"]
    r = P.calculer(entrees(MOMENT + timedelta(hours=5)))
    v = r["volets"]["cover.a"]
    assert v["demande"] and v["en_face"] and v["reste_h"] > 1
    assert r["pieces"]["p"]["sans"] > r["pieces"]["p"]["avec"] > 25


def test_les_volets_ne_comptent_jamais_sur_l_aeration():
    """Aération conseillée ou non, efficace ou non, habituelle ou non : le même plan de volets et le même maximum prévu."""
    for heures in (0, 5, 14, 20):
        plans = []
        for ouverte, k, aeree in ((False, 0.05, True), (True, 0.4, True), (True, 0.02, False)):
            e = entrees(MOMENT + timedelta(hours=heures), base=22.0, mesure=25.5)
            e["points"] = [[t, 22.0 + 6 * (1 if 8 <= (i + 6 + heures) % 24 < 20 else -1), n] for i, (t, _d, n) in enumerate(e["points"])]
            e["pieces"]["p"].update(ouverte=ouverte, k_aeration=k, aeree=aeree)
            r = P.calculer(e)
            plans.append((r["volets"], r["pieces"]["p"]["prevus"], r["pieces"]["p"]["sans"], r["pieces"]["p"]["avec"]))
        assert plans[0] == plans[1] == plans[2]


def test_froid_et_ombre():
    midi = MOMENT + timedelta(hours=5)
    r = P.calculer(entrees(midi, base=5.0))
    assert r["froid"] and not r["volets"]["cover.a"]["demande"] and "froid" in r["pieces"]["p"]["raison"]
    nord = [{"surface": 4.0, "orientation": 0.0, "volet": "cover.a", "piloter": True}]
    assert not P.calculer(entrees(midi, fenetres=nord))["volets"]["cover.a"]["en_face"]


def test_sans_previsions_le_soleil_se_suit_encore():
    r = P.calculer(entrees(MOMENT + timedelta(hours=5), points=False))
    assert r["volets"]["cover.a"]["demande"] is None and r["volets"]["cover.a"]["en_face"]
    assert r["previsions"] is False and r["froid"] is None
    assert not P.calculer(entrees(MOMENT + timedelta(hours=14), points=False))["volets"]["cover.a"]["en_face"]


def test_repli_dit_dans_la_raison():
    r = P.calculer(entrees(mesure=None))["pieces"]["p"]
    assert r["source"] == "previsions" and "estimée" in r["raison"] and r["mesure"] is None


def test_un_volet_pour_plusieurs_fenetres():
    memes = [{"surface": 1.0, "orientation": 180.0, "volet": "cover.a", "piloter": True}] * 2
    regroupees = P.fenetres_coeur(memes, {})
    assert len(regroupees) == 1 and regroupees[0]["surface"] == 2.0 and memes[0]["surface"] == 1.0
    angle = [{"surface": 3.0, "orientation": 180.0, "volet": "cover.a", "piloter": True},
             {"surface": 3.0, "orientation": 270.0, "volet": "cover.a", "piloter": False}]
    assert all([f["pilotable"] for f in P.fenetres_coeur(angle, {})])
    r = P.calculer(entrees(MOMENT + timedelta(hours=10), fenetres=angle))
    assert list(r["volets"]) == ["cover.a"] and r["volets"]["cover.a"]["demande"]     # 16 h : la fenêtre ouest suffit


def test_volet_observe_seulement():
    f = [{"surface": 4.0, "orientation": 180.0, "volet": "cover.a", "piloter": False}]
    assert P.calculer(entrees(MOMENT + timedelta(hours=5), fenetres=f))["volets"] == {}


def test_depuis_coucher():
    coucher = None
    for minutes in range(0, 24 * 60, 5):
        moment = datetime(2042, 1, 15, 12, tzinfo=timezone.utc) + timedelta(minutes=minutes)
        d = P.depuis_coucher(moment, LAT, LON)
        if d is not None:
            coucher = moment
            break
    assert 16 <= coucher.hour <= 17
    assert P.depuis_coucher(coucher + timedelta(hours=1), LAT, LON) == pytest.approx(1.0, abs=0.1)
    assert P.depuis_coucher(coucher + timedelta(hours=8), LAT, LON) is None


# ------------------------------------------------------------------ apprentissage
def test_apprentissage_fenetres_de_trois_heures():
    depart = coeur.modele_depart(20, "moyenne")
    mem = {"apprentissage": coeur.apprentissage_vide(depart), "fenetre": None}
    t = 0.0
    reponses = []
    for i in range(37):
        reponses.append(P.suivre_apprentissage(mem, t + i * 5 * MIN, 24.0 + 0.001 * i, 26.0, 0.0, 20.0))
    assert [r for r in reponses if r] == ["appris"] and mem["apprentissage"]["n"] == 1
    # Un conseil d'ouvrir, même bref, écarte la fenêtre de trois heures.
    aeree = {"apprentissage": coeur.apprentissage_vide(depart), "fenetre": None}
    reponses = [P.suivre_apprentissage(aeree, i * 5 * MIN, 24.0, 26.0, 0.0, 20.0, i == 10) for i in range(37)]
    assert reponses[-1] == "fenêtres sans doute ouvertes" and aeree["apprentissage"]["n"] == 0
    # Un trou de plus d'un quart d'heure ou une mesure absente annule la fenêtre.
    P.suivre_apprentissage(mem, t + 36 * 5 * MIN + 16 * MIN, 24.0, 26.0, 0.0, 20.0)
    assert mem["fenetre"]["debut"] == 36 * 5 * MIN + 16 * MIN
    P.suivre_apprentissage(mem, t + 60 * 5 * MIN, None, 26.0, 0.0, 20.0)
    assert mem["fenetre"] is None


def test_moyenne_exterieure_seulement_sur_une_journee():
    releves = []
    moyennes = [P.noter_dehors(releves, i * 5 * MIN, 20.0) for i in range(24 * 12 + 1)]
    assert moyennes[12 * 12] is None and moyennes[-1] == 20.0


def test_part_reelle_des_volets():
    f = P.fenetres_coeur([{"surface": 4.0, "orientation": 180.0, "volet": "cover.a", "piloter": True}], {})
    midi = MOMENT + timedelta(hours=6)

    def entrant(etat, position=None):
        return P.soleil_entrant(f, {"cover.a": etat, "positions": {"cover.a": position}}, midi, LAT, LON, 0)
    ouvert = entrant("open")
    assert entrant("closed") == pytest.approx(0.1 * ouvert)
    assert entrant("open", 50) == pytest.approx(0.55 * ouvert)
    assert entrant("unavailable") is None


def test_empreinte():
    f = [{"surface": 2.0, "orientation": 180.0, "volet": "cover.a", "piloter": True}]
    reference = P.empreinte_piece(20, "moyenne", f)
    assert reference == P.empreinte_piece(20.0, "moyenne", [dict(f[0], piloter=False)])
    assert reference != P.empreinte_piece(20, "moyenne", [dict(f[0], volet="cover.b")])
    assert reference != P.empreinte_piece(21, "moyenne", f)
    assert reference != P.empreinte_piece(20, "lourde", f)
    assert reference != P.empreinte_piece(20, "moyenne", [dict(f[0], surface=2.5)])
