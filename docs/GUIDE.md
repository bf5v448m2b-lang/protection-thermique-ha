# Guide de mise en route

Comptez deux minutes par fenêtre. Préparez un mètre et la boussole de votre téléphone.

## 1. Vérifier vos volets

Dans Home Assistant, ouvrez et fermez chaque volet une fois. S'il répond et si son état change, il convient. Un volet qui n'indique pas son état ne peut pas être suivi correctement.

N'ajoutez ni store banne, ni brise-soleil, ni rien qui craigne le vent.

## 2. Choisir la météo

L'assistant demande une météo qui donne des prévisions **heure par heure**. Il la vérifie avant de continuer.

Ces éléments sont facultatifs :

- **un thermomètre extérieur**, placé à l'ombre. Au soleil, il ferait croire à une chaleur qui n'existe pas ;
- **une mesure des nuages**. Sans elle, l'intégration utilise la prévision, ou le temps annoncé (« ensoleillé », « nuageux ») quand la météo ne donne pas de pourcentage ;
- **une notification** pour recevoir les conseils d'aération ;
- **les climatiseurs**, proposés si Home Assistant en connaît. Quand l'un d'eux rafraîchit, et pendant 12 heures ensuite, aucun message ne conseille d'ouvrir.

## 3. Reprendre les pièces de Redoux

Si Redoux est installé, l'assistant propose de reprendre ses pièces, ses fenêtres, ses thermomètres et sa météo. Il demande alors, pour chaque pièce, la surface au sol, l'inertie et la température à ne pas dépasser. Vérifiez aussi les surfaces vitrées et les orientations reprises.

## 4. Ajouter une pièce

L'assistant se termine après la météo. Sur la page de l'intégration, choisissez **Ajouter une pièce**, une fois par pièce.

| Question | Quoi répondre |
|---|---|
| Nom de la pièce | Celui que vous employez : « Séjour », « Chambre » |
| Thermomètre | À l'ombre, loin d'une vitre, d'un radiateur et d'un appareil qui chauffe |
| Surface au sol | En m² |
| Inertie | Voir ci-dessous |
| Température à ne pas dépasser | 25 °C au départ. Vous pourrez la changer à tout moment avec le réglage **Limite** |

### Choisir l'inertie

L'inertie dit si la pièce garde longtemps la chaleur ou la fraîcheur. Regardez ce que touche l'air de la pièce.

| Choix | Votre pièce |
|---|---|
| Légère | Ossature bois, combles aménagés, plaques de plâtre partout, parquet sur solives |
| Moyenne | Murs isolés par l'intérieur, sol carrelé |
| Lourde | Murs en pierre, en brique ou en béton apparents à l'intérieur, dalle épaisse |

Vous hésitez ? Prenez « moyenne ». L'intégration corrige cette valeur avec ses mesures.

## 5. Décrire chaque fenêtre

