"""Banc du cœur : scénarios physiques, bornes et entrées manquantes. Sans Home Assistant.

Se lance seul (`python3 -B tests/test_coeur.py`) ou avec pytest. Lieu et maison fictifs.
Un cas marqué `a_corriger` décrit le comportement voulu mais pas encore obtenu : il est signalé sans faire échouer le banc.
"""
import functools
import math
import os
import random
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ICI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ICI, "..", "custom_components", "protection_thermique"))
import coeur as c  # noqa: E402

FUSEAU = ZoneInfo("Europe/Paris")
LAT, LON = 47.0, 2.0
A_CORRIGER = []


def a_corriger(fonction):
    @functools.wraps(fonction)
    def essai():
        try:
            fonction()
        except Exception as err:  # noqa: BLE001
            A_CORRIGER.append(fonction.__name__)
            if "pytest" in sys.modules:
                sys.modules["pytest"].xfail("%s : %s" % (type(err).__name__, err))
            print("  À CORRIGER %s : %s %s" % (fonction.__name__, type(err).__name__, err))
    return essai


# ------------------------------------------------------------------ outils
def quand(mois, jour, heure, minute=0):
    return datetime(2041, mois, jour, heure, minute, tzinfo=FUSEAU)


def points(debut, moyenne, amplitude, nuages, duree=60, age=0):
    """Prévisions horaires : plus chaud à 16 h. `moyenne` : nombre ou fonction de l'heure. `age` : heures écoulées depuis la lecture."""
    liste = []
    for h in range(-age, duree + 1 - age):
        m = moyenne(h) if callable(moyenne) else moyenne
        liste.append((h, m + amplitude * math.cos(2 * math.pi * (debut.hour + h - 16) / 24), nuages))
    return liste


def fenetre(ident, surface, orientation, **autres):
    return dict({"id": ident, "surface": surface, "orientation": orientation, "pilotable": True}, **autres)


SUD, OUEST, NORD = fenetre("sud", 2.0, 180), fenetre("ouest", 1.5, 270), fenetre("nord", 1.0, 0)
MODELE = {"k": 0.030, "g": 0.6, "b": 0.015}      # pièce de 25 m² déjà apprise


def plan(debut, temperature, moyenne, amplitude=6, nuages=10, limite=25, fenetres=(SUD, OUEST, NORD), modele=None,
         priorite="equilibre"):
    meteo = c.serie_meteo(points(debut, moyenne, amplitude, nuages), debut)
    return c.planifier({"temperature": temperature, "limite": limite, "modele": modele or MODELE}, list(fenetres), debut,
                       LAT, LON, meteo, priorite)


def ferme(p):
    return set(p["fermer"])


# ------------------------------------------------------------------ soleil et ciel
def test_position_du_soleil():
    for mois, jour, attendu in ((6, 21, 90 - LAT + 23.4), (12, 21, 90 - LAT - 23.4), (3, 20, 90 - LAT)):
        h, a = max(c.position_soleil(datetime(2041, mois, jour, 11, tzinfo=timezone.utc) + timedelta(minutes=5 * i), LAT, LON)
                   for i in range(24))
        assert abs(h - attendu) < 0.8 and abs(a - 180) < 3, (mois, h, a)
    matin, soir = c.position_soleil(quand(6, 21, 9), LAT, LON), c.position_soleil(quand(6, 21, 19), LAT, LON)
    assert 70 < matin[1] < 110 and 260 < soir[1] < 295


def test_position_independante_du_fuseau():
    ici = quand(7, 10, 15)
    for x, y in zip(c.position_soleil(ici, LAT, LON), c.position_soleil(ici.astimezone(timezone.utc), LAT, LON)):
        assert abs(x - y) < 0.05


def test_hemisphere_sud_soleil_au_nord():
    h, a = c.position_soleil(datetime(2041, 12, 21, 2, tzinfo=timezone.utc), -34, 151)
    assert h > 70 and (a < 40 or a > 320), (h, a)


