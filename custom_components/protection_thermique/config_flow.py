"""Assistant : la météo, la reprise des pièces de Redoux s'il est là, puis les pièces et leurs fenêtres (sous-entrées)."""
import copy

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigSubentryFlow, OptionsFlow
from homeassistant.core import callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers import selector as sel
from homeassistant.util import dt as dt_util

from . import coeur, maison, meteo
from .const import DOMAIN, DOMAINE_REDOUX, LIMITE_MAX, LIMITE_MIN, TITRE, TYPE_PIECE

SERVICES_GENERIQUES = ("notify", "send_message", "persistent_notification")


def _facultatif(cle, valeurs):
    """Champ que l'on peut vider : la valeur actuelle est suggérée, jamais imposée."""
    return vol.Optional(cle, description={"suggested_value": (valeurs or {}).get(cle)})


def _nombre(mini, maxi, pas, unite):
    return sel.NumberSelector(sel.NumberSelectorConfig(min=mini, max=maxi, step=pas, unit_of_measurement=unite,
                                                       mode=sel.NumberSelectorMode.BOX))


def _liste(options, cle, **details):
    return sel.SelectSelector(sel.SelectSelectorConfig(options=options, translation_key=cle, mode=sel.SelectSelectorMode.DROPDOWN,
                                                       **details))


def _notifications(hass, actuelle):
    """Téléphones et autres destinataires connus de Home Assistant."""
    choix = {}
    for service in hass.services.async_services_for_domain("notify"):
        if service not in SERVICES_GENERIQUES:
            nom = service[len("mobile_app_"):] if service.startswith("mobile_app_") else service
            choix["notify." + service] = nom.replace("_", " ").capitalize()
    for etat in hass.states.async_all("notify"):
        choix.setdefault(etat.entity_id, etat.name)
    if actuelle:
        choix.setdefault(actuelle, actuelle.split(".", 1)[1].replace("_", " ").capitalize())
    return sel.SelectSelector(sel.SelectSelectorConfig(
        options=[sel.SelectOptionDict(value=v, label=n) for v, n in sorted(choix.items(), key=lambda x: x[1])],
        mode=sel.SelectSelectorMode.DROPDOWN))


def _climatiseurs(hass):
    return [e.entity_id for e in hass.states.async_all("climate") if maison.sait_refroidir(e.attributes)]


def schema_meteo(hass, valeurs):
    """Le champ des climatiseurs n'apparaît que s'il y en a, ou s'il est déjà rempli."""
    valeurs = valeurs or {}
    climatiseurs = list(dict.fromkeys(_climatiseurs(hass) + list(valeurs.get("climatiseurs") or [])))
    clim = {_facultatif("climatiseurs", valeurs): sel.EntitySelector(
        sel.EntitySelectorConfig(include_entities=climatiseurs, multiple=True))} if climatiseurs else {}
    meteos = [e.entity_id for e in hass.states.async_all("weather") if meteo.previsions_horaires_possibles(hass, e.entity_id)]
    defaut = valeurs.get("meteo") or (meteos[0] if len(meteos) == 1 else None)
    cle = vol.Required("meteo", default=defaut) if defaut else vol.Required("meteo")
    return vol.Schema({
        cle: sel.EntitySelector(sel.EntitySelectorConfig(domain="weather")),
        _facultatif("thermometre", valeurs): sel.EntitySelector(sel.EntitySelectorConfig(domain="sensor", device_class="temperature")),
        _facultatif("nuages", valeurs): sel.EntitySelector(sel.EntitySelectorConfig(domain="sensor")),
        _facultatif("notification", valeurs): _notifications(hass, valeurs.get("notification")), **clim})