![Mesurer les vitres sans le cadre, puis lire l'orientation à la boussole, face à la vitre](images/mesurer-fenetre.svg)

### Mesurer la vitre

Mesurez le verre seul, sans le cadre : largeur × hauteur, en mètres. Additionnez les vitres d'une même fenêtre. Une vitre de 50 cm sur 120 cm fait 0,5 × 1,2 = 0,6 m².

Si vous n'avez que les dimensions de la fenêtre avec son cadre, multipliez sa surface par 0,7.

### Trouver l'orientation

Dans la pièce, placez-vous face à la fenêtre et regardez dehors, droit devant. La direction que donne la boussole est l'orientation de la fenêtre. Éloignez le téléphone du métal et du volet, qui faussent la mesure.

Sans boussole, ouvrez un plan de votre rue avec le nord en haut. Une fenêtre qui donne vers le bas du plan regarde le sud.

Choisissez l'une des 8 directions, ou indiquez les degrés : nord 0, est 90, sud 180, ouest 270.

### En façade ou dans le toit

Choisissez « Dans le toit » pour une fenêtre inclinée. En été, elle reçoit bien plus de soleil qu'une fenêtre de façade.

### Obstacle (facultatif)

- **Maison ou arbres en face** : remplissez « Soleil caché en dessous de ».
- **Balcon ou avancée de toit** : remplissez « Soleil caché au-dessus de ».

L'obstacle se donne en degrés au-dessus de l'horizon. Une maison d'en face dont le toit dépasse le milieu de votre fenêtre de 4 m, à 10 m de distance, cache le soleil sous 22° environ. Laissez vide si vous n'êtes pas sûr.

### Piloter ce volet

Décochez cette case pour un volet que l'intégration ne doit jamais bouger. Elle tient quand même compte du soleil qui entre par cette fenêtre.

Un même volet peut couvrir plusieurs fenêtres d'une pièce. Déclarez-les toutes avec ce volet : il n'y aura qu'une décision.

## 6. Laisser simuler

Au départ, **Pilotage réel** est éteint. Le journal indique ce que l'intégration aurait fait. Chaque pièce affiche son maximum prévu, avec et sans protection, et la raison de la décision.

Vérifiez pendant quelques jours de soleil :

- l'heure de fermeture arrive un peu avant le soleil sur la vitre. Sinon, corrigez l'orientation ;
- le volet se rouvre quand le soleil est passé. Sinon, vérifiez l'orientation et l'obstacle ;
- le maximum prévu ressemble à ce que vous constatez volets ouverts. Au début, il peut être trop haut, surtout dans une pièce très vitrée. Il se corrige avec les mesures des jours doux et chauds.

## 7. Passer en réel

Désactivez d'abord les automatisations qui ferment ces mêmes volets à cause du soleil. Allumez ensuite **Pilotage réel**, de préférence un jour où vous êtes à la maison.

## Les réglages du quotidien

| Réglage | Effet |
|---|---|
| **Pilotage réel** | Éteint : l'intégration note ses décisions. Allumé : elle commande les volets |
| **Protection solaire** | Ferme et rouvre les volets selon le budget de soleil |
| **Priorité** | **Lumière** : ferme moins, et tolère 1 °C au-dessus de votre limite. **Équilibre** : le choix de départ. **Fraîcheur** : vise 1 °C sous votre limite |
| **Limite** (par pièce) | La température à ne pas dépasser |
| **Conseils d'aération** | Messages pour ouvrir ou refermer les fenêtres. Chacun a aussi son interrupteur |
| **Message d'aération du soir** | L'heure du message qui donne le créneau de la nuit : 21 h au départ, 22 h au plus tard |
| **Isolation de nuit** | Par temps froid, ferme le soir et rouvre le matin. Éteinte au départ |
| **Ouverture au plus tôt** | L'heure avant laquelle aucun volet n'est rouvert le matin |

### Aérer la nuit

Choisissez votre téléphone dans **Configurer**, puis laissez **Conseils d'aération** allumé. Les soirs utiles, un message vous donne les deux heures : « Cette nuit : ouvrez à 1 h 15, refermez à 8 h 30. » **Aérer à partir de** et **Aérer jusqu'à** affichent les mêmes heures. Placez le thermomètre extérieur à l'ombre : il sert à confirmer le bon moment.

Aérez quand vous le pouvez, même peu de temps ou dans une seule pièce. Les volets ne comptent jamais dessus : si vous n'ouvrez pas, la protection reste la même.

### Ajuster

Un volet se ferme trop souvent ? Montez la limite de la pièce d'un degré ou choisissez **Lumière**. La pièce reste trop chaude ? Baissez la limite ou choisissez **Fraîcheur**.

## En cas de problème

- **Un volet ne bouge pas.** Lisez la raison affichée par la pièce, puis vérifiez que **Pilotage réel** est allumé. Après un geste de votre part, le volet est laissé tranquille 2 heures ou plus.
- **Une réparation signale un volet.** Il n'a pas atteint l'état demandé après deux essais. Commandez-le depuis Home Assistant pour vérifier le moteur et la liaison.
- **Une réparation signale la météo.** Les prévisions manquent depuis 3 heures. Vérifiez le service météo. Aucun nouveau volet ne se ferme sans prévisions.
- **Rien ne se ferme alors qu'il fait bon dehors et chaud dedans.** Voir [Par temps froid](FONCTIONNEMENT.md#par-temps-froid).
