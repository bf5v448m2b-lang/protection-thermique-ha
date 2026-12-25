"""Aérer de quand à quand : une pièce et une météo fictives, un calcul toutes les 5 minutes, les vraies règles et le vrai cœur."""
import importlib
import json
import math
import os
import sys
import types
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

DOSSIER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "custom_components", "protection_thermique")


def charger(nom):
    paquet = "protection_thermique_pur"
    if paquet not in sys.modules:
        module = types.ModuleType(paquet)
        module.__path__ = [DOSSIER]
        sys.modules[paquet] = module
    return importlib.import_module(paquet + "." + nom)


A = charger("aeration")
coeur = charger("coeur")
TZ = ZoneInfo("Europe/Paris")
MIN, H = 60, 3600
MODELE = {"k": 0.02, "g": 1.0, "b": 0.02}


def instant(texte, jour=15, mois=7):
    heure, minute = texte.split(":")
    return datetime(2043, mois, jour, int(heure), int(minute), tzinfo=TZ).timestamp()


def journee(moyenne, amplitude=7.0):
    """Température dehors : la plus chaude à 17 h 30, la plus fraîche à 5 h 30."""
    def dehors(t):
        h = A.heure_du_jour(t, TZ)
        return moyenne + amplitude * math.cos(2 * math.pi * (h - 17.5) / 24)
    return dehors


