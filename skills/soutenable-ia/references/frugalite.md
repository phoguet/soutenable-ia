# Leviers, scénarios et hébergement

## Choisir les leviers

Pour chaque levier du catalogue (`scripts/leviers.py`), chercher sa `condition` dans l'inventaire. Constatée : le retenir, avec la preuve
dans `source` (ligne de code, mesure du journal). Absente : le laisser de côté. Quatre leviers bien fondés valent mieux que douze.

Ordre d'examen, du plus radical au plus technique :

1. retirer la fonction, ou la rendre sans IA générative ;
2. faire moins d'appels : traitements automatiques, variantes, boucles d'agent, réponses déjà produites ;
3. prendre un modèle plus petit, ou aiguiller ;
4. produire moins de sortie, raisonnement compris ;
5. relire moins de contexte : cache d'abord, puis réduction ;
6. éteindre les machines inoccupées, grouper les demandes ;
7. changer de zone électrique, qui ne réduit pas la consommation.

**D'où vient l'ampleur.** Du journal, quand il la contient : trois variantes pour une gardée donnent un facteur exact de 1/3 à
2/3. D'une source citée, sinon. À défaut, d'une cible fixée avec l'utilisateur, de nature `cible` ; s'il est absent, la dire « posée sans l'équipe ».
La nature suit la donnée la plus faible : trois variantes mesurées, mais une part de redemandes supposée, font une `cible`.

**S'arrêter au bon endroit.** Si un levier ne touche qu'un poste marginal, le dire et passer. Dans un assistant où le classement
pèse 1 % du total, changer son modèle ne se remarque pas.

## Répartir en scénarios

| Scénario | Contenu | Échéance |
|---|---|---|
| S1 Réglages | Paramètres et code : fonction désactivée, appels, longueur, raisonnement, cache, extinction | Tout de suite |
| S2 Sobriété | S1, plus un autre modèle, un aiguillage, des réponses réutilisées, des lots | Quelques semaines |
| S3 Refonte frugale | S2, plus des fonctions retirées ou rendues autrement, un autre hébergement, une autre zone | Refonte |

Chaque scénario garde les précédents. Viser au moins un levier par scénario quand l'inventaire en justifie un. S'il n'en
justifie aucun, le scénario reste vide et le rapport l'omet : ne pas en inventer pour remplir.

Quand l'entrée domine, comparer aussi les paramètres actifs des deux modèles (`archive.ecologits.appels` dans le résultat) : un
modèle jugé plus sobre sur sa sortie peut coûter plus cher à la lecture s'il en active davantage. Dans ce cas, ne pas le
recommander sans mesure.

Le changement de modèle passe toujours par un essai de qualité : même jeu de cas notés, seuil fixé avant l'essai. Des réponses
refaites à la main ou relancées annulent une partie du gain.

## Comparer les hébergements

À faire si la question est posée, si l'application s'héberge elle-même, ou si un modèle ouvert conviendrait. Sinon, laisser
`hebergements` vide et dire pourquoi, en une phrase, dans `commentaires.hebergement` : le rapport et la réponse la reprennent.

| Identifiant | Hébergement | Ce qui décide |
|---|---|---|
| C1 | API mutualisée | Pays, taille du modèle |
| C2 | GPU dédié dans le cloud | Heures allumées, zone |
| L1 | Serveur local | Taux d'utilisation, PUE du local |
| L2 | Poste de l'utilisateur | Mémoire, durée réelle, matériel renouvelé ou non à cause de l'IA |
| H | Hybride | Part des demandes traitées en local |

1. **Faisabilité.** Un modèle ouvert convient-il à la tâche ? Tient-il en mémoire (environ 0,6 Go par milliard de paramètres en
   4 bits, 1,1 en 8 bits, 2,2 en 16 bits, contexte en plus) ? Le débit suffit-il ? Un non donne `faisable: false` et sa raison.
2. **Même service.** Décrire l'écart de qualité attendu dans `ecart_qualite`.
3. **Existant honnête.** Un serveur allumé en permanence se compare aussi à lui-même, éteint hors des heures de service :
   le levier `veille-eteinte` suffit souvent à changer la réponse.
4. **Fine-tuning.** Il reste hors de `remplace` quand il a lieu quel que soit l'hébergement ; la colonne « Application entière »
   le compte. Quand une option le rend impossible ou inutile, le mettre dans `remplace` et le dire dans `ecart_qualite`. Vérifier
   que la région citée propose bien ce matériel : pour un fine-tuning, le pays décide des émissions.
5. **Verdict.** Reprendre celui du moteur. « Non concluant » s'accompagne de la mesure qui trancherait, en général la puissance à la
   prise et le débit.

Confidentialité, souveraineté, disponibilité et coût entrent dans la décision. Les citer si l'utilisateur en parle, sans les noter.

## Effet rebond

Le rapport rejoue chaque scénario à 1,5 et 3 fois le volume, et donne le seuil d'annulation : 30 % gagnés par demande disparaissent
si le volume croît de 43 %. Proposer un suivi annuel du total, avec le gain par demande à côté.

## Référentiels

Le champ `reference` du catalogue renvoie aux critères du RGESN (Arcep, Arcom, ADEME). L'AFNOR Spec 2314 décrit d'autres bonnes
pratiques d'IA frugale. Suivre une partie de ces pratiques n'autorise pas à qualifier une application de « frugale ».
