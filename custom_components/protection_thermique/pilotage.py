"""Règles de pilotage des volets (module PUR : ni Home Assistant, ni entrée-sortie, ni horloge).

Les instants sont des secondes (temps universel). La mémoire d'un volet est un dictionnaire enregistrable en JSON :
  vu, vu_h, position   dernier état stable observé, et quand
  notre                « soleil » ou « nuit » si NOUS l'avons fermé, sinon None
  virtuel              vrai si cette fermeture est simulée (rien n'a été commandé)
  ordre                dernier ordre envoyé {etat, h, essai, motif, fini, echec}
  mouvement, jour, nb  dernier mouvement, et nombre de mouvements automatiques du jour
  geste, passage       fin du respect d'un geste (h) ; vrai si ce respect dure jusqu'à la fin du passage du soleil
  sans_besoin          depuis quand le plan ne demande plus la fermeture
  defaut               {etat, jour} si le volet n'a pas répondu
  protegeait           vrai si, au dernier passage, ce volet fermé protégeait la pièce
  nuit                 jour de la dernière fermeture de nuit (une seule par soir)
`observer` note ce qui a bougé et qui l'a fait ; `decider` applique les règles et prépare l'ordre suivant."""
from datetime import timedelta

from . import aeration, coeur

OUVERT, FERME = "open", "closed"
MINUTE, HEURE = 60.0, 3600.0

DELAI_ORDRE_S = 3 * MINUTE               # un volet doit avoir atteint l'état demandé
RETARD_ADMIS_S = 15 * MINUTE             # un volet déclaré muet qui bouge enfin répond encore à notre ordre
GESTE_S = 2 * HEURE
ABSENCE_S = 15 * MINUTE                  # état vu avant un arrêt plus long : sa différence n'est pas un geste
ENTRE_MOUVEMENTS_S = 20 * MINUTE
MOUVEMENTS_JOUR = 6
SANS_BESOIN_S = 60 * MINUTE
SOLEIL_RESTANT_H = 1.0
ECART_POSITION = 5.0
POSITION_FERMEE = 3.0                    # un volet mal réglé s'arrête parfois à 1 ou 2 % : il est fermé
BIENTOT_H = 2.0                          # un volet fermé que le soleil demandera d'ici là reste fermé

MESURE_FIGEE_S = 6 * HEURE
DERNIERE_VALEUR_S = 24 * HEURE
PREVISIONS_VALABLES_S = 6 * HEURE
PREVISIONS_ALERTE_S = 3 * HEURE
REPLI_MIN, REPLI_MAX = 20.0, 26.0

NUIT_DEBUT_H, NUIT_FIN_H = 0.5, 3.5      # isolation de nuit : fermeture de 30 min à 3 h 30 après le coucher
HAUTEUR_LEVER = -0.83                    # bord supérieur du soleil à l'horizon



def degres(valeur):
    """« 24,5 °C » (« 25 °C » si le nombre est rond)."""
    texte = "%.1f" % valeur
    if texte.endswith(".0"):
        texte = texte[:-2]
    return texte.replace(".", ",") + " °C"


# ------------------------------------------------------------------ volet : qui a bougé ?
def volet_vide():
    return {"vu": None, "vu_h": None, "position": None, "notre": None, "virtuel": False, "ordre": None, "mouvement": None,
            "jour": None, "nb": 0, "geste": None, "passage": False, "sans_besoin": None, "defaut": None, "protegeait": False,
            "nuit": None}


def etat_net(etat, position):
    """État du volet : « open » à quelques pour cent près de la fermeture complète vaut fermé."""
    return FERME if etat == OUVERT and position is not None and position <= POSITION_FERMEE else etat


def _ordre_repond(ordre, sens, maintenant):
    """Ce mouvement vers `sens` est-il la réponse à notre dernier ordre ?"""
    if not ordre or ordre["etat"] != sens:
        return False
    age = maintenant - ordre["h"]
    return not ordre["fini"] or age <= DELAI_ORDRE_S or (bool(ordre.get("echec")) and age <= RETARD_ADMIS_S)


def _oublier_ordre(mem):
    mem["ordre"] = None