async def verifier_meteo(hass, saisie):
    """{champ: code d'erreur} ; la météo est essayée pour de vrai."""
    entite = saisie["meteo"]
    if saisie.get("nuages") and meteo.nebulosite(hass, saisie["nuages"]) is None:
        return {"nuages": "nuages_illisibles"}
    if not meteo.previsions_horaires_possibles(hass, entite):
        return {"meteo": "meteo_sans_heures"}
    try:
        points = await meteo.lire_previsions(hass, entite)
    except Exception:  # noqa: BLE001  (service absent, délai dépassé, fournisseur en panne)
        return {"meteo": "meteo_muette"}
    return {} if meteo.suffisantes(points, dt_util.utcnow().timestamp()) else {"meteo": "meteo_trop_courte"}


def _champs_construction(valeurs):
    valeurs = valeurs or {}
    surface = vol.Required("surface", default=valeurs["surface"]) if valeurs.get("surface") else vol.Required("surface")
    return {
        surface: _nombre(4, 200, 0.5, "m²"),
        vol.Required("inertie", default=valeurs.get("inertie", "moyenne")): _liste(maison.INERTIES, "inertie"),
        vol.Required("limite", default=valeurs.get("limite", coeur.LIMITE_DEFAUT)): _nombre(LIMITE_MIN, LIMITE_MAX, 0.5, "°C")}


class Assistant(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self):
        self._options = {}
        self._redoux = None
        self._a_reprendre = []
        self._pieces = []

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return Options()

    @classmethod
    @callback
    def async_get_supported_subentry_types(cls, config_entry):
        return {TYPE_PIECE: FluxPiece}

    def _lire_redoux(self):
        entrees = self.hass.config_entries.async_entries(DOMAINE_REDOUX, include_ignore=False, include_disabled=False)
        return maison.lire_redoux(entrees[0].options, entrees[0].subentries.values()) if entrees else {"pieces": []}

    async def async_step_user(self, user_input=None):
        if self._redoux is None:
            self._redoux = self._lire_redoux()
        erreurs = {}
        if user_input is not None:
            erreurs = await verifier_meteo(self.hass, user_input)
            if not erreurs:
                self._options = dict(user_input)
                if self._redoux["pieces"]:
                    return await self.async_step_redoux()
                return self._creer()
        valeurs = user_input or dict({c: self._redoux.get(c) for c in ("meteo", "thermometre", "nuages", "notification")},
                                     climatiseurs=_climatiseurs(self.hass))
        return self.async_show_form(step_id="user", data_schema=schema_meteo(self.hass, valeurs), errors=erreurs)

    async def async_step_redoux(self, user_input=None):
        """Redoux connaît déjà les pièces et les fenêtres : lesquelles reprendre ?"""
        pieces = {p["cle"]: p for p in self._redoux["pieces"]}
        if user_input is not None:
            self._a_reprendre = [pieces[c] for c in pieces if c in user_input["pieces"]]
            return await self.async_step_piece_redoux() if self._a_reprendre else self._creer()
        options = [sel.SelectOptionDict(value=c, label=p["nom"]) for c, p in pieces.items()]
        return self.async_show_form(step_id="redoux", data_schema=vol.Schema({
            vol.Required("pieces", default=list(pieces)): sel.SelectSelector(sel.SelectSelectorConfig(
                options=options, multiple=True, mode=sel.SelectSelectorMode.LIST))}))

    async def async_step_piece_redoux(self, user_input=None):
        """Ce que Redoux ne sait pas, pièce par pièce : surface au sol, inertie, limite."""
        if user_input is not None:
            p = self._a_reprendre[len(self._pieces)]
            self._pieces.append(dict(user_input, nom=p["nom"], thermometre=p["thermometre"], fenetres=p["fenetres"]))
        rang = len(self._pieces)
        if rang == len(self._a_reprendre):
            return self._creer()
        # L'inertie et la limite de la pièce précédente sont proposées : elles sont souvent les mêmes dans toute la maison.
        precedente = {c: v for c, v in (self._pieces[-1] if self._pieces else {}).items() if c in ("inertie", "limite")}
        return self.async_show_form(
            step_id="piece_redoux", data_schema=vol.Schema(_champs_construction(precedente)),
            description_placeholders={"piece": self._a_reprendre[rang]["nom"], "rang": str(rang + 1),
                                      "total": str(len(self._a_reprendre)),
                                      "fenetres": str(len(self._a_reprendre[rang]["fenetres"]))},
            last_step=rang + 1 == len(self._a_reprendre))

    def _creer(self):
        return self.async_create_entry(title=TITRE, data={}, options=self._options,
                                       description="reprise" if self._pieces else None, subentries=[
            {"subentry_type": TYPE_PIECE, "title": p["nom"], "unique_id": None, "data": p} for p in self._pieces])


