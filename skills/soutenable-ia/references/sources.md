# Sources, versions et licences

## Ce que le skill utilise

| Source | Usage | Licence | Accès |
|---|---|---|---|
| [EcoLogits](https://ecologits.ai) | Impact des appels d'API ; électricité, eau et métaux par pays | Code MPL-2.0, méthodologie CC BY-SA 4.0 | Paquet PyPI, non modifié |
| [Green Algorithms](https://www.green-algorithms.org) | Méthode de calcul des machines | Calculateur CC BY 4.0 | Formules réécrites |
| [Données Green Algorithms](https://github.com/Cambridge-Sustainable-Computing-Lab/Green-Algorithms-data) | GPU, processeurs, PUE, fabrication | Aucune licence générale publiée | Lues à l'exécution chez l'éditeur |
| [Base Carbone, ADEME](https://data.ademe.fr/datasets/base-carboner) | Électricité en France, voiture moyenne (équivalence) | Licence Ouverte 2.0 | API ouverte, ou export officiel |
| [publicodes-commun](https://github.com/incubateur-ademe/publicodes-commun), incubateur de l'ADEME | Même facteur, quand son année est plus récente que celle de l'API | MIT | Lue à l'exécution |
| [éCO2mix, RTE](https://odre.opendatasoft.com/explore/dataset/eco2mix-national-cons-def/) | Estimation de l'année pas encore publiée, hors des totaux | Licence Ouverte 2.0 | API ouverte |
| [Clausier Numérique Responsable](https://clausier.institutnr.org/), INR et FTCC | Numéros de clauses dans la note de décision | CC BY 4.0 | Cité, texte non reproduit |

## Respecter les licences

- **EcoLogits** reste une dépendance installée telle quelle et appelée dans son propre processus. Une copie modifiée de ses
  fichiers devrait rester sous MPL-2.0 et être publiée.
- **Sa méthodologie** se cite par un lien. En recopier un passage placerait le texte qui l'inclut sous CC BY-SA 4.0.
- **Green Algorithms** se crédite avec ses auteurs, le lien, la licence et la mention des modifications. Le rapport le fait :
  garder sa section « Sources et licences » dans toute version diffusée.
- **Les données Green Algorithms** ne se joignent ni à un rapport, ni à un dépôt. L'archive de `resultat.json` ne garde que les
  valeurs utilisées, pour rejouer le calcul. Deux fichiers de ce dépôt ont une licence restrictive et ne sont jamais lus : WikiChip
  (CC BY-NC-SA) et Electricity Maps (ODbL).
- **ADEME, son incubateur et RTE** : nommer la source et la date de mise à jour, ce que fait le rapport.

Textes complets et citations scientifiques : fichier `NOTICE`.

## Versions

À chaque calcul, le skill cherche la dernière version de chaque source et l'utilise. Il refait le calcul avec la dernière version
validée (`assets/references.json`) et affiche l'écart.

| Situation | Comportement | Quoi dire |
|---|---|---|
| Écart de 10 % au plus | Dernière version utilisée | La version, en bas du rapport |
| Écart de plus de 10 % | Rupture de série annoncée | Recalculer les anciens rapports avant de comparer |
| La nouvelle version casse le calcul | Retour à la version validée | Le reprendre dans le message |
| Pas de réseau | Dernier cache, daté | La date du cache |

Comparer deux années : `estimer.py scenario.json --depuis ancien-resultat.json`. Le bloc `suivi` sépare ce qui vient des sources et
ce qui vient de l'usage. `--rejouer` retrouve un ancien résultat à l'identique.

## Facteurs d'électricité

- **France** : facteur ADEME du mix moyen, à la consommation, dans les deux outils. Le skill prend l'année la plus récente entre
  l'API ouverte, qui a souvent du retard, et `publicodes-commun`, où l'incubateur de l'ADEME reprend la Base Empreinte. À année
  égale, l'API l'emporte. Au 23 décembre 2026 : 0,0461 kgCO2e/kWh pour 2025, alors que l'API s'arrête à 0,0519 pour 2024.
- **Export officiel** : il passe avant les deux autres. Pour un rapport à enjeu, créer un compte gratuit sur
  [base-empreinte.ademe.fr](https://base-empreinte.ademe.fr), télécharger l'export et le passer avec `--base-carbone`.
- **Année en cours** : l'ADEME publie le facteur d'une année au printemps suivant. À partir de juillet, le skill signale un facteur
  qui n'est pas celui de l'année précédente.
- **Estimation de l'année pas encore publiée** : depuis le facteur 2024, l'ADEME fait la moyenne de l'année et des trois précédentes. Le skill retire l'année la plus
  ancienne et ajoute les douze derniers mois consolidés de RTE : facteur + (intensité RTE des douze mois − intensité RTE de l'année
  sortante) / 4. RTE ne compte que la combustion en France ; l'amont et les importations sont supposés constants. Une
  seule vérification est possible à ce jour : pour 2025, l'estimation dépasse de 3 % le facteur publié. Jusqu'au facteur 2023, la
  moyenne portait sur les quatre années précédentes, sans l'année elle-même. Le rapport la
  donne à part. Ne jamais la mettre dans un total ni la présenter comme un facteur de l'ADEME.
- **Autres pays** : valeurs livrées avec EcoLogits (Our World in Data, d'après Ember). Dans EcoLogits 0.12.0, elles datent de 2025
  pour 90 zones, dont les États-Unis, l'Allemagne, l'Irlande et la Suède, et de 2024 pour la plupart des autres. Celles de l'ADEME pour l'étranger datent de 2017 et
  servent de point de comparaison.
- **Entre pays** : une seule source pour tous, celle d'EcoLogits.
- Ces facteurs sont des moyennes annuelles. Ils répartissent les émissions du réseau entre ses usagers ; ils ne disent pas ce que change
  un kilowattheure de plus ou de moins à un instant donné.
- Un contrat d'électricité « verte » ne change pas ces facteurs : ils décrivent le réseau où tourne la machine.

## Référentiels sans API

`assets/references.json` tient un registre daté : avis de l'ADEME sur l'IA générative, règles de catégorie de produits, AFNOR Spec
2314, RGESN. Le rapport affiche la date de la liste. Si elle a plus de six mois, vérifier sur les sites indiqués si une version
plus récente existe et le signaler.