def _rendre(mem):
    """Quelqu'un d'autre a bougé ce volet : il n'est plus à nous."""
    _oublier_ordre(mem)
    mem["notre"], mem["virtuel"] = None, False


def _geste(mem, maintenant, sens, protegeait):
    """Une personne a décidé : deux heures de repos, et jusqu'à la fin du passage du soleil si elle refuse la protection."""
    mem["geste"] = maintenant + GESTE_S
    mem["passage"] = sens == OUVERT and (protegeait or mem["passage"])
    _rendre(mem)
    return "geste"


def observer(mem, etat, position, maintenant, ordre_autre=None):
    """Compare l'état d'un volet au dernier état stable. `ordre_autre` : {etat, h} du dernier ordre d'un autre système.
    Rend None (rien), « nous », « autre », « inconnu » (changé pendant un arrêt) ou « geste » (une personne)."""
    ordre = mem["ordre"]
    en_attente = bool(ordre and not ordre["fini"])
    if etat not in (OUVERT, FERME):                  # en course, indisponible ou inconnu : on attend un état stable
        if en_attente and etat == ("closing" if ordre["etat"] == OUVERT else "opening"):
            ordre["inverse"] = True                  # quelqu'un renverse le mouvement que nous avons demandé
        return None
    avant, avant_h, avant_position = mem["vu"], mem["vu_h"], mem["position"]
    mem["vu"], mem["vu_h"] = etat, maintenant
    if avant is None:
        mem["position"] = position
        return None
    sens = None
    if etat != avant:
        sens = etat
    elif position is not None and avant_position is not None and abs(position - avant_position) > ECART_POSITION:
        sens = OUVERT if position > avant_position else FERME
    # La position de référence ne suit pas les petites variations : une suite de petits pas finit par se voir.
    if position is not None and (sens is not None or avant_position is None):
        mem["position"] = position
    refus = bool(en_attente and ordre["etat"] == FERME and ordre["motif"] == "soleil")
    if sens is None:
        if en_attente and ordre["etat"] == etat:
            _confirmer(mem, etat)
        elif en_attente and ordre.get("inverse"):
            mem["mouvement"] = maintenant
            return _geste(mem, maintenant, etat, refus)
        return None
    mem["mouvement"] = maintenant
    mem["defaut"] = None
    if _ordre_repond(ordre, sens, maintenant):
        if ordre["etat"] == etat:
            _confirmer(mem, etat)
        return "nous"
    if ordre_autre and ordre_autre["etat"] == sens and -5 <= maintenant - ordre_autre["h"] <= DELAI_ORDRE_S:
        _rendre(mem)
        return "autre"
    if maintenant - avant_h > ABSENCE_S:
        _rendre(mem)
        return "inconnu"
    protegeait = avant == FERME and (mem["notre"] == "soleil" or mem["protegeait"])
    return _geste(mem, maintenant, sens, protegeait or refus)


def _confirmer(mem, etat):
    """Notre ordre est exécuté."""
    ordre = mem["ordre"]
    ordre["fini"], ordre["echec"] = True, False
    mem["defaut"] = None
    mem["notre"] = ordre["motif"] if etat == FERME else None
    mem["virtuel"] = False


def refermer_par_un_autre(mem, ordre_autre):
    """Un autre système a demandé la fermeture après la nôtre : ce volet n'est plus à nous, il ne sera pas rouvert."""
    if mem["notre"] and not mem["virtuel"] and ordre_autre and ordre_autre["etat"] == FERME and mem["ordre"] \
            and ordre_autre["h"] > mem["ordre"]["h"]:
        _rendre(mem)
        return True
    return False


def quitter_simulation(mem):
    """Le pilotage devient réel : les fermetures simulées et leurs compteurs n'ont jamais existé."""
    if mem["virtuel"]:
        mem["notre"], mem["virtuel"] = None, False
    mem["mouvement"], mem["nb"], mem["nuit"] = None, 0, None


# ------------------------------------------------------------------ volet : que faire ?
def verrouille(mem, maintenant):
    """Une personne a décidé : on n'y touche plus pour l'instant."""
    return bool(mem["passage"] or (mem["geste"] is not None and maintenant < mem["geste"]))