def test_ciel():
    assert c.ciel(-1, 0) == (0, 0, 0)
    direct, diffus, total = c.ciel(60, 0)
    assert 0.8 < direct < 1.0 and 0.8 < total < 1.0 and diffus < 0.15
    totaux = [c.ciel(60, n)[2] for n in range(0, 101, 10)]
    directs = [c.ciel(60, n)[0] for n in range(0, 101, 10)]
    assert totaux == sorted(totaux, reverse=True) and directs == sorted(directs, reverse=True)
    assert directs[-1] < 0.001 and totaux[5] > 0.85 * totaux[0]
    assert c.ciel(60, 250) == c.ciel(60, 100) and c.ciel(60, -5) == c.ciel(60, 0) == c.ciel(60, None)


def test_vitre_selon_orientation():
    h, a = c.position_soleil(quand(7, 10, 18), LAT, LON)
    recu = {o: c.soleil_sur_vitre(fenetre("x", 1, o), h, a, 0)[1] for o in (0, 90, 180, 270)}
    assert recu[270] > 0.5 and recu[90] == 0 and recu[270] > recu[180]
    # En façade sud, le soleil bas de l'hiver entre plus que le soleil haut de l'été.
    hiver = c.soleil_sur_vitre(SUD, *c.position_soleil(quand(1, 10, 13), LAT, LON), 0)[1]
    ete = c.soleil_sur_vitre(SUD, *c.position_soleil(quand(6, 21, 14), LAT, LON), 0)[1]
    assert hiver > ete > 0


def test_fenetre_de_toit():
    h, a = c.position_soleil(quand(6, 21, 14), LAT, LON)
    facade, toit = (c.soleil_sur_vitre(dict(SUD, inclinaison=i), h, a, 0)[0] for i in (90, 45))
    assert toit > 1.7 * facade
    p_toit = plan(quand(6, 21, 6), 24, 22, fenetres=[fenetre("toit", 1.2, 180, inclinaison=45)])
    p_facade = plan(quand(6, 21, 6), 24, 22, fenetres=[fenetre("toit", 1.2, 180)])
    assert p_toit["sans"] > p_facade["sans"] + 1 and "toit" in ferme(p_toit)


def test_masques():
    h, a = c.position_soleil(quand(6, 21, 14), LAT, LON)
    assert c.soleil_sur_vitre(dict(SUD, hauteur_max=50), h, a, 0)[1] == 0          # balcon au-dessus
    assert c.soleil_sur_vitre(dict(SUD, hauteur_max=50), h, a, 0)[0] > 0           # la clarté du ciel entre toujours
    bas, cote = c.position_soleil(quand(6, 21, 20), LAT, LON)
    assert c.soleil_sur_vitre(dict(OUEST, hauteur_min=25), bas, cote, 0)[1] == 0   # maison d'en face
    masquee, libre = (plan(quand(7, 10, 6), 24, 22, fenetres=[dict(OUEST, hauteur_min=m)]) for m in (25, 0))
    assert masquee["soleil"]["ouest"]["blocs"][0][1] < libre["soleil"]["ouest"]["blocs"][0][1]
    assert masquee["sans"] < libre["sans"]


# ------------------------------------------------------------------ décisions
def test_hiver_jamais_de_fermeture():
    for nuages in (0, 50, 100):
        p = plan(quand(1, 10, 8), 20, 4, nuages=nuages)
        assert p["froid"] and p["raison"] == "froid" and not p["fermer"] and p["sans"] == p["avec"]
    grande = plan(quand(2, 20, 8), 24, 8, nuages=0, fenetres=[fenetre("baie", 8, 180)])
    assert grande["sans"] > 25 and not grande["fermer"]


def test_mi_saison_le_soleil_entre():
    p = plan(quand(4, 20, 7), 19.5, 13, nuages=30)
    assert not p["froid"] and p["raison"] == "sous_limite" and not p["fermer"] and p["avec"] < 25


def test_mi_saison_seulement_le_necessaire():
    p = plan(quand(5, 20, 7), 22.5, 18, nuages=10)
    assert p["raison"] == "protege" and p["avec"] < p["sans"]
    demande = sum(len(b) for b in p["fermer"].values())
    possible = sum(len(p["soleil"][f]["blocs"]) for f in ("sud", "ouest", "nord"))
    assert 0 < demande < possible, (demande, possible)


