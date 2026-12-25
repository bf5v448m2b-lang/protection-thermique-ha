# Comment les décisions sont prises

## Le budget de soleil

Une pièce peut recevoir une certaine quantité de soleil avant de dépasser votre limite. C'est son budget. Il est large quand il fait frais et nul pendant une canicule.

![Le budget de soleil : volets ouverts la pièce dépasse la limite, volets choisis fermés elle reste dessous](images/budget-soleil.svg)

À chaque calcul, l'intégration :

1. prévoit la température de la pièce sur 48 heures, volets ouverts ;
2. laisse entrer le soleil si la limite tient ;
3. sinon, ferme par le calcul un volet après l'autre, en commençant par celui qui évite le plus de chaleur par heure de pénombre ;
4. s'arrête dès que la limite tient, ou quand fermer davantage n'apporte presque rien.

L'horizon de deux jours compte. La chaleur stockée aujourd'hui sera encore là demain : la veille d'une canicule, l'intégration ferme plus tôt que ne le demanderait la seule journée en cours.

## Ce qui entre dans la prévision

- **Le soleil** : sa position, calculée pour votre lieu, l'orientation de la fenêtre, sa surface, son inclinaison, l'obstacle éventuel.
- **Les nuages** : le pourcentage prévu. Si votre météo ne le donne pas, il est déduit du temps annoncé.
- **La vitre** : un double vitrage courant laisse passer environ 60 % du soleil. Volet fermé, il en reste environ 10 %.
- **L'air extérieur** : les prévisions, corrigées par votre thermomètre extérieur pour les premières heures.
- **La pièce** : sa température actuelle et ce que l'intégration a appris d'elle.

### Vos fenêtres : jamais supposées ouvertes

La prévision se fait fenêtres fermées. Personne n'aère chaque nuit, toute la nuit et dans chaque pièce : la protection ne compte jamais dessus.

Si vous avez aéré, les thermomètres le montrent. Le calcul en tient compte au bout de 5 minutes, pièce par pièce, et le soleil peut entrer plus longtemps. Si la pièce se réchauffe ensuite, le volet se ferme.

## Par temps froid

Si la température extérieure prévue est inférieure à 12 °C en moyenne sur 48 heures, aucun volet ne se ferme pour le soleil. Chaque rayon réduit le chauffage.

Cette règle ne connaît pas d'exception. Une pièce très vitrée peut donc dépasser sa limite un jour froid et ensoleillé. Ouvrez une fenêtre quelques minutes ou fermez le volet vous-même : votre geste est respecté.

## Quand un volet bouge

L'intégration recalcule toutes les 5 minutes et à chaque mouvement d'un volet.

| Situation | Décision |
|---|---|
| Le plan demande la fermeture | Fermeture 30 minutes avant l'arrivée du soleil |
| Le soleil a quitté la fenêtre | Réouverture |
| La fermeture n'est plus nécessaire alors que le soleil est encore là | Réouverture après 60 minutes sans changement d'avis, s'il reste au moins 60 minutes de soleil |
| Le soleil est couché | Aucune réouverture avant le matin, à l'heure **Ouverture au plus tôt** |
| Vous touchez un volet | Il est laissé tranquille 2 heures |
| Vous rouvrez un volet qui protégeait la pièce | Il reste ouvert jusqu'à la fin de ce passage du soleil |

L'intégration ne rouvre que les volets qu'elle a fermés. Si vous ou un autre système en refermez un, il reste fermé.

Pour ménager les moteurs, un volet attend 20 minutes entre deux mouvements et bouge au plus 6 fois par jour sur ordre de l'intégration.

## Quand une information manque

| Ce qui manque | Ce que fait l'intégration |
|---|---|
| Le thermomètre d'une pièce, muet ou figé depuis 6 heures | Elle prend la dernière mesure de moins de 24 heures, sinon la moyenne des autres pièces, sinon une estimation d'après la météo. La raison affichée le dit |
| Les prévisions | Les dernières reçues servent 6 heures. Ensuite, aucune nouvelle fermeture. Une réparation apparaît après 3 heures |
| Un volet indisponible ou en mouvement | Elle attend |
| Un volet qui n'obéit pas en 3 minutes | Un seul nouvel essai, puis une réparation |

## Ce que l'intégration apprend

Au départ, elle estime chaque pièce d'après sa surface et son inertie. Ensuite, elle compare toutes les trois heures la température mesurée à sa prévision. Elle corrige trois valeurs :