def doit_rester_ferme(mem, etat, c):
    """Le soleil demande que ce volet soit fermé, ou va le demander d'ici deux heures s'il l'est déjà (information donnée à
    l'autre intégration, qui ne l'ouvrira pas). Un volet qu'une personne vient de rouvrir n'est pas réclamé."""
    if not c["protection"] or (etat != FERME and verrouille(mem, c["h"])):
        return False
    if etat == FERME and (c["bientot"] or (mem["notre"] == "soleil" and c["en_face"])):
        return True
    return bool(c["demande"])


def souhait(mem, etat, c):
    """(action, motif, raison) : « fermer », « ouvrir » ou None, d'après les seules règles du soleil et de la nuit.

    c : {h, jour, heure (heure locale, en heures), ouverture (idem), demande (vrai, faux ou None sans prévisions), bientot
    (fermeture prévue d'ici deux heures), en_face, reste_h (soleil restant), soleil_leve, depuis_coucher_h ou None, froid
    (vrai, faux ou None), protection, isolation}."""
    if etat == OUVERT:
        if c["protection"] and c["demande"]:
            return "fermer", "soleil", "le soleil ferait trop chauffer la pièce"
        nuit = c["depuis_coucher_h"]
        if c["isolation"] and c["froid"] and nuit is not None and NUIT_DEBUT_H <= nuit <= NUIT_FIN_H \
                and mem.get("nuit") != c["jour"]:
            return "fermer", "nuit", "la nuit est froide, le volet fermé garde la chaleur"
        if c["demande"] is None and c["protection"]:
            return None, None, "ouvert ; sans prévisions météo, aucune fermeture nouvelle"
        return None, None, "ouvert ; la pièce peut recevoir ce soleil" if c["en_face"] else "ouvert ; pas de soleil sur la vitre"
    if not mem["notre"]:
        return None, None, "fermé par une personne ou un autre système ; il ne sera pas rouvert"
    if c["protection"] and c["demande"]:
        mem["notre"] = "soleil"
        return None, None, "fermé ; il protège la pièce du soleil"
    if not c["soleil_leve"]:
        return None, None, "fermé ; il se rouvrira le matin"
    if c["heure"] < c["ouverture"]:
        return None, None, "fermé ; il se rouvrira à l'heure d'ouverture réglée"
    if mem["notre"] == "nuit":
        return "ouvrir", "nuit", "le jour est levé"
    if not c["en_face"]:
        return "ouvrir", "soleil", "le soleil a quitté la vitre"
    if mem["sans_besoin"] is not None and c["h"] - mem["sans_besoin"] >= SANS_BESOIN_S and c["reste_h"] >= SOLEIL_RESTANT_H:
        return "ouvrir", "soleil", "la pièce peut de nouveau recevoir du soleil"
    return None, None, "fermé ; il se rouvrira quand le soleil aura quitté la vitre, ou avant si la pièce le permet"