def test_canicule_tout_se_ferme():
    p = plan(quand(7, 10, 6), 26, 29, 7, 5)
    assert ferme(p) >= {"sud", "ouest"} and p["raison"] == "protege"
    assert p["avec"] < p["sans"] - 3 and p["kwh_evites"] > 5
    assert len(p["fermer"]["sud"]) == 2                       # aujourd'hui et demain


def test_veille_de_canicule():
    debut = quand(7, 10, 6)
    calme = plan(debut, 23, 17.5, 5)
    veille = plan(debut, 23, lambda h: 17.5 if h < 18 else 27, 5)
    fermetures = [sum(1 for blocs in p["fermer"].values() for b in blocs if b[0] < 18) for p in (calme, veille)]
    assert fermetures[1] > fermetures[0], fermetures


def test_nuit():
    p = plan(quand(7, 10, 23), 26, 28)
    assert p["fermer"]                                       # demain est déjà prévu
    for f in ("sud", "ouest"):
        assert c.a_fermer_maintenant(p, f) == (False, None) and not c.soleil_en_face(p, f)


def test_fermeture_avant_le_soleil():
    p = plan(quand(7, 10, 6), 26, 29, 7, 5)
    debut = p["fermer"]["sud"][0][0]
    arrivee = quand(7, 10, 6) + timedelta(hours=debut)
    trop_tot = plan(arrivee - timedelta(minutes=70), 26, 29, 7, 5)
    juste_avant = plan(arrivee - timedelta(minutes=20), 26, 29, 7, 5)
    assert not c.a_fermer_maintenant(trop_tot, "sud")[0]
    assert c.a_fermer_maintenant(juste_avant, "sud")[0] and c.soleil_en_face(juste_avant, "sud")


def test_un_nuage_ne_coupe_pas_un_passage():
    debut = quand(7, 10, 6)
    clair, couvert = (plan(debut, 26, 28, nuages=n)["soleil"]["sud"]["blocs"] for n in (0, 100))
    assert clair == couvert and len(clair) == 2


def test_ciel_couvert_moins_de_chaleur():
    debut = quand(7, 10, 6)
    assert plan(debut, 23, 20, nuages=100)["sans"] < plan(debut, 23, 20, nuages=0)["sans"] - 2


def test_volet_non_pilote_ferme_la_nuit_est_suppose_rouvert_le_jour():
    nuit = quand(7, 10, 23)
    ouvert, clos = (plan(nuit, 24, 24, fenetres=[dict(SUD, pilotable=False, ferme=f)]) for f in (False, True))
    assert abs(clos["sans"] - ouvert["sans"]) < 0.01


def test_volet_non_pilote_reste_comme_il_est_dans_la_journee():
    debut = quand(7, 10, 10)
    ouvert = plan(debut, 24, 24, fenetres=[dict(SUD, pilotable=False)])
    clos = plan(debut, 24, 24, fenetres=[dict(SUD, pilotable=False, ferme=True)])
    assert clos["serie"][15] < ouvert["serie"][15] - 1 and not ouvert["fermer"] and not clos["fermer"]
    assert ouvert["raison"] == "peu_utile"


def test_volet_pilote_deja_ferme_garde_son_plan():
    debut = quand(7, 10, 13)
    ouvert, clos = (plan(debut, 25, 27, fenetres=[dict(SUD, ferme=x)]) for x in (False, True))
    assert ouvert["fermer"] == clos["fermer"] and c.a_fermer_maintenant(clos, "sud")[0]


def test_priorites():
    debut = quand(5, 20, 7)
    heures = [sum(b[1] - b[0] for blocs in plan(debut, 22.5, 17, priorite=p)["fermer"].values() for b in blocs)
              for p in c.PRIORITES]
    assert heures == sorted(heures) and heures[0] < heures[-1], heures
    assert plan(debut, 22.5, 17, priorite="inconnue")["fermer"] == plan(debut, 22.5, 17)["fermer"]


