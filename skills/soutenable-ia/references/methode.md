# Ce que le moteur calcule, et ses limites

À lire pour expliquer ou défendre un chiffre, un verdict ou un mot du rapport. Les champs du scénario sont dans
`references/scenario.md`. Sommaire : [calcul](#calcul), [limites](#limites-connues), [repères](#les-repères-du-rapport).

## Calcul

**API.** EcoLogits, énergie = appels × (part fixe × étapes + jetons de sortie × pente), avec sa fourchette de tailles de modèle.

**Machines.** Énergie = PUE × (puissance active × heures actives + puissance de veille × heures d'attente) ; fabrication selon
Green Algorithms, répartie d'après `affectation`. La veille et l'eau sont des ajouts du skill.

**Fourchettes.** Le total prend toutes les hypothèses basses, puis toutes les hautes. C'est une enveloppe, sans probabilité. Un
gain se calcule à hypothèses communes : l'incertitude partagée par l'avant et l'après ne le brouille pas.

**Solidité d'un gain.**

| Statut | Condition |
|---|---|
| Robuste | Au moins 10 % dans le cas le plus défavorable, y compris dans la seconde estimation quand elle existe, avec une ampleur mesurée, documentée ou modélisée, et sans passer par un modèle de taille supposée |
| Probable | Positif partout, ou bornes toutes deux en baisse, mais fondé sur une cible ou inférieur à 10 % |
| Incertain | Le signe dépend des hypothèses, ou le nouveau modèle pourrait coûter plus cher à la lecture |

Un levier qui baisse un indicateur et en alourdit un autre est signalé comme transfert d'impact, et ne peut pas être robuste.

**Sommes.** L'énergie et le CO2e d'usage s'additionnent entre outils. La fabrication, l'eau et les métaux restent en
sous-totaux par outil : pour un même H100, EcoLogits compte 273 kgCO2e et Green Algorithms environ 137.

**API contre API.** EcoLogits ignore l'entrée des deux côtés. Le moteur compare une première fois sans elle, puis une seconde avec
elle, au même taux exploratoire pour les deux modèles : le verdict doit tenir dans les deux cas. Au-delà de 100 000 jetons par
requête, ou si `jetons_entree` manque, il répond « non concluant », sauf pour un même modèle déplacé dans un autre pays.

**API contre machine.** Les deux méthodes diffèrent. La puissance nominale donne jusqu'à 2,5 fois l'énergie d'EcoLogits à
matériel identique, et l'API ne compte pas l'entrée. Le moteur élargit donc les bornes avant de conclure : une option ne
l'emporte que si toute sa fourchette est sous l'autre.

Ce facteur de 2,5 vient d'un H100 SXM, serveur compris. Pour une carte PCIe, l'écart est plus faible : la fourchette est alors
prudente. Décrire un GPU loué avec son serveur (`cpu`, `coeurs`, `memoire_go`), sinon l'énergie est sous-estimée ; le rapport le
signale.

**Matériel déjà là.** Sa fabrication est émise quel que soit le choix : la comparaison l'écarte et le rapport la donne à part.
`existant` vaut des deux côtés, `achete` seulement dans la solution actuelle ; dans une alternative, `achete` est un achat à faire.

**Suivi, `--depuis`.** Trois totaux : l'étude antérieure telle qu'elle a été rendue, la même avec les sources du jour, la nouvelle.
Du premier au deuxième, l'effet des sources ; du deuxième au troisième, celui de l'usage et des hypothèses révisées, partagé entre
volume et empreinte par demande. Une hypothèse aux bornes inchangées est commune aux deux études ; une hypothèse révisée varie de
son côté. Le sens est « incertain » quand le signe dépend des hypothèses, ou ne tient plus avec les jetons lus. Si les postes non
estimés diffèrent, l'effet de l'usage n'est pas donné.

Les contrôles à faire avant de comparer : `references/releves.md`.

**Seuil de bascule.** Volume annuel à partir duquel la part fixe d'une machine est rentabilisée : part fixe ÷ (coût actuel par
demande − coût marginal). Le rapport dit aussi quand ce seuil n'existe pas.

**Jetons d'entrée, lecture exploratoire.** 0,7 à 8 millijoules par jeton et par milliard de paramètres actifs jusqu'à 10 000
jetons par requête, 0,7 à 15 jusqu'à 100 000, rien au-delà. Quand le relevé cumule les étapes d'un agent, `etapes_par_appel` ramène
le cumul à une requête moyenne ; les dernières étapes, plus longues que la moyenne, sont alors un peu sous-estimées. Entre deux
plages, les bornes basses vont ensemble et les hautes aussi : un appel qui lit plus fait aussi plus d'étapes. La plus longue des deux
requêtes obtenues fixe le coefficient.

- Borne basse, calculée : lire un jeton demande au moins deux opérations par paramètre. Un H100, la carte que suppose EcoLogits, en
  fait 1 979 000 milliards par seconde en FP8, à 700 W : 0,7 mJ, à pleine puissance et sans compter l'attention.
- Borne haute, mesurée puis doublée, donc très prudente : un moteur non optimisé demande 3 à 4 mJ jusqu'à 10 000 jetons, 8,5 vers 112 000
  ([arXiv 2610.19819](https://arxiv.org/abs/2610.19819)). Le relevé ne porte que sur la carte ; le double tient compte du reste du
  serveur et d'une charge partielle.
- La courbe optimisée du même article descend à 1,1 mJ vers 112 000 jetons. Elle dépasse ce que la carte testée peut calculer ;
  un cache de texte répété l'expliquerait. Le skill ne s'en sert pas.
- Un jeton relu en cache compte pour 0 à 25 % d'un jeton neuf. Le plafond suit les tarifs des fournisseurs, de 10 à 25 % : un repère,
  pas une mesure.

Cette dérivation est propre au skill et n'est pas validée. Elle n'entre dans aucun total : elle donne une seconde estimation, à côté, et sert de garde-fou aux verdicts d'hébergement et aux seuils de
bascule. Le nombre de jetons évités, lui, est un compte exact.

**Seconde estimation, `avec_lecture`.** Pour S0 à S3, total des postes plus lecture de tous les appels d'API, au même coefficient
partout et avec la taille de modèle qui sert à la sortie. Le coût du cache est une hypothèse à part, commune elle aussi. Un gain
se calcule à coefficient commun ; tous les leviers y comptent, contexte et cache inclus. Elle met de côté, et nomme, les postes
dont `jetons_entree` manque ou dépasse 100 000 jetons par requête ; elle n'est pas calculée quand ils font plus de la moitié de
l'énergie d'écriture. Le gain d'un levier qui les touche n'est alors pas donné. Elle ne change pas les gains annoncés ; elle
départage deux leviers de même solidité et de même effort (le meilleur est celui dont le cas défavorable reste le plus haut, avec
et sans lecture), et un gain qui passe sous 10 % une fois les jetons lus comptés n'est plus dit « robuste ».

Elle vaut pour des serveurs de centre de données. Sur un portable, compter 17 à 22 millijoules : c'est ce que donne notre mesure
d'un modèle de 8 milliards de paramètres (Ministral 3 8B, MacBook Air M4, 7 482 jetons lus par requête, décembre 2026). Pour un
poste, décrire plutôt `debit` et la puissance relevée.

## Limites connues

- Texte seulement. Image, son et vidéo : poste `non_estime`. EcoLogits sait estimer la vidéo, mais le skill ne l'appelle pas encore. Une
  fonction vidéo peut dépasser tout le reste : le dire en premier.
- Le chiffre d'une API est incomplet, sans être un minimum. EcoLogits suppose un matériel, des lots et des réglages fixes ; il donnait
  1,83 à 6,95 Wh pour une courte demande là où Google mesure 0,24 Wh pour sa requête médiane
  ([arXiv 2508.15734](https://arxiv.org/abs/2508.15734)), avec des périmètres différents. Quand la taille du modèle est publiée,
  EcoLogits rend une valeur unique : la fourchette ne reflète alors que les données saisies, pas l'erreur du calcul.
- L'entraînement du modèle par son fournisseur n'est pas estimé, alors que l'ADEME demande de l'examiner. Le dire. Le fine-tuning
  de l'application est un poste `calcul`.
- EcoLogits suppose la taille des modèles non publiés et des lots de 64 demandes. Un écart entre deux modèles fermés dépend
  d'abord de cette supposition.
- Recouper l'ordre de grandeur avec un chiffre publié par un fournisseur aide à repérer une erreur, mais les périmètres
  diffèrent : pour la même requête médiane, Google passe de 0,10 à 0,24 Wh selon ce qu'il compte
  ([arXiv 2508.15734](https://arxiv.org/abs/2508.15734)). Citer un tel repère à part, jamais dans un total.

## Les repères du rapport

- **Kilomètres en voiture** : CO2e d'usage divisé par le facteur de la voiture moyenne en France, lu dans la Base Carbone au moment du
  calcul. La fabrication de la voiture en est retirée, puisque le total du rapport ne compte lui aussi que l'usage. Sans cette
  donnée, le repère disparaît et le reste du rapport ne change pas.
- **Même énergie, autre pays** : l'énergie de l'existant multipliée par le facteur EcoLogits de huit zones. Le PUE et le modèle
  restent les mêmes. C'est un repère, pas un levier : `zone-peu-carbonee` suppose que la région se choisit.