def decider(mem, etat, c, reel):
    """Applique toutes les règles à un volet et met sa mémoire à jour. Rend {action, motif, raison, renvoi, defaut} ;
    `action` vaut « fermer », « ouvrir » ou None. En simulation, l'ordre est réputé exécuté aussitôt."""
    h = c["h"]
    if not c["protection"]:
        c = dict(c, demande=False)
    rien = {"action": None, "motif": None, "raison": "", "renvoi": False, "defaut": False}
    if mem["jour"] != c["jour"]:
        mem["jour"], mem["nb"] = c["jour"], 0
    if mem["passage"] and not c["en_face"]:
        mem["passage"] = False
    if c["demande"] or c["demande"] is None:
        mem["sans_besoin"] = None
    elif mem["sans_besoin"] is None:
        mem["sans_besoin"] = h
    mem["protegeait"] = bool(c["demande"] and etat == FERME)
    if etat not in (OUVERT, FERME):
        raison = "en mouvement" if etat in ("opening", "closing") else "indisponible ; on attend son retour"
        return dict(rien, raison=raison)
    if not reel:
        if mem["ordre"] and h - mem["ordre"]["h"] >= DELAI_ORDRE_S:
            _oublier_ordre(mem)                       # parti juste avant le retour en simulation : jamais renvoyé
        if mem["virtuel"]:
            etat = FERME
    ordre = mem["ordre"]
    if ordre and not ordre["fini"]:
        if h - ordre["h"] < DELAI_ORDRE_S:
            return dict(rien, raison="ordre envoyé, le volet bouge")
        action, motif, raison = souhait(mem, etat, c)
        if action is None or (FERME if action == "fermer" else OUVERT) != ordre["etat"]:
            _oublier_ordre(mem)                       # l'ordre n'a plus lieu d'être
        elif ordre["essai"] == 1:
            ordre["essai"], ordre["h"], ordre["motif"], mem["mouvement"] = 2, h, motif, h
            return dict(rien, action=action, motif=motif, raison=raison, renvoi=True)
        else:
            ordre["fini"], ordre["echec"] = True, True
            mem["defaut"] = {"etat": ordre["etat"], "jour": c["jour"]}
            return dict(rien, raison="n'a pas répondu après deux essais", defaut=True)
    if mem["passage"]:
        return dict(rien, raison="une personne l'a rouvert ; on le laisse jusqu'à la fin de ce passage du soleil")
    if verrouille(mem, h):
        return dict(rien, raison="une personne vient de le manœuvrer ; on n'y touche plus pendant deux heures")
    action, motif, raison = souhait(mem, etat, c)
    if action is None:
        return dict(rien, raison=raison)
    if mem["defaut"] and mem["defaut"]["jour"] == c["jour"]:
        return dict(rien, raison="n'a pas répondu après deux essais ; nouvel essai demain, ou dès qu'il bouge")
    if mem["mouvement"] is not None and h - mem["mouvement"] < ENTRE_MOUVEMENTS_S:
        return dict(rien, raison="il vient de bouger ; vingt minutes au moins entre deux mouvements")
    # Une fermeture garde toujours en réserve le mouvement qui rouvrira le volet le même jour.
    if mem["nb"] + (2 if action == "fermer" else 1) > MOUVEMENTS_JOUR:
        return dict(rien, raison="nombre de mouvements automatiques du jour atteint")
    mem["nb"] += 1
    mem["mouvement"] = h
    if action == "fermer" and motif == "nuit":
        mem["nuit"] = c["jour"]
    if reel:
        mem["ordre"] = {"etat": FERME if action == "fermer" else OUVERT, "h": h, "essai": 1, "motif": motif,
                        "fini": False, "echec": False}
    else:
        mem["notre"], mem["virtuel"] = (motif, True) if action == "fermer" else (None, False)
    return dict(rien, action=action, motif=motif, raison=raison)


# ------------------------------------------------------------------ soleil et météo du moment
def soleil_leve(moment, latitude, longitude):
    return coeur.position_soleil(moment, latitude, longitude)[0] > HAUTEUR_LEVER


def depuis_coucher(moment, latitude, longitude):
    """Heures écoulées depuis le coucher du soleil (à 5 min près), ou None s'il est levé ou couché depuis plus de 4 h."""
    if soleil_leve(moment, latitude, longitude):
        return None
    for i in range(1, 49):
        if soleil_leve(moment - timedelta(minutes=5 * i), latitude, longitude):
            return (i - 0.5) / 12.0
    return None


def points_relatifs(points, maintenant):
    """[(heures depuis maintenant, °C, nuages)] à partir de [[instant, °C, nuages]]. Le point de l'heure en cours reste."""
    return [((p[0] - maintenant) / HEURE, p[1], p[2]) for p in sorted(points, key=lambda p: p[0]) if p[0] > maintenant - HEURE]


def moyenne_24h(serie):
    pas = int(24 / coeur.PAS_H)
    return sum([m[0] for m in serie[:pas]]) / pas


# ------------------------------------------------------------------ température d'une pièce, repli compris
def mesure_valable(mesure, maintenant):
    """`mesure` : (°C, instant du dernier signe de vie du thermomètre) ou None."""
    return mesure is not None and mesure[0] is not None and maintenant - mesure[1] <= MESURE_FIGEE_S