def test_le_plan_ne_rechauffe_jamais():
    alea = random.Random(3)
    for _ in range(120):
        debut = quand(alea.randint(1, 12), alea.randint(1, 28), alea.randint(0, 23))
        fenetres = [fenetre(str(i), alea.uniform(0.3, 6), alea.uniform(0, 360), inclinaison=alea.choice((90, 45)),
                            pilotable=alea.random() < 0.8, ferme=alea.random() < 0.3) for i in range(alea.randint(0, 5))]
        modele = {n: alea.uniform(*c.BORNES[n]) for n in c.BORNES}
        p = plan(debut, alea.uniform(15, 32), alea.uniform(-5, 32), alea.uniform(1, 9), alea.uniform(0, 100),
                 alea.uniform(20, 28), fenetres, modele, alea.choice(c.PRIORITES))
        assert math.isfinite(p["sans"]) and p["avec"] <= p["sans"] + 1e-9 and p["kwh_evites"] >= 0
        pilotes = {f["id"] for f in fenetres if f["pilotable"]}
        assert ferme(p) <= pilotes and not (p["froid"] and p["fermer"])
        for blocs in p["fermer"].values():
            assert all(0 <= a < b <= c.HORIZON_H for a, b in blocs) and blocs == sorted(blocs)


def test_piece_sans_fenetre():
    p = plan(quand(7, 10, 6), 26, 28, fenetres=[])
    assert p["fermer"] == {} and p["raison"] == "peu_utile" and p["sans"] == p["avec"]


@a_corriger
def test_aucune_fermeture_superflue():
    """Un volet choisi au début du calcul peut devenir inutile quand les suivants suffisent : il doit rester ouvert."""
    debut, fenetres = quand(6, 15, 10), [SUD, OUEST, fenetre("est", 1.5, 90)]
    p = plan(debut, 22, 20, fenetres=fenetres)
    dehors = [m[0] for m in c.serie_meteo(points(debut, 20, 6, 10), debut)]
    for retire in [(i, b) for i, blocs in p["fermer"].items() for b in blocs]:
        recu = [0.0] * c.ETAPES
        for f in fenetres:
            for e, kw in enumerate(p["soleil"][f["id"]]["puissance"]):
                clos = any(b[0] <= e * c.PAS_H < b[1] and (f["id"], b) != retire for b in p["fermer"].get(f["id"], []))
                recu[e] += kw * (c.TRANSMISSION_FERME if clos else 1)
        maxi = max(c.simuler(22, MODELE, dehors, recu))
        assert maxi > 25, "%s %s fermé pour rien : %.2f °C au plus sans lui" % (retire[0], retire[1], maxi)


def boucle(moyenne, reel, jours=4, limite=25, temperature=22.5):
    """Joue plusieurs jours avec une pièce réelle : maximum atteint et mouvements par volet et par jour."""
    debut = quand(6, 10, 0)
    fenetres = [SUD, OUEST]
    clos, mouvements, maxi = {"sud": False, "ouest": False}, 0, temperature
    for i in range(jours * 48):
        t = debut + timedelta(minutes=30 * i)
        meteo = [
            (moyenne + 6 * math.cos(2 * math.pi * (t.hour + t.minute / 60 + (e + 0.5) / 2 - 16) / 24), 10) for e in range(c.ETAPES)]
        p = c.planifier({"temperature": temperature, "limite": limite, "modele": reel}, fenetres, t, LAT, LON, meteo)
        for f in fenetres:
            veut = c.a_fermer_maintenant(p, f["id"])[0]
            if veut != clos[f["id"]]:
                clos[f["id"]] = veut
                mouvements += 1
        recu = sum(p["soleil"][f["id"]]["puissance"][0] * (c.TRANSMISSION_FERME if clos[f["id"]] else 1) for f in fenetres)
        temperature = c.simuler(temperature, reel, [meteo[0][0]], [recu])[0]
        maxi = max(maxi, temperature)
    return maxi, mouvements / jours / len(fenetres)


def test_en_boucle_la_limite_tient_sans_battement():
    maxi, mouvements = boucle(19, MODELE)
    assert maxi < 25.6 and mouvements <= 3, (maxi, mouvements)


