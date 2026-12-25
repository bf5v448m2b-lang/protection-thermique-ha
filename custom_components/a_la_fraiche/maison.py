"""Description de la maison (module PUR) : pièces et fenêtres enregistrées, saisie des écrans, reprise de Redoux."""
import json

from . import coeur
from .const import CLE_REGLAGES, LIMITE_MAX, LIMITE_MIN, TYPE_PIECE

DIRECTIONS = {"n": 0, "ne": 45, "e": 90, "se": 135, "s": 180, "so": 225, "o": 270, "no": 315}
INERTIES = ["legere", "moyenne", "lourde"]
INCLINAISONS = {"facade": 90, "toit": 45}
CLASSES_VOLETS = (None, "shutter", "blind", "shade")
OUVRIR_ET_FERMER = 1 | 2                 # CoverEntityFeature.OPEN | CLOSE


def orientation_en_degres(texte):
    """« so » ou « 225 » (« 225° » aussi) -> 225.0 ; None si illisible."""
    t = str(texte or "").strip().lower().replace("°", "").replace(",", ".")
    if t in DIRECTIONS:
        return float(DIRECTIONS[t])
    v = coeur.nombre(t)
    return None if v is None or not 0 <= v <= 360 else v % 360


def orientation_en_texte(degres):
    for code, valeur in DIRECTIONS.items():
        if float(valeur) == float(degres) % 360:
            return code
    return "%g" % degres


def volet_acceptable(attributs):
    """Volet roulant, store intérieur ou volet sans classe, qui sait s'ouvrir et se fermer. Exclus : stores bannes, portes."""
    if attributs.get("device_class") not in CLASSES_VOLETS:
        return False
    capacites = attributs.get("supported_features")
    return capacites is None or int(capacites) & OUVRIR_ET_FERMER == OUVRIR_ET_FERMER


def sait_refroidir(attributs):
    """Entité `climate` qui peut rafraîchir une pièce."""
    return any([str(m) in ("cool", "dry") for m in attributs.get("hvac_modes") or []])


def rafraichit(etat, attributs):
    """Le climatiseur refroidit ou déshumidifie. En mode automatique, seule son action dit s'il rafraîchit ou s'il chauffe."""
    return etat in ("cool", "dry") or (etat in ("auto", "heat_cool") and str(attributs.get("hvac_action")) in ("cooling", "drying"))


def lire_fenetre(saisie):
    """(fenêtre enregistrable, erreurs {champ: code})."""
    obstacle = saisie.get("obstacle") or {}
    erreurs = {}
    orientation = orientation_en_degres(saisie.get("orientation"))
    if orientation is None:
        erreurs["orientation"] = "orientation_invalide"
    bas, haut = obstacle.get("hauteur_min"), obstacle.get("hauteur_max")
    if bas is not None and haut is not None and bas >= haut:
        erreurs["base"] = "obstacle_invalide"
    fenetre = {"surface": float(saisie["surface_vitree"]), "orientation": orientation,
               "inclinaison": INCLINAISONS[saisie.get("emplacement", "facade")], "volet": saisie.get("volet"),
               "piloter": bool(saisie.get("volet") and saisie.get("piloter", True))}
    if bas:
        fenetre["hauteur_min"] = float(bas)
    if haut is not None and haut < 90:
        fenetre["hauteur_max"] = float(haut)
    return fenetre, erreurs


def saisie_fenetre(f):
    """L'inverse : valeurs à remontrer dans l'écran."""
    s = {"surface_vitree": f["surface"], "orientation": orientation_en_texte(f["orientation"]),
         "emplacement": "toit" if f.get("inclinaison", 90) < 90 else "facade", "piloter": f.get("piloter", True)}
    if f.get("volet"):
        s["volet"] = f["volet"]
    obstacle = {c: f[c] for c in ("hauteur_min", "hauteur_max") if f.get(c) is not None}
    if obstacle:
        s["obstacle"] = obstacle
    return s


def accorder_volet(fenetres, fenetre):
    """« Piloter ce volet » vaut pour le volet entier : le dernier choix s'applique à toutes ses fenêtres."""
    for f in fenetres:
        if fenetre["volet"] and f.get("volet") == fenetre["volet"]:
            f["piloter"] = fenetre["piloter"]


def pieces_entree(entree):
    """{identifiant de sous-entrée: données} des pièces."""
    return {i: dict(s.data) for i, s in entree.subentries.items() if s.subentry_type == TYPE_PIECE}


def signature(entree):
    """Tout ce dont le changement demande un rechargement : ni les réglages, ni les limites."""
    options = {c: v for c, v in entree.options.items() if c != CLE_REGLAGES}
    pieces = {i: {c: v for c, v in p.items() if c != "limite"} for i, p in pieces_entree(entree).items()}
    return json.dumps([dict(entree.data), options, pieces], sort_keys=True)


def limite_bornee(valeur):
    v = coeur.nombre(valeur)
    return coeur.LIMITE_DEFAUT if v is None else max(LIMITE_MIN, min(LIMITE_MAX, v))


# ------------------------------------------------------------------ reprise de Redoux
def lire_redoux(options, sous_entrees):
    """Ce que Redoux connaît déjà : {meteo, thermometre, nuages, notification, pieces: [{cle, nom, thermometre, fenetres}]}.
    Seules les pièces dont au moins une fenêtre est décrite sont proposées. Rien n'est modifié chez Redoux."""
    def bloc(nom):
        v = options.get(nom)
        return v if hasattr(v, "get") else {}
    pilotes = bloc("volets_pilotage").get("volets")
    services = bloc("notifications").get("services") or []
    pieces = []
    for s in sous_entrees:
        if s.subentry_type != TYPE_PIECE:
            continue
        fenetres = []
        for f in s.data.get("fenetres") or []:
            surface, orientation = coeur.nombre(f.get("surface")), coeur.nombre(f.get("orientation"))
            if surface is None or surface <= 0 or orientation is None:
                continue
            volet = f.get("volet") or None
            fenetre = {"surface": surface, "orientation": orientation % 360, "inclinaison": 90, "volet": volet,
                       "piloter": bool(volet) and (not pilotes or volet in pilotes)}
            transmission = coeur.nombre(f.get("transmission_volet_ferme"))
            if transmission is not None and 0 <= transmission <= 1:
                fenetre["transmission"] = transmission
            fenetres.append(fenetre)
        if fenetres:
            pieces.append({"cle": s.data.get("cle") or s.unique_id or s.title, "nom": s.data.get("nom") or s.title,
                           "thermometre": s.data.get("sonde"), "fenetres": fenetres})
    return {"meteo": bloc("meteo").get("previsions"), "nuages": bloc("meteo").get("nuages"),
            "thermometre": bloc("exterieur").get("sonde"), "notification": services[0] if services else None, "pieces": pieces}
