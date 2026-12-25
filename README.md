# Protection thermique pour Home Assistant

<img src="custom_components/protection_thermique/brand/icon.png" width="128" alt="Une maison au soleil dont le volet se ferme">

**Vos volets laissent entrer le soleil quand il est utile et le retiennent quand la pièce va avoir trop chaud.**

L'intégration prévoit la température de chaque pièce sur 48 heures : météo, soleil sur chaque fenêtre, chaleur déjà stockée. Sous votre limite, les volets restent ouverts. Si la limite va être dépassée, elle ferme les volets nécessaires, avant l'arrivée du soleil. Elle les rouvre quand il est passé.

![Le budget de soleil : volets ouverts la pièce dépasse la limite, volets choisis fermés elle reste dessous](docs/images/budget-soleil.svg)

- **Aucune saison à régler.** La météo et la pièce décident. Par temps froid, le soleil entre toujours.
- **Vos gestes passent d'abord.** Un volet que vous touchez est laissé tranquille pendant 2 heures au moins.
- **Chaque décision est expliquée** en français, avec la température prévue.
- **Aérer de quand à quand.** Les soirs utiles, avant 22 h, un message donne l'heure d'ouvrir et de refermer les fenêtres, même en pleine nuit. Un second confirme le moment, mesures à l'appui. La protection n'y compte jamais.

## Ce qu'il vous faut

- Home Assistant 2026.12 ou plus récent.
- Des volets roulants ou battants motorisés, visibles dans Home Assistant.
- Une météo qui donne des prévisions heure par heure.
- Un thermomètre par pièce, de préférence.
- La surface des vitres et leur orientation : [le guide](docs/GUIDE.md) montre comment les trouver.

## Installer

1. Dans **Paramètres, Marketplace**, ajoutez le dépôt depuis un lien : `https://github.com/bf5v448m2b-lang/protection-thermique-ha`.
2. Installez « Protection thermique », puis redémarrez Home Assistant s'il le demande.
3. Ouvrez **Paramètres, Appareils et services, Ajouter une intégration**, puis choisissez « Protection thermique ».

Vous utilisez déjà [Redoux](https://github.com/bf5v448m2b-lang/redoux-ha) ? L'assistant propose de reprendre ses pièces et ses fenêtres.

## Les premiers jours : simulation

Au départ, aucun volet ne bouge. Le journal note ce que l'intégration aurait fait : « Aurait fermé… ». Lisez-le quelques jours. Quand les décisions vous paraissent justes, allumez **Pilotage réel**.

## Limites

- **Volets ouverts ou fermés seulement.** Aucune position intermédiaire, à cause du vent.
- **Stores bannes, brise-soleil et tout ce qui craint le vent sont exclus.** L'intégration ne surveille pas le vent.
- Elle ne gère ni l'ouverture du matin ni la fermeture du soir. Redoux, vos automatisations ou vous-même vous en chargez.
- Elle réduit la chaleur qui entre. Pendant une longue canicule, la limite peut être dépassée malgré les volets fermés.
- Version bêta : elle n'a pas encore passé un été complet en pilotage réel.

## Documentation

- [Le guide](docs/GUIDE.md) : l'assistant pas à pas, mesurer une vitre, trouver une orientation, choisir l'inertie.
- [Le fonctionnement](docs/FONCTIONNEMENT.md) : comment les décisions sont prises.
- [Le journal des versions](CHANGELOG.md).

## Licence

[MIT](LICENSE) : libre de l'utiliser, de la modifier et de la partager. Elle est fournie sans garantie.