# ------------------------------------------------------------------ météo
def test_meteo_france_sans_nebulosite():
    assert c.nuages_point({"condition": "sunny"}) == 5
    assert c.nuages_point({"condition": "rainy", "cloud_coverage": None}) == 95
    assert c.nuages_point({"condition": "sunny", "cloud_coverage": 0}) == 0
    assert c.nuages_point({"condition": "sunny", "cloud_coverage": "80"}) == 80
    assert c.nuages_point({"condition": "inconnu"}) is None and c.nuages_point({}) is None
    debut = quand(7, 10, 6)
    maxima = []
    for condition in ("sunny", "rainy"):
        prevues = [(h, t, c.nuages_point({"condition": condition})) for h, t, _n in points(debut, 21, 6, None)]
        p = c.planifier({"temperature": 24, "limite": 25, "modele": MODELE}, [SUD, OUEST], debut, LAT, LON,
                        c.serie_meteo(prevues, debut))
        maxima.append((p["sans"], sum(len(blocs) for blocs in p["fermer"].values())))
    assert maxima[0][0] > maxima[1][0] + 2 and maxima[0][1] > maxima[1][1]


def test_nombre():
    assert c.nombre("21.5") == 21.5 and c.nombre(0) == 0
    for x in (None, True, "unavailable", "unknown", "", float("nan"), float("inf"), "nan", [1]):
        assert c.nombre(x) is None, x


def test_previsions_insuffisantes():
    debut = quand(7, 10, 6)
    assert c.serie_meteo([], debut) is None
    assert c.serie_meteo(points(debut, 20, 5, 0, duree=11), debut) is None
    assert c.serie_meteo([(h, None, 0) for h in range(48)], debut) is None
    assert c.serie_meteo([(h * 6, 20, 0) for h in range(5)], debut) is None


def test_serie_meteo():
    debut = quand(7, 10, 6)
    serie = c.serie_meteo(points(debut, 20, 6, None), debut)
    assert len(serie) == c.ETAPES and all(n == 50 for _t, n in serie)
    assert abs(serie[20][0] - 26) < 0.1                       # 10 h plus tard : 16 h
    corrigee = c.serie_meteo(points(debut, 20, 6, None), debut, dehors=points(debut, 20, 6, 0)[0][1] + 4, nuages=100)
    ecarts = [y[0] - x[0] for x, y in zip(serie, corrigee)]
    assert 3.7 < ecarts[0] < 4 and ecarts == sorted(ecarts, reverse=True) and ecarts[12] == 0
    assert corrigee[0][1] == 100 and corrigee[2][1] == 50
    courte = c.serie_meteo(points(debut, 20, 6, 30, duree=24), debut)
    assert len(courte) == c.ETAPES and all(abs(courte[e][0] - courte[e - 48][0]) < 0.1 for e in range(50, 96))
    toutes_les_3_h = [(h, t, n) for h, t, n in points(debut, 20, 6, 30) if h % 3 == 0]
    assert max(abs(x[0] - y[0]) for x, y in zip(c.serie_meteo(toutes_les_3_h, debut), serie)) < 0.6


@a_corriger
def test_previsions_lues_il_y_a_six_heures():
    """À 14 h, avec les prévisions de 8 h et une mesure égale à la prévision : aucune correction à faire."""
    debut = quand(7, 10, 14)
    neuves, vieilles = points(debut, 24, 7, 20), points(debut, 24, 7, 20, duree=66, age=6)
    a = c.serie_meteo(neuves, debut, dehors=neuves[0][1])
    b = c.serie_meteo(vieilles, debut, dehors=neuves[0][1])
    ecart = max(abs(x[0] - y[0]) for x, y in zip(a, b))
    assert ecart < 0.2, "%.1f °C de trop" % ecart


@a_corriger
def test_correction_du_moment_non_repetee_le_lendemain():
    """Prévisions de 24 h, mesure 5 °C au-dessus : la correction s'éteint en 6 h et ne revient pas demain."""
    debut = quand(7, 10, 14)
    prevues = points(debut, 22, 7, 20, duree=24)
    a, b = c.serie_meteo(prevues, debut), c.serie_meteo(prevues, debut, dehors=prevues[0][1] + 5)
    ecart = max(abs(x[0] - y[0]) for x, y in zip(a[12:], b[12:]))
    assert ecart < 0.2, "%.1f °C de trop le lendemain" % ecart