def temperature_retenue(mesure, derniere, autres, dehors_24h, maintenant):
    """(°C ou None, source, phrase). `derniere` : [°C, instant] gardé en mémoire ; `autres` : mesures valables des autres
    pièces ; `dehors_24h` : moyenne extérieure prévue sur 24 h, ou None."""
    if mesure_valable(mesure, maintenant):
        return mesure[0], "mesure", ""
    if derniere and maintenant - derniere[1] < DERNIERE_VALEUR_S:
        return derniere[0], "derniere", "Thermomètre muet : dernière valeur connue, %s." % degres(derniere[0])
    if autres:
        t = sum(autres) / len(autres)
        return t, "autres", "Aucune mesure ici : moyenne des autres pièces, %s." % degres(t)
    if dehors_24h is not None:
        t = max(REPLI_MIN, min(REPLI_MAX, dehors_24h))
        return t, "previsions", "Aucune mesure : température estimée d'après les prévisions, %s." % degres(t)
    return None, "aucune", "Aucune mesure et aucune prévision."


# ------------------------------------------------------------------ pièces et fenêtres
def fenetres_coeur(fenetres, etats):
    """Fenêtres au format du cœur. Celles qui partagent volet, orientation, pente et obstacle ne font qu'une. Un volet est
    piloté dès qu'une de ses fenêtres le demande. `etats` : {volet: état}."""
    pilotes = set([f["volet"] for f in fenetres if f.get("volet") and f.get("piloter")])
    groupes = {}
    for f in fenetres:
        cle = (f.get("volet"), f["orientation"], f.get("inclinaison", 90), f.get("hauteur_min") or 0,
               f.get("hauteur_max") or 90, f.get("transmission", coeur.TRANSMISSION_FERME))
        if cle in groupes:
            groupes[cle]["surface"] += f["surface"]
            continue
        volet = cle[0]
        groupes[cle] = {"id": str(len(groupes)), "volet": volet, "surface": f["surface"], "orientation": cle[1],
                        "inclinaison": cle[2], "hauteur_min": cle[3], "hauteur_max": cle[4], "transmission": cle[5],
                        "pilotable": volet in pilotes, "ferme": volet is not None and etats.get(volet) == FERME}
    return list(groupes.values())


def besoin_volet(fenetres, volet, plan, soleil):
    """{demande, bientot, en_face, reste_h (soleil restant)} d'un volet : une seule décision pour toutes ses fenêtres."""
    ids = [f["id"] for f in fenetres if f["volet"] == volet]
    demande, bientot = None, False
    if plan is not None:
        demande = any([coeur.a_fermer_maintenant(plan, i)[0] for i in ids])
        bientot = any([bloc[0] <= BIENTOT_H for i in ids for bloc in plan["fermer"].get(i, [])])
    vue = {"soleil": soleil}
    en_face = any([coeur.soleil_en_face(vue, i) for i in ids])
    reste = 0.0
    for i in ids:
        for debut, fin in soleil[i]["blocs"]:
            if debut * coeur.PAS_H <= coeur.AVANCE_FERMETURE_H:
                reste = max(reste, fin * coeur.PAS_H)
    return {"demande": demande, "bientot": bientot, "en_face": en_face, "reste_h": reste}


def raison_piece(plan, reglee, moyenne, repli):
    """Phrase affichée avec le maximum prévu. `reglee` : la limite choisie (Fraîcheur vise 1 °C de moins, Lumière tolère 1 °C de plus)."""
    limite = ""
    if plan is not None:
        limite = degres(plan["limite"]) + (
            " avec la priorité Fraîcheur" if plan["limite"] < reglee else " avec la priorité Lumière" if plan["limite"] > reglee else "")
    if plan is None:
        texte = "Aucune prévision météo utilisable : aucune fermeture nouvelle."
    elif plan["raison"] == "froid":
        texte = "Temps froid (%s de moyenne prévue dehors) : le soleil réchauffe la pièce, il entre." % degres(moyenne)
    elif plan["raison"] == "sous_limite":
        texte = "La pièce atteindrait au plus %s, sous la limite de %s : le soleil entre." % (degres(plan["sans"]), limite)
    elif plan["raison"] == "protege":
        texte = "Volets ouverts, la pièce atteindrait %s (limite %s). Avec les fermetures prévues : %s." % (
            degres(plan["sans"]), limite, degres(plan["avec"]))
    else:
        texte = "La pièce atteindrait %s (limite %s), et fermer les volets n'y changerait presque rien." % (
            degres(plan["sans"]), limite)
    return (texte + " " + repli).strip()


