"""Constantes de l'intégration (module pur : aucune importation de Home Assistant)."""

DOMAIN = "protection_thermique"
TITRE = "Protection thermique"           # nom affiché : le seul endroit du code où il est écrit

PLATEFORMES = ["sensor", "binary_sensor", "switch", "select", "number", "time"]
TYPE_PIECE = "piece"

# Redoux (chauffage prédictif) : ses pièces et ses fenêtres peuvent être reprises.
DOMAINE_REDOUX = "chauffage_predictif"
CLE_COORDINATION = "volets_coordination"
# Autre moteur qui commande les volets lui-même quand son état vaut « reel ».
ENTITE_AUTRE_PILOTE = "pyscript.chauffage_volets"

CLE_REGLAGES = "reglages"                # options["reglages"] : réglages changés par les entités, sans rechargement
REGLAGES_DEFAUT = {"pilotage_reel": False, "protection": True, "isolation": False, "aeration": True,
                   "message_creneau": True, "message_ouvrir": True, "message_fermer": True,
                   "priorite": "equilibre", "ouverture": "08:00", "heure_annonce": "21:00"}

VERSION_MEMOIRE = 1
TAILLE_JOURNAL = 40
PERIODE_MIN = 5

LIMITE_MIN, LIMITE_MAX = 20.0, 32.0