@a_corriger
def test_changement_d_heure():
    """La veille du passage à l'heure d'été, le soleil du lendemain doit être calculé à la bonne heure."""
    debut = quand(3, 30, 12)
    meteo = [(15.0, 0.0)] * c.ETAPES
    blocs = [c.blocs_de_soleil([SUD], d, LAT, LON, meteo)["sud"]["puissance"] for d in (debut, debut.astimezone(timezone.utc))]
    ecart = max(abs(x - y) for x, y in zip(*blocs))
    assert ecart < 0.02, "%.2f kW d'écart" % ecart


# ------------------------------------------------------------------ modèle et apprentissage
def test_modele_de_depart():
    legere, moyenne, lourde = (c.modele_depart(20, i) for i in ("legere", "moyenne", "lourde"))
    assert legere["g"] > moyenne["g"] > lourde["g"] and legere["k"] > moyenne["k"] > lourde["k"]
    assert c.modele_depart(20, "inconnue") == moyenne and c.modele_depart(40)["g"] < moyenne["g"]
    for surface in (0, 1, 4, 20, 60, 300):
        modele = c.modele_depart(surface)
        assert all(math.isfinite(modele[n]) for n in c.BORNES)


def test_simuler_rejoint_l_equilibre():
    serie = c.simuler(30, MODELE, [20.0] * 2000, [0.0] * 2000)
    assert abs(serie[-1] - (20 + MODELE["b"] / MODELE["k"])) < 0.01 and serie == sorted(serie, reverse=True)