class Options(OptionsFlow):
    """Météo, thermomètre extérieur, nébulosité, notification et climatiseurs. Les réglages des entités sont conservés."""

    async def async_step_init(self, user_input=None):
        erreurs = {}
        if user_input is not None:
            erreurs = await verifier_meteo(self.hass, user_input)
            if not erreurs:
                gardees = {c: v for c, v in self.config_entry.options.items()
                           if c not in ("meteo", "thermometre", "nuages", "notification", "climatiseurs")}
                return self.async_create_entry(data=dict(gardees, **user_input))
        return self.async_show_form(step_id="init", errors=erreurs,
                                    data_schema=schema_meteo(self.hass, user_input or self.config_entry.options))


class FluxPiece(ConfigSubentryFlow):
    """Ajout d'une pièce avec ses fenêtres, puis modification."""

    def __init__(self):
        self._piece = None                # données en cours de saisie
        self._rang = None                 # fenêtre modifiée, ou None pour une nouvelle
        self._nouvelle = True

    # ---------------------------------------------------------------- outils
    def _autres(self):
        actuelle = None if self._nouvelle else self._get_reconfigure_subentry().subentry_id
        return [p for i, p in maison.pieces_entree(self._get_entry()).items() if i != actuelle]

    def _enregistrer(self):
        if self._nouvelle:
            return self.async_create_entry(title=self._piece["nom"], data=self._piece)
        return self.async_update_and_abort(self._get_entry(), self._get_reconfigure_subentry(), title=self._piece["nom"],
                                           data=self._piece)

    def _volets_possibles(self, actuel):
        volets = [e.entity_id for e in self.hass.states.async_all("cover") if maison.volet_acceptable(e.attributes)]
        return volets + ([actuel] if actuel and actuel not in volets else [])

    # ---------------------------------------------------------------- entrées
    async def async_step_user(self, user_input=None):
        return await self.async_step_piece(user_input)

    async def async_step_reconfigure(self, user_input=None):
        self._nouvelle = False
        self._piece = copy.deepcopy(dict(self._get_reconfigure_subentry().data))
        etapes = ["piece", "fenetre"]
        if self._piece.get("fenetres"):
            etapes.append("fenetre_choix")
        return self.async_show_menu(step_id="reconfigure", menu_options=etapes)

    # ---------------------------------------------------------------- pièce
    async def async_step_piece(self, user_input=None):
        erreurs = {}
        if user_input is not None:
            nom = user_input["nom"].strip()
            if not nom:
                erreurs["nom"] = "nom_vide"
            elif nom.lower() in [p["nom"].strip().lower() for p in self._autres()]:
                erreurs["nom"] = "nom_pris"
            else:
                fenetres = (self._piece or {}).get("fenetres") or []
                self._piece = dict(user_input, nom=nom, fenetres=fenetres)
                return await self.async_step_fenetre() if self._nouvelle else self._enregistrer()
        valeurs = user_input or self._piece or {}
        nom = vol.Required("nom", default=valeurs["nom"]) if valeurs.get("nom") else vol.Required("nom")
        champs = {nom: sel.TextSelector(),
                  _facultatif("thermometre", valeurs): sel.EntitySelector(
                      sel.EntitySelectorConfig(domain="sensor", device_class="temperature"))}
        champs.update(_champs_construction(valeurs))
        return self.async_show_form(step_id="piece", data_schema=vol.Schema(champs), errors=erreurs, last_step=not self._nouvelle)

    # ---------------------------------------------------------------- fenêtres
    async def async_step_fenetre(self, user_input=None):
        """Une fenêtre (ou plusieurs vitres du même mur, sous le même volet)."""
        fenetres = self._piece["fenetres"]
        erreurs = {}
        if user_input is not None:
            if user_input.get("supprimer"):
                fenetres.pop(self._rang)
                return self._enregistrer()
            fenetre, erreurs = maison.lire_fenetre(user_input)
            ailleurs = [f.get("volet") for p in self._autres() for f in p.get("fenetres") or []]
            if fenetre["volet"] and fenetre["volet"] in ailleurs:
                erreurs["volet"] = "volet_pris"
            if not erreurs:
                maison.accorder_volet(fenetres, fenetre)
                if self._rang is None:
                    fenetres.append(fenetre)
                else:
                    if fenetre["volet"] and fenetre["volet"] == fenetres[self._rang].get("volet") \
                            and "transmission" in fenetres[self._rang]:
                        fenetre["transmission"] = fenetres[self._rang]["transmission"]
                    fenetres[self._rang] = fenetre
                if not user_input.get("autre"):
                    return self._enregistrer()
                user_input = None
        valeurs = user_input or (maison.saisie_fenetre(fenetres[self._rang]) if self._rang is not None else {})
        return self.async_show_form(step_id="fenetre", data_schema=self._schema_fenetre(valeurs), errors=erreurs,
                                    description_placeholders={"piece": self._piece["nom"], "nombre": str(len(fenetres))})

    def _schema_fenetre(self, valeurs):
        surface = vol.Required("surface_vitree", default=valeurs["surface_vitree"]) if valeurs.get("surface_vitree") \
            else vol.Required("surface_vitree")
        orientation = vol.Required("orientation", default=valeurs["orientation"]) if valeurs.get("orientation") \
            else vol.Required("orientation")
        obstacle = valeurs.get("obstacle") or {}
        champs = {
            surface: _nombre(0.1, 40, 0.1, "m²"),
            orientation: _liste(list(maison.DIRECTIONS), "orientation", custom_value=True),
            vol.Required("emplacement", default=valeurs.get("emplacement", "facade")): _liste(list(maison.INCLINAISONS), "emplacement"),
            _facultatif("volet", valeurs): sel.EntitySelector(
                sel.EntitySelectorConfig(include_entities=self._volets_possibles(valeurs.get("volet")))),
            vol.Required("piloter", default=valeurs.get("piloter", True)): sel.BooleanSelector(),
            vol.Required("obstacle"): section(vol.Schema({
                _facultatif("hauteur_min", obstacle): _nombre(0, 80, 1, "°"),
                _facultatif("hauteur_max", obstacle): _nombre(5, 90, 1, "°")}), {"collapsed": not obstacle})}
        if self._rang is None:
            champs[vol.Required("autre", default=False)] = sel.BooleanSelector()
        else:
            champs[vol.Required("supprimer", default=False)] = sel.BooleanSelector()
        return vol.Schema(champs)

    async def async_step_fenetre_choix(self, user_input=None):
        if user_input is not None:
            self._rang = int(user_input["fenetre"])
            return await self.async_step_fenetre()
        options = []
        for i, f in enumerate(self._piece["fenetres"]):
            etat = self.hass.states.get(f["volet"]) if f.get("volet") else None
            nom = "%d. %s m², %s°" % (i + 1, ("%g" % f["surface"]).replace(".", ","), "%g" % f["orientation"])
            options.append(sel.SelectOptionDict(value=str(i), label=nom + (", " + etat.name if etat is not None else "")))
        return self.async_show_form(step_id="fenetre_choix", data_schema=vol.Schema({
            vol.Required("fenetre", default="0"): sel.SelectSelector(sel.SelectSelectorConfig(
                options=options, mode=sel.SelectSelectorMode.LIST))}))