class Banc:
    def __init__(self, dehors, prevu=None, dedans=26.0, limite=25.0, heure=21.0, coucher=None):
        self.dehors, self.prevu = dehors, prevu or dehors
        self.temperature, self.limite, self.heure = dedans, limite, heure
        self.mem, self.messages, self.vue = A.memoire_vide(), [], None
        self.releve_dehors = lambda t: (self.dehors(t), t)          # thermomètre extérieur
        self.releve_dedans = lambda t: (self.temperature, t)
        self.meteo = lambda t: self.dehors(t)
        self.previsions = True
        self.temps, self.points, self.au_soleil, self.forte = "sunny", [], False, True
        self.publies = []
        self.clim = lambda t: None
        self.reagir = True               # la personne suit les conseils

    def maison(self, t):
        if not self.previsions:
            return None
        releve = self.releve_dehors(t)               # comme `serie_meteo` : la mesure corrige les six premières heures
        ecart = releve[0] - self.prevu(t) if releve and not self.au_soleil else 0.0
        serie_dehors = [self.prevu(t + (e + 0.5) * 1800) + max(0.0, 1 - (e + 0.5) / 12) * ecart for e in range(coeur.ETAPES)]
        serie = coeur.simuler(self.temperature, MODELE, serie_dehors, [0.0] * coeur.ETAPES)
        creneau = self.mem["creneau"]
        ouverte = bool(creneau and creneau["ouvert"] and not creneau["finie"])
        dedans = self.releve_dedans(t)
        pieces = {"p": {"temperature": dedans[0] if dedans else None, "serie": serie, "modele": MODELE, "limite": self.limite,
                        "k": coeur.K_AERATION_DEPART, "ouverte": ouverte, "froid": False}}
        coucher = A.a_l_heure(t, TZ, A.SILENCE_DEBUT) - t
        matin = A.a_l_heure(t, TZ, 7) if A.a_l_heure(t, TZ, 7) > t else A.a_l_heure(t, TZ, 7, 1)
        return A.calculer(pieces, serie_dehors, coucher / H if coucher > 0 else None, (matin - t) / H)

    def aller(self, debut, fin, pas=5 * MIN):
        t, recus = debut, []
        while t <= fin:
            self.vue = {"h": t, "maison": self.maison(t), "dehors": self.releve_dehors(t), "meteo": self.meteo(t),
                        "au_soleil": self.au_soleil, "temps": self.temps, "dedans": {"p": self.releve_dedans(t)},
                        "points": self.points, "heure_annonce": self.heure, "forte_chaleur": self.forte, "chaud": True,
                        "prevenir_ouvrir": True, "clim": self.clim(t)}
            for famille, texte in A.passer(self.mem, self.vue, {"p": "Chambre"}, TZ):
                recus.append((A.local(t, TZ).strftime("%H:%M"), famille, texte))
            json.dumps(self.mem)                                     # la mémoire s'enregistre telle quelle
            creneau = self.mem["creneau"]
            self.publies.append((creneau["debut"], creneau["fin"]) if creneau else None)
            if self.reagir and creneau and creneau["ouvert"] and not creneau["finie"]:
                self.temperature = coeur.simuler(self.temperature, dict(MODELE, k=0.07), [self.dehors(t)] * 1, [0.0])[0] \
                    if (t // 300) % 6 == 0 else self.temperature
            t += pas
        self.messages += recus
        return recus


def familles(recus):
    return [m[1] for m in recus]


NORMALE = journee(21.0)          # 24 °C vers 21 h 50
DOUCE = journee(19.0, 9.0)       # 24 °C vers 21 h, chaud l'après-midi
CANICULE = journee(27.5)         # 24 °C vers 1 h 30 du matin
TROPICALE = journee(30.0, 4.0)   # jamais sous 26 °C


# ------------------------------------------------------------------ la règle du soir : tout savoir à 22 h au plus tard
def test_canicule_les_deux_heures_le_soir_meme_en_pleine_nuit():
    b = Banc(CANICULE)
    recus = b.aller(instant("12:00"), instant("23:55"))
    assert len(recus) == 1 and recus[0][:2] == ("21:00", "creneau")
    texte = recus[0][2]
    assert texte.startswith("Cette nuit : ouvrez à 1 h") and "refermez à" in texte and "Chambre" in texte
    # Ni « ouvrez » ni correction pendant la nuit ; le rappel de fermeture part au réveil.
    recus = b.aller(instant("00:00", 16), instant("12:00", 16))
    assert familles(recus) == ["fermer"] and recus[0][0] >= "07:00"


def test_soiree_normale_annonce_ouverture_fermeture():
    b = Banc(DOUCE, heure=22.0)
    recus = b.aller(instant("12:00"), instant("23:55"))
    assert familles(recus) == ["creneau", "ouvrir", "creneau"]
    assert "ouvrez à" in recus[0][2] and "refermez à" in recus[0][2] and recus[0][0] < "20:30"      # une heure avant
    assert recus[1][2].startswith("C'est le moment d'ouvrir : 24 °C dehors, 26 °C dans la pièce « Chambre ». Refermez vers")
    assert recus[2][0] == "21:50" and recus[2][2].startswith("Cette nuit : aérez jusqu'à") and "ouvrez" not in recus[2][2]


def test_heure_reglee_a_22_h():
    b = Banc(CANICULE, heure=22.0)
    recus = b.aller(instant("20:02"), instant("23:00"))
    assert len(recus) == 1 and "21:50" <= recus[0][0] < "22:00"


def test_nuit_tropicale_gardez_ferme_une_fois_par_soir():
    b = Banc(TROPICALE)
    recus = b.aller(instant("12:00"), instant("20:00", 16))
    assert [m[2] for m in recus] == ["Cette nuit, gardez fermé : il ne fera pas assez frais dehors."] and recus[0][0] == "21:00"
    assert len(b.aller(instant("20:05", 16), instant("23:00", 16))) == 1


def test_soir_sans_interet_ni_chaleur_aucun_message():
    b = Banc(journee(17.0), dedans=21.0)
    b.forte = False
    assert b.aller(instant("12:00"), instant("23:00")) == []


def test_previsions_absentes_le_dire():
    b = Banc(CANICULE)
    b.previsions = False
    recus = b.aller(instant("18:00"), instant("23:00"))
    assert [m[0] for m in recus] == ["21:45"] and "prévisions météo manquent" in recus[0][2]


def test_previsions_perdues_le_dernier_creneau_sert():
    b = Banc(CANICULE)
    b.aller(instant("12:00"), instant("20:00"))
    b.previsions = False
    recus = b.aller(instant("20:05"), instant("23:00"))
    assert len(recus) == 1 and "ouvrez à 1 h" in recus[0][2] and "ne répondent plus" in recus[0][2]
    recus = b.aller(instant("23:05"), instant("12:00", 16))
    assert familles(recus) == ["fermer"]                              # l'heure de fin connue sert encore


def test_previsions_revenues_a_temps():
    b = Banc(CANICULE)
    b.previsions = False
    assert b.aller(instant("20:00"), instant("21:20")) == []
    b.previsions = True
    recus = b.aller(instant("21:25"), instant("23:00"))
    assert len(recus) == 1 and "ouvrez à 1 h" in recus[0][2]


def test_thermometres_muets_ne_disent_pas_de_garder_ferme():
    b = Banc(CANICULE)
    b.aller(instant("12:00"), instant("20:00"))
    b.releve_dedans = lambda t: None
    recus = b.aller(instant("20:05"), instant("23:00"))
    assert len(recus) == 1 and "ouvrez à 1 h" in recus[0][2] and "gardez fermé" not in recus[0][2]


def test_ouvrir_en_se_couchant():
    b = Banc(journee(24.0))                                          # 24 °C vers 23 h 30 : à 22 h dehors est déjà plus frais
    texte = b.aller(instant("21:00"), instant("21:00"))[0][2]
    assert "ouvrir à 22 h convient aussi" in texte
    plan = b.vue["maison"]
    assert plan["gain_coucher"] >= 0.5


def test_ne_pas_ouvrir_au_coucher():
    vue = Banc(CANICULE)
    vue.aller(instant("20:55"), instant("20:55"))
    maison = dict(vue.vue["maison"], gain_coucher=0.1, coucher_chaud=True)
    texte = A._phrase_creneau(dict(vue.vue, maison=maison), vue.mem["creneau"], {"p": "Chambre"}, TZ, "Cette nuit")
    assert "N'ouvrez pas avant 1 h" in texte and "encore plus chaud" in texte
    maison.update(gain_coucher=1.5, gain=2.0)
    texte = A._phrase_creneau(dict(vue.vue, maison=maison), vue.mem["creneau"], {"p": "Chambre"}, TZ, "Cette nuit")
    assert "la pièce y gagne 1,5 °C au lieu de 2 °C" in texte


def test_fermeture_avant_7_h():
    def courte(t):                                                   # la chaleur revient à 5 h
        h = A.heure_du_jour(t, TZ)
        return 20.0 if h >= 22.5 or h < 5 else 31.0
    b = Banc(courte)
    recus = b.aller(instant("12:00"), instant("23:00"))
    assert len(recus) == 1 and "refermez à 4 h 45." in recus[0][2]
    assert "La fermeture tombe dans la nuit : si vous ne refermez qu'à 7 h" in recus[0][2] and "reprend environ" in recus[0][2]
    assert b.aller(instant("23:05"), instant("12:00", 16)) == []      # l'heure a été donnée : rien au réveil


# ------------------------------------------------------------------ correction du soir
def decale(heures):
    return lambda t: CANICULE(t - heures * H)


def test_une_seule_correction():
    b = Banc(CANICULE)
    b.aller(instant("12:00"), instant("21:35"))
    b.prevu = decale(1)
    recus = b.aller(instant("21:40"), instant("21:45"))
    assert len(recus) == 1 and recus[0][2].startswith("Changement pour cette nuit : ouvrez à 2 h")
    b.prevu = decale(-1)
    assert b.aller(instant("21:50"), instant("23:55")) == []


def test_pas_de_correction_la_nuit():
    b = Banc(CANICULE)
    b.aller(instant("12:00"), instant("22:00"))
    avant = b.mem["creneau"]["debut"]
    b.prevu = decale(1)
    assert b.aller(instant("22:05"), instant("23:55")) == []
    assert b.mem["creneau"]["debut"] - avant >= 30 * MIN


def test_petit_ecart_non_corrige():
    b = Banc(CANICULE)
    b.aller(instant("12:00"), instant("21:35"))
    b.prevu = decale(0.25)
    assert b.aller(instant("21:40"), instant("23:00")) == []


def test_plage_qui_disparait():
    b = Banc(CANICULE)
    b.aller(instant("12:00"), instant("21:10"))
    b.prevu = TROPICALE
    recus = b.aller(instant("21:15"), instant("23:55"))
    assert [m[2] for m in recus] == ["Finalement, gardez fermé cette nuit."] and recus[0][0] < "22:00"


def test_plage_qui_apparait_apres_gardez_ferme():
    b = Banc(CANICULE, prevu=TROPICALE)
    assert "gardez fermé" in b.aller(instant("12:00"), instant("21:10"))[0][2]
    b.prevu = CANICULE
    recus = b.aller(instant("21:15"), instant("23:55"))
    assert len(recus) == 1 and "Changement pour cette nuit : ouvrez à 1 h" in recus[0][2]


# ------------------------------------------------------------------ redémarrage
def test_redemarrage_entre_21_h_et_22_h():
    b = Banc(CANICULE)
    b.aller(instant("12:00"), instant("20:50"))
    b.mem = json.loads(json.dumps(b.mem))
    recus = b.aller(instant("21:40"), instant("21:55"))
    assert len(recus) == 1 and "ouvrez à 1 h" in recus[0][2]
    b.mem = json.loads(json.dumps(b.mem))
    assert b.aller(instant("21:56"), instant("23:55")) == []


def test_redemarrage_au_milieu_de_la_plage():
    b = Banc(DOUCE)
    assert "ouvrir" in familles(b.aller(instant("15:00"), instant("21:30")))
    b.mem = json.loads(json.dumps(b.mem))
    recus = b.aller(instant("21:45"), instant("11:30", 16))
    assert familles(recus) == ["fermer"]


# ------------------------------------------------------------------ « ouvrez maintenant » : vérifié
def test_heure_atteinte_mais_encore_trop_chaud():
    b = Banc(journee(17.0, 9.0), heure=22.0)                         # 24 °C vers 20 h
    assert familles(b.aller(instant("16:00"), instant("19:30"))) == ["creneau"]
    b.dehors = journee(26.0)                                 # la prévision se trompe, le thermomètre dit vrai
    recus = b.aller(instant("20:05"), instant("21:55"))
    assert "ouvrir" not in familles(recus)
    retard = [m[2] for m in recus if m[2].startswith("Pas encore")]
    assert len(retard) == 1 and "il fait toujours" in retard[0]


def test_fraicheur_en_avance_meme_sans_annonce():
    b = Banc(NORMALE)
    assert b.aller(instant("12:00"), instant("17:30")) == []
    b.dehors = b.prevu = lambda t: 19.0                              # un orage lointain a tout rafraîchi
    recus = b.aller(instant("17:35"), instant("18:00"))
    assert familles(recus) == ["ouvrir"] and recus[0][0] == "17:45"   # deux relevés à 10 min


def test_un_seul_releve_favorable():
    b = Banc(NORMALE)
    b.aller(instant("12:00"), instant("17:30"))
    b.dehors = b.prevu = lambda t: 19.0
    b.aller(instant("17:35"), instant("17:35"))
    b.dehors = b.prevu = lambda t: 25.5
    assert b.aller(instant("17:40"), instant("18:10")) == []
    # Un thermomètre qui répète le même relevé n'en donne qu'un.
    b.dehors = b.prevu = lambda t: 19.0
    fige = instant("18:15")
    b.releve_dehors = lambda t: (19.0, fige)
    assert b.aller(instant("18:15"), instant("18:40")) == []


def test_mesure_du_dedans_figee():
    b = Banc(NORMALE)
    b.dehors = b.prevu = lambda t: 19.0
    vieux = instant("16:00")
    b.releve_dedans = lambda t: (26.0, vieux)
    assert "ouvrir" not in familles(b.aller(instant("17:05"), instant("19:00")))


def test_capteur_au_soleil():
    assert A.capteur_au_soleil(30.0, 25.0, True)
    assert not A.capteur_au_soleil(30.0, 25.0, False) and not A.capteur_au_soleil(28.0, 25.0, True)
    b = Banc(NORMALE)
    b.dehors = b.prevu = lambda t: 19.0
    b.au_soleil = True
    assert "ouvrir" not in familles(b.aller(instant("17:35"), instant("18:30")))
    assert "semble au soleil" in A.explication(b.mem, b.vue, TZ)
    b.au_soleil = False
    assert familles(b.aller(instant("18:35"), instant("19:00"))) == ["ouvrir"]


def test_orage_en_cours():
    b = Banc(NORMALE)
    b.dehors = b.prevu = lambda t: 19.0
    b.temps = "lightning-rainy"
    assert "ouvrir" not in familles(b.aller(instant("17:35"), instant("18:30")))
    b.temps = "cloudy"
    assert familles(b.aller(instant("18:35"), instant("19:00"))) == ["ouvrir"]


def test_sans_thermometre_exterieur():
    b = Banc(NORMALE)
    b.releve_dehors = lambda t: None
    b.dehors = b.prevu = lambda t: 23.5                              # 2,5 °C d'écart : pas assez d'après la météo
    assert "ouvrir" not in familles(b.aller(instant("17:35"), instant("18:30")))
    b.dehors = b.prevu = lambda t: 22.5
    recus = b.aller(instant("18:35"), instant("19:00"))
    assert familles(recus) == ["ouvrir"] and "d'après la météo" in recus[0][2]


def test_verification_pendant_la_nuit_sans_message():
    b = Banc(journee(24.0))
    b.aller(instant("12:00"), instant("21:55"))
    assert b.mem["creneau"]["ouvert"] is None
    assert b.aller(instant("22:00"), instant("01:00", 16)) == []
    assert b.mem["creneau"]["ouvert"] is not None                    # le capteur « moment d'aérer » suit quand même


# ------------------------------------------------------------------ refermer
def test_refermer_en_avance_si_la_mesure_le_montre():
    b = Banc(NORMALE)
    b.aller(instant("12:00"), instant("07:00", 16))
    assert b.mem["creneau"]["ouvert"]
    fin = b.mem["creneau"]["fin"]
    b.dehors = lambda t: 30.0
    recus = b.aller(instant("07:05", 16), instant("07:30", 16))
    assert familles(recus) == ["fermer"] and "maintenant" in recus[0][2] and instant(recus[0][0], 16) < fin
    assert b.mem["creneau"] is None


def test_fraicheur_finie_la_nuit():
    b = Banc(NORMALE)
    b.aller(instant("12:00"), instant("03:00", 16))
    b.dehors = b.prevu = lambda t: 30.0
    recus = b.aller(instant("03:05", 16), instant("09:00", 16))
    assert len(recus) == 1 and recus[0][:2] == ("07:00", "fermer") and "maintenant" in recus[0][2]


def test_rappel_avant_la_fin():
    b = Banc(NORMALE)
    recus = b.aller(instant("12:00"), instant("12:00", 16))
    assert familles(recus).count("fermer") == 1
    heure, _f, texte = recus[-1]
    assert texte.startswith("Si vos fenêtres sont ouvertes, refermez-les avant") and heure >= "07:00"


# ------------------------------------------------------------------ heures, intempéries, changement d'heure
@pytest.mark.parametrize("meteo", [NORMALE, CANICULE, journee(24.0), journee(18.0)])
def test_les_heures_ne_dansent_pas(meteo):
    b = Banc(meteo)
    b.aller(instant("12:00"), instant("20:00"))
    for rang in (0, 1):
        valeurs = [p[rang] for p in b.publies if p]
        assert len(set(valeurs)) <= 3 and all(v % 900 == 0 for v in valeurs)


def test_pluie_orage_vent():
    b = Banc(CANICULE)
    b.points = [[instant("3:00", 16), 22.0, 90, "rainy", 10.0, None]]
    assert "Pluie annoncée vers 3 h : ouvrez les fenêtres abritées." in b.aller(instant("21:00"), instant("21:00"))[0][2]
    debut, fin = instant("1:00", 16), instant("8:00", 16)

    def phrase(*points):
        return A.intemperie([list(p) for p in points], debut, fin, TZ)
    assert phrase((instant("2:00", 16), 20, 90, "lightning", None, None)).startswith("Orage annoncé vers 2 h")
    assert phrase((instant("4:00", 16), 20, 90, "cloudy", 20.0, 70.0)).startswith("Vent fort annoncé vers 4 h")
    assert phrase((instant("9:00", 16), 20, 90, "rainy", 80.0, 90.0)) == "" and phrase((instant("2:00", 16), 20, 90)) == ""


@pytest.mark.parametrize(("mois", "jour"), [(3, 28), (10, 24)])
def test_changement_d_heure(mois, jour):
    """La nuit du changement d'heure, 7 h reste 7 h à l'horloge."""
    soir = instant("21:00", jour, mois)
    assert A.dire_heure(A.a_l_heure(soir, TZ, 7, 1), TZ) == "7 h"
    b = Banc(CANICULE)
    recus = b.aller(soir, instant("12:00", jour + 1, mois))
    assert familles(recus) == ["creneau", "fermer"] and "ouvrez à 1 h" in recus[0][2] and recus[1][0] >= "07:00"


# ------------------------------------------------------------------ apprentissage
def test_apprentissage_de_l_aeration():
    def periode(heures, baisse_h, trou=0):
        mem, t, dedans = {}, 0, 26.0
        for i in range(int(heures * 12) + 1):
            A.suivre_piece(mem, t, True, dedans, 18.0, MODELE)
            t += 300 + (trou if i == 20 else 0)
            dedans -= baisse_h / 12
        return A.suivre_piece(mem, t, False, dedans, 18.0, MODELE), mem
    servi, mem = periode(6, 0.8)
    assert servi and mem["fenetres_vues"] is True and mem["k_aeration"] > coeur.K_AERATION_DEPART
    servi, mem = periode(6, 0.1)                                     # la pièce refroidit comme fermée
    assert servi and mem["fenetres_vues"] is False and mem["nuits_fermees"] == 1 and "k_aeration" not in mem
    servi, mem = periode(2, 0.6)                                     # aérée, trop peu pour savoir ce que vaut une nuit
    assert servi and mem["fenetres_vues"] is True and "k_aeration" not in mem
    assert periode(2, 0.1)[0] is False                               # trop court pour dire qu'elle est restée fermée
    assert "k_aeration" not in periode(4, 0.8, trou=1200)[1]          # un trou efface ce qui précède : il reste moins de 3 h


def nuit(mem, aerees, minute=0):
    """Une nuit de 9 h où aérer est conseillé ; `aerees` : heures pendant lesquelles la pièce l'est vraiment."""
    t, dedans, dehors = mem.pop("t", 0.0) + 15 * H, 26.0, 18.0
    for i in range(9 * 12 + 1):
        A.suivre_piece(mem, t, True, round(dedans, 1), dehors, MODELE)
        k = MODELE["k"] + (0.12 if i // 12 in aerees else 0.0)
        dedans, t = dedans + (dehors - dedans) * k / 12, t + 300
    A.suivre_piece(mem, t, False, round(dedans, 1), dehors, MODELE)
    mem["t"] = t
    json.dumps(mem)


def test_aeration_partielle():
    """Aérer deux heures sur neuf ne fait pas croire qu'une nuit entière rafraîchit peu, ni que la pièce est restée fermée."""
    mem = {}
    nuit(mem, (0, 1))
    assert mem["fenetres_vues"] and mem["nuits_fermees"] == 0 and "k_aeration" not in mem
    nuit(mem, (2, 3, 4, 5))
    assert 0.06 < mem["k_aeration"] < 0.12                           # 30 % de la vitesse vue pendant ces quatre heures


def test_piece_jamais_aeree_ne_compte_plus_puis_revient():
    mem = {}
    for i in range(A.NUITS_FERMEES):
        assert A.piece_aeree(mem)
        nuit(mem, ())
        assert mem["nuits_fermees"] == i + 1
    assert not A.piece_aeree(mem)
    nuit(mem, (4,))
    assert A.piece_aeree(mem) and mem["nuits_fermees"] == 0
    mem["nuits_fermees"] = 9
    A.noter_refus(mem, A.FENETRE_PROBABLE, 24.0, 28.0)           # il fait plus chaud dehors : ce n'est pas rafraîchir
    A.noter_refus(mem, "appris", 24.0, 18.0)
    assert not A.piece_aeree(mem)
    A.noter_refus(mem, A.FENETRE_PROBABLE, 24.0, 18.0)
    assert A.piece_aeree(mem)


def test_heures_de_la_maison_sans_les_pieces_jamais_aerees():
    """Les combles sont brûlants mais personne n'y ouvre : ils ne décident ni des heures, ni de la pièce citée."""
    dehors = [27 - 0.5 * e for e in range(16)] + [19 + 0.5 * e for e in range(coeur.ETAPES - 16)]

    def piece_simple(t, aeree):
        return {"temperature": t, "serie": [t] * coeur.ETAPES, "modele": MODELE, "limite": 25.0, "k": 0.05, "ouverte": False,
                "froid": False, "aeree": aeree}
    toutes = A.calculer({"combles": piece_simple(30.0, True), "chambre": piece_simple(26.0, True)}, dehors, None, 10)
    sans = A.calculer({"combles": piece_simple(30.0, False), "chambre": piece_simple(26.0, True)}, dehors, None, 10)
    seule = A.calculer({"chambre": piece_simple(26.0, True)}, dehors, None, 10)
    assert toutes["piece"] == "combles" and toutes["debut"] < sans["debut"] and sans["comptees"] == ["chambre"]
    assert [sans[c] for c in ("debut", "fin", "gain", "piece")] == [seule[c] for c in ("debut", "fin", "gain", "piece")]
    assert "combles" in sans["plans"]                                # son propre conseil reste affiché
    aucune = A.calculer({"combles": piece_simple(30.0, False), "chambre": piece_simple(26.0, False)}, dehors, None, 10)
    assert (aucune["debut"], aucune["piece"]) == (toutes["debut"], "combles")       # personne n'aère : le conseil reste entier


def test_explication_dit_quelle_piece_ne_compte_pas():
    b = Banc(CANICULE)
    b.aller(instant("21:00"), instant("21:00"))
    b.vue["maison"]["plans"]["c"] = b.vue["maison"]["plans"]["p"]
    texte = A.explication(b.mem, b.vue, TZ, {"p": "Chambre", "c": "Combles"})
    assert texte.endswith("Sans tenir compte de « Combles » : cette pièce n'a pas été aérée ces dernières nuits.")


def test_conseil_non_suivi():
    """La personne n'ouvre jamais : la pièce reste chaude, aucun message ne prétend le contraire."""
    b = Banc(DOUCE)
    b.reagir = False
    recus = b.aller(instant("12:00"), instant("20:00", 16))
    assert b.temperature == 26.0 and "ouvrir" in familles(recus)
    apres = [m[2] for m in recus if m[1] == "fermer"]
    assert apres and all(m.startswith("Si vos fenêtres sont ouvertes") for m in apres)


# ------------------------------------------------------------------ climatisation
def test_etat_de_la_climatisation():
    assert A.etat_clim(None, 0) is None and A.etat_clim(1000, 1000) == "en_marche"
    assert A.etat_clim(1000, 1000 + 5 * MIN) == A.etat_clim(1000, 1000 + 11.9 * H) == "recente"
    assert A.etat_clim(1000, 1000 + 12 * H) is None


def test_climatisation_aucun_conseil():
    """Chaque soir caniculaire avec la climatisation : ni heures, ni « gardez fermé », ni créneau."""
    b = Banc(CANICULE)
    b.clim = lambda t: "en_marche" if A.heure_du_jour(t, TZ) >= 14 else "recente"
    assert b.aller(instant("12:00"), instant("12:00", 16)) == [] and b.mem["creneau"] is None
    assert "La climatisation a tourné" in A.explication(b.mem, b.vue, TZ)


def test_climatisation_lancee_apres_l_annonce():
    """Les heures sont données à 21 h, la climatisation démarre à 21 h 30 : un seul message l'annule."""
    b = Banc(CANICULE)
    b.clim = lambda t: "en_marche" if t >= instant("21:30") else None
    recus = b.aller(instant("12:00"), instant("12:00", 16))
    assert familles(recus) == ["creneau", "fermer"] and recus[1][0] == "21:30"
    assert recus[1][2] == "La climatisation tourne : gardez les fenêtres fermées."
    assert A.explication(b.mem, b.vue, TZ) == recus[1][2]


def test_climatisation_arretee_les_conseils_reviennent():
    b = Banc(CANICULE)
    b.clim = lambda t: "recente" if t < instant("21:30") else None
    recus = b.aller(instant("12:00"), instant("21:55"))
    assert [m[:2] for m in recus] == [("21:30", "creneau")]          # le message du soir part dès qu'il redevient vrai


def test_creneau_ouvert_va_a_son_terme_meme_piece_rafraichie():
    """Fenêtres ouvertes, la pièce est déjà sous sa limite moins 2 °C : la plage annoncée ne disparaît pas."""
    serie, dehors = [21.0] * coeur.ETAPES, [16.0] * coeur.ETAPES
    modele = {"k": 0.02, "g": 0.6, "b": 0.015}
    ferme = coeur.plan_aeration(21.0, serie, dehors, modele, 25, 0.02)
    ouvert = coeur.plan_aeration(21.0, serie, dehors, modele, 25, 0.02, True)
    assert ferme["debut"] is None and ouvert["debut"] == 0 and ouvert["fin"] > 0


def test_ouvrir_au_coucher_dit_quand_dehors_est_encore_plus_chaud():
    """En canicule, ouvrir à 22 h revient au même le matin, mais laisse d'abord entrer de l'air chaud : le message le dit."""
    chaud = Banc(CANICULE, dedans=27.0).aller(instant("20:00"), instant("21:55"))[0][2]
    assert "ouvrir à 22 h convient aussi" in chaud and "encore plus chaud dehors que dedans" in chaud
    tiede = Banc(journee(24.0, 7.0), dedans=26.5).aller(instant("20:00"), instant("21:55"))[0][2]
    assert "ouvrir à 22 h convient aussi" in tiede and "plus chaud dehors que dedans" not in tiede
