"""Colle Home Assistant : lit les états, appelle le calcul pur, envoie les ordres, garde la mémoire.

Un passage a lieu toutes les 5 minutes, à chaque changement d'un volet, à chaque réglage et au démarrage. Le changement d'un
volet est noté aussitôt (qui l'a bougé ?), le calcul suit. Rien n'est commandé tant que l'interrupteur « Pilotage réel »
est éteint : le journal dit alors « aurait fermé… »."""
import asyncio
import datetime as dt
import logging

from homeassistant.core import callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_call_later, async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import aeration, coeur, maison, meteo, pilotage
from .const import (CLE_COORDINATION, CLE_REGLAGES, DOMAIN, ENTITE_AUTRE_PILOTE, PERIODE_MIN, REGLAGES_DEFAUT, TAILLE_JOURNAL,
                    TITRE, VERSION_MEMOIRE)

_LOGGER = logging.getLogger(__name__)

RELECTURE_PREVISIONS_S = 30 * 60
NOUVEL_ESSAI_PREVISIONS_S = 4 * 60
SAUVEGARDE_ORDINAIRE_S = 15 * 60
SERVICES = {"fermer": ("close_cover", pilotage.FERME), "ouvrir": ("open_cover", pilotage.OUVERT)}
PROBLEME_METEO = "meteo_absente"
PROBLEME_AUTRE_PILOTE = "autre_pilote"
PROBLEME_VOLET = "volet_sans_reponse"