def calculer(entrees):
    """Tout le calcul d'un passage (quelques dizaines de millisecondes : à lancer hors de la boucle de Home Assistant).

    entrees : {moment (date-heure universelle), h, latitude, longitude, points ou None, dehors, nuages, priorite,
    pieces: {clé: {fenetres, limite, modele, mesure, derniere, k_aeration, ouverte (il est conseillé d'y aérer), aeree (faux si on ne
    l'y voit jamais faire)}}, etats, virtuels (volets que la simulation tient fermés), coucher_h (heures jusqu'à 22 h, ou None),
    matin_h (jusqu'à 7 h)}.

    La prévision se fait fenêtres fermées : une aération n'est jamais supposée faite. Si elle l'a été, la mesure le montre au passage
    suivant."""
    h, moment, lat, lon = entrees["h"], entrees["moment"], entrees["latitude"], entrees["longitude"]
    serie = None
    if entrees["points"]:
        serie = coeur.serie_meteo(points_relatifs(entrees["points"], h), moment, entrees["dehors"], entrees["nuages"])
    dehors_24h = moyenne_24h(serie) if serie else None
    moyenne = sum([m[0] for m in serie]) / len(serie) if serie else None
    ciel_moyen = [(20.0, 50.0)] * coeur.ETAPES       # sans prévisions, le passage du soleil se calcule quand même
    valables = {c: p["mesure"][0] for c, p in entrees["pieces"].items() if mesure_valable(p["mesure"], h)}
    pieces, volets, a_aerer = {}, {}, {}
    for cle, p in entrees["pieces"].items():
        autres = [t for c, t in valables.items() if c != cle]
        t, source, repli = temperature_retenue(p["mesure"], p["derniere"], autres, dehors_24h, h)
        fenetres = fenetres_coeur(p["fenetres"], entrees["etats"])
        for f in fenetres:
            f["ferme"] = f["ferme"] or f["volet"] in entrees["virtuels"]
        plan = None
        if serie and t is not None:
            plan = coeur.planifier({"temperature": t, "limite": p["limite"], "modele": p["modele"]}, fenetres, moment, lat, lon,
                                   serie, entrees["priorite"])
            a_aerer[cle] = {"temperature": valables.get(cle), "serie": plan["serie"], "modele": p["modele"], "limite": p["limite"],
                            "k": p["k_aeration"], "ouverte": p["ouverte"], "froid": plan["froid"], "aeree": p.get("aeree", True)}
        soleil = plan["soleil"] if plan else coeur.blocs_de_soleil(fenetres, moment, lat, lon, ciel_moyen)
        prevus = {}
        for f in fenetres:
            if not f["pilotable"]:
                continue
            for bloc in (plan["fermer"].get(f["id"], []) if plan else []):
                prevus.setdefault(f["volet"], []).append(bloc)
            if f["volet"] not in volets:
                volets[f["volet"]] = besoin_volet(fenetres, f["volet"], plan, soleil)
        soleil_kw = None
        nuages = entrees["nuages"] if entrees["nuages"] is not None else serie[0][1] if serie else None
        if nuages is not None:
            soleil_kw = soleil_entrant(fenetres, entrees["etats"], moment, lat, lon, nuages)
        pieces[cle] = {"temperature": t, "source": source, "mesure": valables.get(cle), "soleil_kw": soleil_kw,
                       "sans": plan["sans"] if plan else None, "avec": plan["avec"] if plan else None, "prevus": prevus,
                       "code": plan["raison"] if plan else "sans_previsions",
                       "raison": raison_piece(plan, p["limite"], moyenne, repli)}
    return {"pieces": pieces, "volets": volets, "previsions": serie is not None, "dehors": serie[0][0] if serie else None,
            "aeration": aeration.calculer(a_aerer, [m[0] for m in serie], entrees["coucher_h"],
                                            entrees["matin_h"]) if a_aerer else None,
            "froid": None if moyenne is None else moyenne < coeur.DEHORS_FROID_C,
            "soleil_leve": soleil_leve(moment, lat, lon), "depuis_coucher_h": depuis_coucher(moment, lat, lon)}