- la vitesse à laquelle la pièce suit la température extérieure ;
- le réchauffement causé par le soleil qui entre ;
- la chaleur apportée par les occupants et les appareils.

Il faut quelques semaines de temps doux ou chaud. Les mesures les plus anciennes comptent de moins en moins.

Si vous changez une fenêtre, la surface de la pièce ou son inertie, l'apprentissage de cette pièce repart de zéro.

## Ce qu'elle n'apprend pas

- **Rien quand le chauffage peut fonctionner.** Si la moyenne extérieure sur 24 heures est inférieure à 14 °C, les mesures sont écartées.
- **Les fenêtres ouvertes.** Les mesures prises quand il est conseillé d'aérer sont écartées, comme toute variation trop éloignée de la prévision. Une fenêtre peu ouverte peut passer inaperçue.
- **Vos habitudes.** Elle ne devine ni vos horaires ni vos préférences. La limite et la priorité restent vos choix.
- **Vos mesures.** Une surface ou une orientation fausse n'est pas corrigée. L'heure à laquelle le soleil arrive sur la vitre permet de la vérifier.
- **La climatisation.** Indiquez vos climatiseurs dans **Configurer** : les mesures prises quand ils tournent sont écartées.

## Aérer au bon moment

Fermer les volets retient la chaleur dehors. Pour évacuer celle qui est déjà entrée, il faut ouvrir les fenêtres quand l'air extérieur est plus frais.

L'intégration conseille d'ouvrir quand deux conditions sont réunies : la pièce est chaude ou va l'être, et il fait au moins 2 °C de moins dehors. Elle conseille de refermer quand l'air extérieur devient presque aussi chaud que la pièce.

### Aérer la nuit

L'intégration calcule un créneau pour toute la maison : de l'heure où l'air extérieur rafraîchit une première pièce jusqu'à celle où il la réchaufferait.

1. **Le soir, à 21 h** (réglable, 22 h au plus tard), un message donne l'heure d'ouverture et l'heure de fermeture, même au milieu de la nuit. Il dit aussi ce que vaut une ouverture à 22 h, et ce que coûte une fermeture à 7 h. Si la nuit reste trop chaude, il conseille de garder fermé.
2. **Au moment d'ouvrir**, un message part après vérification : deux relevés espacés de 10 minutes doivent montrer au moins 2 °C de moins dehors. Sans thermomètre extérieur, la météo sert de mesure et il faut 3 °C.
3. **30 minutes avant la fin**, un message rappelle de refermer, plus tôt si l'air se réchauffe plus vite que prévu.

Aucun message entre 22 h et 7 h : la nuit, ni confirmation ni rappel. Après une heure de retard, un message dit « Pas encore ». Un créneau qui commence avant le message du soir est annoncé une heure à l'avance. Si une heure change d'au moins 30 minutes avant 22 h, vous recevez une seule correction.

Une pièce que vous n'aérez pas quatre nuits conseillées de suite ne fixe plus les heures et n'est plus citée. Elle revient dès que ses mesures montrent une aération.

**Climatisation.** Aucun conseil d'ouvrir quand elle tourne, ni pendant les 12 heures suivantes. Si vous aviez reçu des heures d'aération, un message vous dit de garder les fenêtres fermées.

La pluie, l'orage et le vent fort annoncés sont signalés. Le bruit et le risque d'intrusion restent à votre appréciation.

## L'isolation de nuit

Cette fonction est éteinte au départ. Quand la moyenne prévue est inférieure à 12 °C, elle ferme les volets 30 minutes après le coucher du soleil pour garder la chaleur. Elle les rouvre au lever, au plus tôt à l'heure que vous avez réglée. Elle ne rouvre que ce qu'elle a fermé.

## Avec Redoux

Les deux intégrations se préviennent de leurs ordres. Un mouvement commandé par l'une n'est jamais pris par l'autre pour un geste de votre part.

Quand **Pilotage réel** est allumé ici, Redoux laisse la protection solaire des volets concernés à Protection thermique. Il continue de gérer le matin, le soir et les absences.

## Ce qui est hors de son périmètre

- Les stores bannes, les brise-soleil et tout ce qui craint le vent.
- Les positions intermédiaires : un volet à moitié fermé offre une prise au vent.
- L'ouverture du matin, la fermeture du soir et les scénarios de la vie courante.
- La commande de la climatisation et des ventilateurs.