class Coordinateur:
    """Un objet par entrée : `entry.runtime_data`."""

    def __init__(self, hass, entry):
        self.hass = hass
        self.entry = entry
        self.signature = maison.signature(entry)
        self.pieces = maison.pieces_entree(entry)
        self.volets = []                  # volets pilotés
        self.tous_volets = []             # et ceux qu'on observe seulement
        for p in self.pieces.values():
            for f in p.get("fenetres") or []:
                volet = f.get("volet")
                if volet and volet not in self.tous_volets:
                    self.tous_volets.append(volet)
                if volet and f.get("piloter") and volet not in self.volets:
                    self.volets.append(volet)
        self.climatiseurs = list(entry.options.get("climatiseurs") or [])
        self.memoire = {}
        self.resultats = {}               # {pièce: résultat du dernier calcul}
        self.raisons = {}                 # {volet: phrase}
        self.sans_commande = []
        self.instant = dt_util.utcnow()   # instant du dernier calcul
        self._store = Store(hass, VERSION_MEMOIRE, DOMAIN)
        self._verrou = asyncio.Lock()
        self._abonnes = []
        self._arrets = []
        self._verification = None
        self._dernier_essai_meteo = None
        self.vue = None                   # ce que l'aération a vu au dernier passage
        self._relecture = None
        self._demande = False
        self._a_sauver = False
        self._sauve = 0.0
        self._arret = False
        self.appareil = None              # appareil « maison », auquel se rattachent ceux des pièces

    # ------------------------------------------------------------------ réglages
    def reglage(self, cle):
        return (self.entry.options.get(CLE_REGLAGES) or {}).get(cle, REGLAGES_DEFAUT[cle])

    @callback
    def regler(self, cle, valeur):
        """Écrit un réglage dans les options ; l'écouteur de l'entrée voit que rien d'autre n'a changé et ne recharge pas."""
        if cle == "pilotage_reel" and valeur and self.autre_pilote():
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="autre_pilote")
        if cle == "heure_annonce" and not "%02d:00" % aeration.ANNONCE_MIN <= valeur <= "%02d:00" % aeration.ANNONCE_MAX:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="heure_annonce")
        reglages = dict(self.entry.options.get(CLE_REGLAGES) or {})
        reglages[cle] = valeur
        self.hass.config_entries.async_update_entry(self.entry, options=dict(self.entry.options, **{CLE_REGLAGES: reglages}))

    def limite(self, piece):
        sous = self.entry.subentries.get(piece)
        return maison.limite_bornee(sous.data.get("limite") if sous else None)

    @callback
    def regler_limite(self, piece, valeur):
        sous = self.entry.subentries[piece]
        self.hass.config_entries.async_update_subentry(self.entry, sous, data=dict(sous.data, limite=float(valeur)))

    def autre_pilote(self):
        etat = self.hass.states.get(ENTITE_AUTRE_PILOTE)
        return etat is not None and etat.state.strip().lower() in ("reel", "réel")

    @property
    def reel(self):
        return bool(self.reglage("pilotage_reel")) and not self.autre_pilote()

    # ------------------------------------------------------------------ abonnés (entités)
    def abonner(self, rappel):
        self._abonnes.append(rappel)
        return lambda: self._abonnes.remove(rappel) if rappel in self._abonnes else None

    @callback
    def notifier(self):
        for rappel in list(self._abonnes):
            rappel()

    @callback
    def sur_reglage(self):
        """Un réglage a changé : les entités le montrent aussitôt, un passage suit."""
        self.notifier()
        self.demander_passage()

    # ------------------------------------------------------------------ vie de l'objet
    async def async_demarrer(self):
        contenu = await self._store.async_load()
        self._preparer_memoire(contenu if isinstance(contenu, dict) else {})
        # Avant le premier passage, l'autre intégration sait déjà quels volets le soleil tient fermés.
        self._publier_coordination([e for e, m in self.memoire["volets"].items() if m["notre"] == "soleil" and not m["virtuel"]])
        self._arrets.append(async_at_started(self.hass, self._sur_demarrage))

    def _preparer_memoire(self, m):
        maintenant = dt_util.utcnow().timestamp()
        self.memoire = m
        for cle, vide in (("journal", []), ("volets", {}), ("pieces", {}), ("dehors", [])):
            m.setdefault(cle, vide)
        m.setdefault("previsions", None)
        m.setdefault("clim", None)                   # dernier instant où un climatiseur rafraîchissait
        m["aerer"] = dict(aeration.memoire_vide(), **(m.get("aerer") or {}))
        m["debut"] = maintenant                      # délai de grâce de l'alerte météo au démarrage
        m["volets"] = {e: dict(pilotage.volet_vide(), **(m["volets"].get(e) or {})) for e in self.volets}
        pieces = {}
        for cle, p in self.pieces.items():
            empreinte = pilotage.empreinte_piece(p["surface"], p["inertie"], p.get("fenetres") or [])
            ancienne = m["pieces"].get(cle) or {}
            if ancienne.get("empreinte") != empreinte or not ancienne.get("apprentissage"):
                depart = coeur.modele_depart(p["surface"], p["inertie"])
                ancienne = {"derniere": ancienne.get("derniere"), "avis": ancienne.get("avis"),
                            "nuits_fermees": ancienne.get("nuits_fermees", 0),
                            "k_aeration": ancienne.get("k_aeration", coeur.K_AERATION_DEPART), "empreinte": empreinte,
                            "apprentissage": coeur.apprentissage_vide(depart), "fenetre": None}
            pieces[cle] = ancienne
        m["pieces"] = pieces

    @callback
    def _sur_demarrage(self, _hass):
        if self._arret:
            return
        if self.tous_volets:
            self._arrets.append(async_track_state_change_event(self.hass, self.tous_volets, self._sur_volet))
        self._arrets.append(async_track_state_change_event(self.hass, [ENTITE_AUTRE_PILOTE] + self.climatiseurs, self._sur_autre))
        self._arrets.append(async_track_time_interval(self.hass, self._sur_periode, dt.timedelta(minutes=PERIODE_MIN)))
        self.demander_passage()

    async def async_arreter(self):
        """Au déchargement. Home Assistant interrompt en même temps le passage en cours, qui rend alors le verrou."""
        self._arret = True
        for arret in self._arrets:
            arret()
        self._arrets = []
        if self._verification is not None:
            self._verification()
            self._verification = None
        commun = self.hass.data.get(CLE_COORDINATION)
        if commun and (commun.get("soleil") or {}).get("par") == DOMAIN:
            commun.pop("soleil")
        for ident in [PROBLEME_METEO, PROBLEME_AUTRE_PILOTE] + [self._probleme_volet(e) for e in self.volets]:
            ir.async_delete_issue(self.hass, DOMAIN, ident)
        async with self._verrou:
            await self._store.async_save(self.memoire)

    # ------------------------------------------------------------------ déclencheurs
    @callback
    def _sur_volet(self, evenement):
        """Un volet bouge : on note tout de suite qui l'a bougé. Le passage attend un nouvel état stable (une position qui
        défile n'en demande pas un par pour cent)."""
        ancien, nouveau = evenement.data.get("old_state"), evenement.data.get("new_state")
        geste = self._observer(evenement.data["entity_id"], dt_util.utcnow().timestamp())
        if nouveau is not None and nouveau.state in ("opening", "closing"):
            return
        if geste or ancien is None or nouveau is None or ancien.state != nouveau.state:
            self.demander_passage()

    @callback
    def _sur_autre(self, evenement):
        ancien, nouveau = evenement.data.get("old_state"), evenement.data.get("new_state")
        if ancien is None or nouveau is None or ancien.state != nouveau.state:
            self.demander_passage()

    @callback
    def _sur_periode(self, _maintenant):
        self.demander_passage()

    @callback
    def _sur_verification(self, _maintenant):
        self._verification = None
        self.demander_passage()

    @callback
    def demander_passage(self):
        """Lance un passage ; plusieurs demandes rapprochées n'en font qu'un."""
        if self._arret or self._demande or not self.hass.is_running:
            return
        self._demande = True
        self.entry.async_create_background_task(self.hass, self.async_passage(), DOMAIN + "_passage")

    # ------------------------------------------------------------------ lecture
    def _coordination(self):
        commun = self.hass.data.setdefault(CLE_COORDINATION, {})
        commun.setdefault("ordres", {})
        return commun

    def _ordre_autre(self, entite):
        """Dernier ordre donné à ce volet par une autre intégration, ou None."""
        ordre = self._coordination()["ordres"].get(entite)
        if not ordre or ordre.get("par") == DOMAIN or not isinstance(ordre.get("h"), dt.datetime):
            return None
        return {"etat": ordre.get("etat"), "h": ordre["h"].timestamp()}

    def _etat(self, entite):
        etat = self.hass.states.get(entite)
        if etat is None:
            return None, None
        position = coeur.nombre(etat.attributes.get("current_position"))
        return pilotage.etat_net(etat.state, position), position

    def nom(self, entite):
        etat = self.hass.states.get(entite)
        if etat is not None and etat.name and etat.name != entite:
            return etat.name
        for p in self.pieces.values():
            if entite in [f.get("volet") for f in p.get("fenetres") or []]:
                return "volet, " + p["nom"]
        return "volet"

    @callback
    def _observer(self, entite, maintenant):
        """Vrai si le volet vient d'être manœuvré par quelqu'un d'autre que les deux intégrations."""
        mem = self.memoire["volets"].get(entite)
        if mem is None:
            return False
        autre = self._ordre_autre(entite)
        etat, position = self._etat(entite)
        fin, passage = mem["geste"], mem["passage"]
        geste = pilotage.observer(mem, etat, position, maintenant, autre) == "geste"
        # Un volet qui annonce chaque étape de sa course ne remplit pas le journal : une ligne par manœuvre.
        if geste and (fin is None or mem["geste"] - fin > pilotage.DELAI_ORDRE_S or passage != mem["passage"]):
            suite = "jusqu'à la fin de ce passage du soleil" if mem["passage"] else "pendant deux heures"
            self._noter("« %s » manœuvré par vous ou par une automatisation : on n'y touche plus %s." % (self.nom(entite), suite))
        pilotage.refermer_par_un_autre(mem, autre)
        return geste

    def _noter(self, texte):
        self.memoire["journal"] = (["%s · %s" % (dt_util.now().strftime("%d/%m %H:%M"), texte)]
                                   + self.memoire["journal"])[:TAILLE_JOURNAL]
        self._a_sauver = True

    def _heure_annonce(self):
        t = dt_util.parse_time(str(self.reglage("heure_annonce"))) or dt.time(21, 0)
        return t.hour + t.minute / 60.0

    async def _lire_meteo(self, maintenant, relire=False):
        """Prévisions horaires, relues toutes les 30 min, et juste avant le message du soir (`relire`)."""
        gardees = self.memoire["previsions"]
        entite = self.entry.options.get("meteo")
        if gardees and gardees.get("entite") != entite:
            gardees = self.memoire["previsions"] = None
        if gardees and not relire and 0 <= maintenant - gardees["h"] < RELECTURE_PREVISIONS_S:
            return
        if not relire and self._dernier_essai_meteo and 0 <= maintenant - self._dernier_essai_meteo < NOUVEL_ESSAI_PREVISIONS_S:
            return
        self._dernier_essai_meteo = maintenant
        try:
            points = await meteo.lire_previsions(self.hass, entite)
        except Exception as erreur:  # noqa: BLE001  (météo absente, en panne ou trop lente : les anciennes prévisions servent)
            _LOGGER.debug("Prévisions horaires illisibles : %s", erreur)
            return
        if meteo.suffisantes(points, maintenant):
            fin = maintenant + (coeur.HORIZON_H + 12) * 3600     # certaines météos donnent quinze jours
            self.memoire["previsions"] = {"h": maintenant, "entite": entite, "points": [p for p in points if p[0] <= fin]}

    def _suivre_clim(self, h):
        """Note si un climatiseur rafraîchit en ce moment. Rend « en_marche », « recente » (moins de 12 h) ou None."""
        for entite in self.climatiseurs:
            etat = self.hass.states.get(entite)
            if etat is not None and maison.rafraichit(etat.state, etat.attributes):
                self.memoire["clim"] = h
        return aeration.etat_clim(self.memoire["clim"], h) if self.climatiseurs else None

    def _dehors_meteo(self, h):
        """°C dehors en ce moment selon la météo : sa valeur actuelle, sinon le point de prévision le plus proche."""
        actuelle = meteo.meteo_actuelle(self.hass, self.entry.options.get("meteo"))[0]
        if actuelle is not None or not self.memoire["previsions"]:
            return actuelle
        proche = min(self.memoire["previsions"]["points"], key=lambda p: abs(p[0] - h))
        return proche[1] if abs(proche[0] - h) <= 3600 else None

    def _entrees(self, instant):
        h = instant.timestamp()
        gardees = self.memoire["previsions"]
        latitude, longitude = self.hass.config.latitude, self.hass.config.longitude
        dehors = meteo.temperature(self.hass, self.entry.options.get("thermometre"))
        au_soleil = dehors is not None and aeration.capteur_au_soleil(
            dehors[0], self._dehors_meteo(h), pilotage.soleil_leve(instant, latitude, longitude))
        creneau = self.memoire["aerer"]["creneau"]
        ouvertes = creneau["pieces"] if self.creneau_ouvert else []
        tz = dt_util.get_default_time_zone()
        coucher = aeration.a_l_heure(h, tz, aeration.SILENCE_DEBUT) - h
        matin = aeration.a_l_heure(h, tz, aeration.SILENCE_FIN)
        matin = (matin if matin > h else aeration.a_l_heure(h, tz, aeration.SILENCE_FIN, 1)) - h
        etats, positions = {}, {}
        for e in self.tous_volets:
            etats[e], positions[e] = self._etat(e)
        etats["positions"] = positions
        pieces = {}
        for cle, p in self.pieces.items():
            mem = self.memoire["pieces"][cle]
            mesure = meteo.temperature(self.hass, p.get("thermometre"))
            if mesure:
                mem["derniere"] = list(mesure)
            pieces[cle] = {"fenetres": p.get("fenetres") or [], "limite": self.limite(cle), "mesure": mesure,
                           "derniere": mem.get("derniere"), "modele": coeur.modele_appris(mem["apprentissage"]),
                           "k_aeration": mem.get("k_aeration", coeur.K_AERATION_DEPART), "ouverte": cle in ouvertes,
                           "aeree": aeration.piece_aeree(mem)}
        return {"h": h, "moment": instant, "latitude": latitude, "longitude": longitude,
                "points": gardees["points"] if gardees and h - gardees["h"] <= pilotage.PREVISIONS_VALABLES_S else None,
                "dehors": dehors[0] if pilotage.mesure_valable(dehors, h) and not au_soleil else None,
                "au_soleil": au_soleil, "matin_h": matin / 3600,
                "coucher_h": coucher / 3600 if coucher > 0 else None,
                "virtuels": [e for e, m in self.memoire["volets"].items() if m["virtuel"] and not self.reel],
                "nuages": meteo.nebulosite(self.hass, self.entry.options.get("nuages")),
                "priorite": self.reglage("priorite"), "pieces": pieces, "etats": etats}

    # ------------------------------------------------------------------ un passage
    async def async_passage(self):
        async with self._verrou:
            self._demande = False
            if self._arret:
                return
            try:
                await self._passage()
            except Exception:
                _LOGGER.exception("Passage de %s interrompu", TITRE)
        self.notifier()

    async def _passage(self):
        instant = dt_util.utcnow()
        for e in self.volets:
            self._observer(e, instant.timestamp())
        clim = self._suivre_clim(instant.timestamp())
        relire = clim is None and aeration.relire_avant(self.memoire["aerer"], instant.timestamp(),
                                                        dt_util.get_default_time_zone(), self._heure_annonce())
        await self._lire_meteo(instant.timestamp(), relire)
        soir = self.memoire["aerer"]["soir"]
        lues = (self.memoire["previsions"] or {}).get("h") == instant.timestamp()
        if relire and not lues and soir and soir.get("relu"):
            soir["relu"] = False                     # la relecture a échoué : nouvel essai au passage suivant
        entrees = self._entrees(instant)
        calcul = await self.hass.async_add_executor_job(pilotage.calculer, entrees)
        if self._arret:
            return
        maintenant = dt_util.utcnow().timestamp()
        self.resultats, self.instant = calcul["pieces"], instant
        reel = self.reel
        if reel and not self.memoire.get("reel"):
            for mem in self.memoire["volets"].values():
                pilotage.quitter_simulation(mem)
        self.memoire["reel"] = reel
        ordres = self._decider(calcul, maintenant, reel)
        self._sans_commande(calcul)
        for e, action in ordres:
            await self._commander(e, action)
        await self._aerer(calcul, entrees, maintenant, clim)
        self._apprendre(calcul, entrees, maintenant, clim)
        self._problemes(maintenant)
        if self._a_sauver:                           # décision, geste ou apprentissage : une coupure ne doit pas l'effacer
            self._a_sauver, self._sauve = False, maintenant
            await self._store.async_save(self.memoire)
        elif maintenant - self._sauve >= SAUVEGARDE_ORDINAIRE_S:
            # Écriture datée : une sauvegarde différée, reprogrammée à chaque passage, ne partirait jamais.
            self._sauve = maintenant
            await self._store.async_save(self.memoire)

    def _decider(self, calcul, maintenant, reel):
        """Décide pour chaque volet et prévient l'autre intégration. Rend les ordres à envoyer."""
        local = dt_util.now()
        ouverture = dt_util.parse_time(str(self.reglage("ouverture"))) or dt.time(8, 0)
        commun = {"h": maintenant, "jour": local.date().isoformat(), "heure": local.hour + local.minute / 60.0,
                  "ouverture": ouverture.hour + ouverture.minute / 60.0, "froid": calcul["froid"],
                  "soleil_leve": calcul["soleil_leve"], "depuis_coucher_h": calcul["depuis_coucher_h"],
                  "protection": self.reglage("protection"), "isolation": self.reglage("isolation")}
        ordres, fermes = [], []
        for e in self.volets:
            mem = self.memoire["volets"][e]
            self._observer(e, maintenant)            # il a pu bouger pendant le calcul
            c = dict(commun, **calcul["volets"][e])
            etat = self._etat(e)[0]
            d = pilotage.decider(mem, etat, c, reel)
            if pilotage.doit_rester_ferme(mem, etat, c):
                fermes.append(e)
            nom = self.nom(e)
            self.raisons[e] = ("en simulation, " if mem["virtuel"] else "") + d["raison"]
            if d["defaut"]:
                self._noter("« %s » n'a pas répondu après deux essais." % nom)
            if d["action"] is None:
                continue
            verbe = {"fermer": "fermé", "ouvrir": "rouvert"}[d["action"]]
            if d["renvoi"]:
                self._noter("« %s » n'est pas encore %s : second et dernier essai." % (nom, verbe))
            else:
                self._noter("%s %s « %s » : %s." % ("A" if reel else "Aurait", verbe, nom, d["raison"]))
            if reel:
                ordres.append((e, d["action"]))
        self._publier_coordination(fermes)
        return ordres

    def _publier_coordination(self, fermes):
        self._coordination()["soleil"] = {"par": DOMAIN, "reel": bool(self.reel and self.reglage("protection")),
                                          "pilotes": list(self.volets), "fermes": fermes}

    async def _commander(self, entite, action):
        """Écrit l'ordre pour l'autre intégration, puis l'envoie sans attendre. Une panne n'arrête pas les autres volets."""
        service, etat = SERVICES[action]
        self._coordination()["ordres"][entite] = {"h": dt_util.utcnow(), "etat": etat, "par": DOMAIN}
        try:
            await self.hass.services.async_call("cover", service, {"entity_id": entite}, blocking=False)
        except Exception as erreur:  # noqa: BLE001
            _LOGGER.warning("Ordre non envoyé à un volet : %s", erreur)
        if self._verification is not None:
            self._verification()
            self._verification = None
        if self._arret:                              # déchargée pendant l'envoi : plus de minuterie
            return
        self._verification = async_call_later(self.hass, pilotage.DELAI_ORDRE_S + 2, self._sur_verification)

    def _sans_commande(self, calcul):
        raisons = []
        if not self.reglage("pilotage_reel"):
            raisons.append("L'interrupteur « Pilotage réel » est éteint : simulation.")
        elif self.autre_pilote():
            raisons.append("Un autre système pilote déjà les volets pour de vrai.")
        if not self.volets:
            raisons.append("Aucun volet à piloter : ajoutez une pièce et ses fenêtres.")
        if not self.reglage("protection") and not self.reglage("isolation"):
            raisons.append("La protection solaire et l'isolation de nuit sont éteintes.")
        if not calcul["previsions"]:
            raisons.append("Aucune prévision météo utilisable : aucune fermeture nouvelle.")
        self.sans_commande = raisons

    # ------------------------------------------------------------------ aération
    async def _aerer(self, calcul, entrees, maintenant, clim):
        """Avis de chaque pièce, puis créneau de la maison : annoncé d'avance, vérifié sur les mesures avant de dire d'ouvrir.
        Avec la climatisation (`clim`), ni avis ni créneau."""
        dehors = entrees["dehors"] if entrees["dehors"] is not None else calcul["dehors"]
        reel, mem = self.memoire["reel"] and self.reglage("protection"), self.memoire["aerer"]
        forte_chaleur = chaud = False
        for cle, r in calcul["pieces"].items():
            piece, limite = self.memoire["pieces"][cle], self.limite(cle)
            prevu = r["avec"] if reel else r["sans"]
            forte_chaleur = forte_chaleur or (r["sans"] is not None and max(r["sans"], r["mesure"] or 0) > limite)
            chaud = chaud or (r["mesure"] is not None and r["mesure"] > limite - coeur.MARGE_AERER_C)
            piece["avis"] = None if clim else coeur.conseil_aeration(r["mesure"], dehors, limite, prevu, piece.get("avis"),
                                                                     froid=bool(calcul["froid"]))
        entite, exterieur = self.entry.options.get("meteo"), meteo.temperature(self.hass, self.entry.options.get("thermometre"))
        await self._relire_meteo(entite, exterieur, maintenant)
        if self._arret:
            return
        actuelle, temps = meteo.meteo_actuelle(self.hass, entite)
        self.vue = {"h": maintenant, "maison": calcul["aeration"], "dehors": exterieur, "meteo": actuelle,
                    "au_soleil": entrees["au_soleil"], "temps": temps, "heure_annonce": self._heure_annonce(),
                    "chaud": chaud, "clim": clim, "prevenir_ouvrir": bool(self.entry.options.get("notification") and self.reglage("aeration")
                                                            and self.reglage("message_ouvrir")),
                    "dedans": {c: meteo.temperature(self.hass, p.get("thermometre")) for c, p in self.pieces.items()},
                    "points": (self.memoire["previsions"] or {}).get("points"), "forte_chaleur": forte_chaleur}
        avant = self.creneau_ouvert, bool(mem["creneau"])
        messages = aeration.passer(mem, self.vue, {c: p["nom"] for c, p in self.pieces.items()}, dt_util.get_default_time_zone())
        if messages or avant != (self.creneau_ouvert, bool(mem["creneau"])):
            await self._store.async_save(self.memoire)       # noté avant l'envoi : un redémarrage ne répète rien
        cible = self.entry.options.get("notification")
        if not cible or not self.reglage("aeration"):
            return
        for famille, texte in messages:
            if not self.reglage("message_" + famille):
                continue
            try:
                await self._notifier_personne(cible, texte)
            except Exception as erreur:  # noqa: BLE001
                _LOGGER.warning("Conseil d'aération non envoyé : %s", erreur)

    @property
    def creneau_ouvert(self):
        """Vrai si les mesures ont confirmé que c'est le moment d'aérer."""
        creneau = self.memoire["aerer"]["creneau"]
        return bool(creneau and creneau["ouvert"] is not None and not creneau["finie"])

    async def _relire_meteo(self, entite, exterieur, maintenant):
        """Sans thermomètre extérieur récent, la météo sert à vérifier : on la relit à l'approche du créneau."""
        creneau = self.memoire["aerer"]["creneau"]
        if exterieur is not None and maintenant - exterieur[1] < aeration.RECENT_DEHORS_S:
            return
        if not creneau or creneau["ouvert"] is not None or maintenant < creneau["debut"] - 1800:
            return
        if self._relecture and 0 <= maintenant - self._relecture < NOUVEL_ESSAI_PREVISIONS_S:
            return
        self._relecture = maintenant
        try:
            await meteo.relire_meteo(self.hass, entite)
        except Exception as erreur:  # noqa: BLE001
            _LOGGER.debug("Météo non relue : %s", erreur)

    async def _notifier_personne(self, cible, message):
        service = cible.split(".", 1)[1]
        if self.hass.services.has_service("notify", service):
            await self.hass.services.async_call("notify", service, {"title": TITRE, "message": message}, blocking=False)
        else:
            await self.hass.services.async_call("notify", "send_message", {"entity_id": cible, "title": TITRE,
                                                                           "message": message}, blocking=False)

    # ------------------------------------------------------------------ apprentissage et réparations
    def _apprendre(self, calcul, entrees, maintenant, clim):
        dehors = entrees["dehors"] if entrees["dehors"] is not None else calcul["dehors"]
        # Thermomètre au soleil : ni sa mesure ni la prévision ne valent, on n'apprend rien sur ce moment.
        if entrees["au_soleil"]:
            dehors = None
        moyenne = pilotage.noter_dehors(self.memoire["dehors"], maintenant, dehors)
        # La climatisation refroidit les pièces et leurs voisines : ces mesures ne disent rien de la maison.
        faussee = clim is not None and maintenant - self.memoire["clim"] < pilotage.APRES_CLIM_S
        for cle, r in calcul["pieces"].items():
            mem = self.memoire["pieces"][cle]
            ouverte = self.creneau_ouvert and cle in self.memoire["aerer"]["creneau"]["pieces"]
            if aeration.suivre_piece(mem, maintenant, ouverte, r["mesure"], dehors, entrees["pieces"][cle]["modele"]):
                self._a_sauver = True
            reponse = pilotage.suivre_apprentissage(mem, maintenant, None if faussee else r["mesure"], dehors, r["soleil_kw"], moyenne,
                                                    ouverte or mem.get("avis") == "ouvrir")
            if reponse is not None:
                aeration.noter_refus(mem, reponse, r["mesure"], dehors)
                mem["derniere_observation"] = reponse
                self._a_sauver = True

    def _probleme_volet(self, entite):
        return PROBLEME_VOLET + "_" + entite.split(".", 1)[1]

    def _probleme(self, ident, present, cle, **details):
        if present:
            ir.async_create_issue(self.hass, DOMAIN, ident, is_fixable=False, severity=ir.IssueSeverity.WARNING,
                                  translation_key=cle, translation_placeholders=details or None)
        else:
            ir.async_delete_issue(self.hass, DOMAIN, ident)

    def _problemes(self, maintenant):
        reference = max(self.memoire["debut"], (self.memoire["previsions"] or {}).get("h") or 0)
        self._probleme(PROBLEME_METEO, maintenant - reference >= pilotage.PREVISIONS_ALERTE_S, PROBLEME_METEO)
        self._probleme(PROBLEME_AUTRE_PILOTE, bool(self.reglage("pilotage_reel") and self.autre_pilote()), PROBLEME_AUTRE_PILOTE)
        for e in self.volets:
            self._probleme(self._probleme_volet(e), bool(self.memoire["volets"][e]["defaut"]), PROBLEME_VOLET, volet=self.nom(e))