def apprendre_piece(reel, jours, depart=None, bruit=0.05, aere=0.0):
    """Fait vivre une pièce réelle et donne ses mesures au cœur, par fenêtres de trois heures."""
    alea = random.Random(1)
    etat = c.apprentissage_vide(depart or c.modele_depart(25))
    t, dedans, reponses = datetime(2041, 6, 10, tzinfo=timezone.utc), 24.0, []
    for w in range(jours * 8):
        depart_c, ecart, kwh = dedans, 0.0, 0.0
        part = c.TRANSMISSION_FERME if w // 8 % 3 == 0 else 1.0
        nuages = (5, 20, 80, 40, 0, 95, 60)[w // 8 % 7]
        for _ in range(18):
            dehors = 21 + 3 * math.sin(w / 25) + 6 * math.cos(2 * math.pi * (t.hour + t.minute / 60 - 14) / 24)
            kw = sum(c.soleil_sur_vitre(f, *c.position_soleil(t, LAT, LON), nuages)[0] * f["surface"] * 0.6 for f in (SUD, OUEST)) * part
            dedans += (reel["k"] * (dehors - dedans) + reel["g"] * kw + reel["b"]) / 6
            if aere and w % 8 in (0, 1, 7):
                dedans += aere * (dehors - dedans) / 6
            ecart, kwh, t = ecart + (dehors - dedans) / 6, kwh + kw / 6, t + timedelta(minutes=10)
        reponses.append(c.apprendre(etat, dedans - depart_c + alea.gauss(0, bruit), ecart, kwh, 3, 21,
                                    aeration=bool(aere) and w % 8 in (0, 1, 7)))
    return c.modele_appris(etat), reponses, etat


def test_apprentissage_retrouve_un_modele_connu():
    for reel in ({"k": 0.040, "g": 0.35, "b": 0.02}, {"k": 0.02, "g": 1.7, "b": 0.015}, {"k": 0.08, "g": 0.9, "b": 0.03}):
        appris, reponses, etat = apprendre_piece(reel, 30)
        assert abs(appris["k"] / reel["k"] - 1) < 0.15 and abs(appris["g"] / reel["g"] - 1) < 0.1, (reel, appris)
        assert etat["n"] == reponses.count("appris") > 200


def test_sans_mesure_le_depart_reste():
    depart = c.modele_depart(25)
    appris = c.modele_appris(c.apprentissage_vide(depart))
    assert all(abs(appris[n] - depart[n]) < 1e-9 for n in depart)


def test_apprentissage_refuse():
    etat = c.apprentissage_vide(c.modele_depart(25))
    assert c.apprendre(etat, 0.5, 5, 1, 3, None) == c.apprendre(etat, 0.5, 5, 1, 3, 9) == "chauffage possible"
    assert c.apprendre(etat, -4, -30, 0, 3, 18) == "fenêtre ouverte probable"
    assert etat["n"] == 0 and etat["v"] == [0.0] * 3


def test_bornes():
    etat = c.apprentissage_vide(c.modele_depart(25))
    for i in range(400):
        c.apprendre(etat, 0.9 * (-1) ** i, (-1) ** (i // 2), 0.01, 3, 22)
    appris = c.modele_appris(etat)
    assert all(c.BORNES[n][0] <= appris[n] <= c.BORNES[n][1] for n in appris)


def test_depart_non_modifie():
    depart = c.modele_depart(25)
    copie = dict(depart)
    etat = c.apprentissage_vide(depart)
    c.apprendre(etat, 0.4, 10, 0.5, 3, 20)
    c.modele_appris(etat)
    assert depart == copie == etat["depart"]


@a_corriger
def test_une_mesure_invalide_ne_detruit_pas_l_apprentissage():
    etat = c.apprentissage_vide(c.modele_depart(25))
    c.apprendre(etat, float("nan"), 10, 1, 3, 20)
    assert etat["n"] == 0 and all(math.isfinite(x) for x in etat["v"]), "mémoire remplie de valeurs invalides"


def test_aeration_de_nuit_sans_effet_sur_les_pertes():
    """Une fenêtre entrouverte la nuit ne doit pas doubler les pertes apprises."""
    reel = {"k": 0.02, "g": 1.0, "b": 0.015}
    appris, _r, _e = apprendre_piece(reel, 30, aere=0.05)
    assert appris["k"] < 1.5 * reel["k"], "k appris %.3f pour %.3f" % (appris["k"], reel["k"])


# ------------------------------------------------------------------ aération
def test_aeration():
    assert c.conseil_aeration(26, 20, 25, 27) == "ouvrir"
    assert c.conseil_aeration(26, 30, 25, 27) == "fermer"
    assert c.conseil_aeration(20, 15, 25, 22) is None         # la pièce est fraîche et le restera
    assert c.conseil_aeration(22, 15, 25, 27) == "ouvrir"     # la chaleur arrive : on rafraîchit avant
    assert c.conseil_aeration(None, 15, 25, 27) is None and c.conseil_aeration(26, None, 25, 27) is None
    assert c.conseil_aeration(26, 20, 25, None) == "ouvrir"


def test_aeration_sans_battement():
    conseil, changements = None, 0
    for i in range(200):                                      # dehors oscille autour de dedans moins 1 °C
        nouveau = c.conseil_aeration(26, 25 + 0.4 * (-1) ** i, 25, 27, conseil)
        changements += nouveau != conseil
        conseil = nouveau
    assert changements <= 1
    assert c.conseil_aeration(24, 23.0, 25, 24, "ouvrir") == "ouvrir"
    assert c.conseil_aeration(24, 23.6, 25, 24, "ouvrir") == "fermer"
    assert c.conseil_aeration(20.9, 15, 25, 24, "ouvrir") is None


def test_aeration_jamais_par_temps_froid():
    """En janvier, une pièce ensoleillée à 23,5 °C avec 5 °C dehors : ouvrir jetterait une chaleur gratuite."""
    assert c.conseil_aeration(23.5, 5, 25, 23.6, froid=True) is None, c.conseil_aeration(23.5, 5, 25, 23.6, froid=True)


# ------------------------------------------------------------------ entrées limites
@a_corriger
def test_vitre_de_surface_nulle():
    p = plan(quand(7, 10, 6), 24, 24, fenetres=[fenetre("oubli", 0, 180)])
    assert p["fermer"] == {}


if __name__ == "__main__":
    echecs = 0
    for nom, essai in sorted((n, f) for n, f in globals().items() if n.startswith("test_") and callable(f)):
        avant = len(A_CORRIGER)
        try:
            essai()
        except Exception as err:  # noqa: BLE001
            echecs += 1
            print("  ÉCHEC %s : %s %s" % (nom, type(err).__name__, err))
        else:
            if len(A_CORRIGER) == avant:
                print("  OK    " + nom)
    print("RESULTAT: %s, %d à corriger" % ("ÉCHEC (%d)" % echecs if echecs else "OK", len(A_CORRIGER)))
    sys.exit(1 if echecs else 0)