# ------------------------------------------------------------------ apprentissage
FENETRE_APPRENTISSAGE_S = 3 * HEURE
TROU_ADMIS_S = 15 * MINUTE
PAS_DEHORS_S = 30 * MINUTE
APRES_CLIM_S = 3 * HEURE                 # après une climatisation, l'air se réchauffe au contact des murs : rien à apprendre


def soleil_entrant(fenetres, etats, moment, latitude, longitude, nuages):
    """kW de soleil qui entrent en ce moment, volets dans leur état réel ; None si l'état d'un volet est inconnu."""
    hauteur, azimut = coeur.position_soleil(moment, latitude, longitude)
    total = 0.0
    for f in fenetres:
        part = 1.0
        if f["volet"]:
            etat = etats.get(f["volet"])
            if etat not in (OUVERT, FERME):
                return None
            position = (etats.get("positions") or {}).get(f["volet"])
            ouverture = 0.0 if etat == FERME else 1.0 if position is None else max(0.0, min(1.0, position / 100.0))
            part = f["transmission"] + (1 - f["transmission"]) * ouverture
        total += coeur.soleil_sur_vitre(f, hauteur, azimut, nuages)[0] * f["surface"] * coeur.FACTEUR_SOLAIRE_DEFAUT * part
    return total


def noter_dehors(releves, maintenant, dehors):
    """Garde un relevé extérieur par demi-heure sur 24 h et rend leur moyenne, ou None tant que la journée est incomplète."""
    while releves and maintenant - releves[0][0] > 24 * HEURE + PAS_DEHORS_S:
        releves.pop(0)
    if dehors is not None and (not releves or maintenant - releves[-1][0] >= PAS_DEHORS_S - MINUTE):
        releves.append([maintenant, dehors])
    if len(releves) < 36 or maintenant - releves[0][0] < 22 * HEURE:
        return None
    return sum([r[1] for r in releves]) / len(releves)


def suivre_apprentissage(mem, maintenant, temperature, dehors, soleil_kw, dehors_24h, aeration_conseillee=False):
    """Cumule écart et soleil par fenêtre de trois heures, puis transmet l'observation au cœur. Une mesure absente ou un
    trou de plus d'un quart d'heure annule la fenêtre. Un conseil d'ouvrir, même bref, l'écarte de l'apprentissage. Rend
    None, ou la réponse de `coeur.apprendre`."""
    if temperature is None or dehors is None or soleil_kw is None:
        mem["fenetre"] = None
        return None
    f = mem.get("fenetre")
    if not f or not 0 <= maintenant - f["h"] <= TROU_ADMIS_S:
        mem["fenetre"] = {"debut": maintenant, "h": maintenant, "t": temperature, "ecart": 0.0, "soleil": 0.0,
                          "aeree": aeration_conseillee}
        return None
    f["aeree"] = bool(f.get("aeree") or aeration_conseillee)
    duree = (maintenant - f["h"]) / HEURE
    f["ecart"] += (dehors - temperature) * duree
    f["soleil"] += soleil_kw * duree
    f["h"] = maintenant
    if maintenant - f["debut"] < FENETRE_APPRENTISSAGE_S:
        return None
    resultat = coeur.apprendre(mem["apprentissage"], temperature - f["t"], f["ecart"], f["soleil"],
                               (maintenant - f["debut"]) / HEURE, dehors_24h, f["aeree"])
    mem["fenetre"] = {"debut": maintenant, "h": maintenant, "t": temperature, "ecart": 0.0, "soleil": 0.0,
                      "aeree": aeration_conseillee}
    return resultat


def empreinte_piece(surface, inertie, fenetres):
    """Ce qui rend l'apprentissage caduc quand cela change : surface, inertie et fenêtres, volet compris (il dit combien de
    soleil est entré). Piloter ou non ce volet n'y change rien."""
    vitres = sorted([[float(f["surface"]), float(f["orientation"]), float(f.get("inclinaison", 90)),
                      float(f.get("hauteur_min") or 0), float(f.get("hauteur_max") or 90), f.get("volet") or "",
                      float(f.get("transmission", coeur.TRANSMISSION_FERME))] for f in fenetres])
    return repr([float(surface), inertie, vitres])
