# Champs du scénario

À lire avant d'écrire `scenario.json`. Sommaire : [hypothèse](#écrire-une-hypothèse), [poste api](#poste-api), [poste calcul](#poste-calcul),
[leviers](#leviers), [hébergements](#hébergements).

## Écrire une hypothèse

```json
{"bas": 380, "haut": 620, "unite": "jetons/appel", "qualite": "mesuree", "source": "journal de mars", "date": "2026-03-31"}
```

- `valeur` remplace `bas` et `haut` quand le nombre est exact. Un nombre nu est accepté, mais le rapport le signale sans source.
- `qualite` : `mesuree` (journal, wattmètre, facture), `documentee` (fiche technique, article), `estimee` (jugement),
  `defaut` (valeur du skill), `cible` (objectif à atteindre).
- `lien` : même texte sur deux champs dont l'incertitude est commune. Ils bougeront ensemble.
- Bornes d'un journal : la plage de la **moyenne** par demande (moyennes par semaine, ou intervalle par rééchantillonnage
  si le journal est court). Le minimum et le maximum de
  requêtes isolées donneraient une fourchette bien trop large pour un total annuel. Pondérer les jetons par le nombre d'appels :
  une analyse en vingt appels compte vingt fois.

En tête du scénario : `langue`, `application` (`nom`, `description`), `besoin`, `unite_fonctionnelle` (`libelle`, `demande`,
`volume_annuel`), `perimetre` (`inclus`, `exclus` avec `element` et `raison`), `postes`, `leviers`, `hebergements`,
`commentaires` (`synthese`, `actions`, `reserves`, `allegation`, `decision` ; voir `references/rapport.md`), `validation` (écrit par `entrees.py --valide-par`, jamais à la main), et au besoin `volumes` (par défaut 1, 1,5 et 3 fois le volume).

Choisir comme `demande` le service rendu (un courriel traité, une analyse), jamais l'appel : un levier qui supprime des appels
doit se voir.

## Poste `api`

| Champ | Sens |
|---|---|
| `fournisseur`, `modele` | Noms d'EcoLogits (`mistralai`, `openai`, `anthropic`…), à chercher avec `{"chercher": "…"}`. Modèle ouvert absent de la liste : fournisseur `ouvert` et nom Hugging Face, avec au besoin `actifs` et `total` en milliards de paramètres (nombre ou hypothèse) |
| `appels_par_unite` | Appels par demande, 1 par défaut |
| `appels_par_an` | À la place : appels qui ne suivent pas le volume, comme un rapport hebdomadaire (52) |
| `jetons_sortie` | Par appel, raisonnement compris. Obligatoire |
| `jetons_entree` | Par appel, cache compris |
| `etapes_par_appel` | Requêtes envoyées au modèle pendant un appel, 1 par défaut. À donner quand le relevé cumule les étapes d'un agent : l'énergie de lecture dépend du contexte d'une seule requête, soit `jetons_entree` divisé par ce nombre. Sans relevé, une plage : au moins un tour par recherche ou par outil appelé, plus un pour la réponse ; au plus le plafond du code. Les bornes se lisent par paires : le moins d'étapes avec le moins de jetons lus, le plus avec le plus. Aucun levier ne vise ce champ : agir sur `jetons_entree` ou sur les appels |
| `jetons_cache` ou `part_cache` | Jetons relus en cache par appel, ou leur part entre 0 et 1 |
| `zone` | Code ISO à trois lettres (`FRA`, `USA`, `WOR`). Vide : celle qu'EcoLogits donne au fournisseur |
| `pue`, `eau_centre` | Seulement si le fournisseur publie les siens |

## Poste `calcul`

| Champ | Sens |
|---|---|
| `hote` | `cloud`, `serveur_local`, `fixe` ou `portable` |
| `gpu`, `nb_gpu`, `cpu`, `coeurs`, `memoire_go` | Noms des données Green Algorithms ; une faute de frappe fait proposer les noms proches |
| `puissance_active_w` | Machine entière, en calcul. Mesurée à la prise, elle remplace la puissance nominale |
| `usage_gpu`, `usage_cpu` | Part de la puissance nominale, si elle est connue |
| `heures_actives` | Heures de calcul par an. Avec `suit_volume: true`, elles varient avec le volume |
| `debit` | À la place des heures : `sortie_s` et `entree_s` en jetons par seconde, pour la machine entière. Un débit mesuré à huit demandes simultanées est trop optimiste si elles arrivent une à une : prendre comme borne basse ce débit divisé par huit |
| `heures_allumees` | Par unité et par an, 8 784 au plus |
| `puissance_veille_w` | Obligatoire dès que la machine reste allumée hors calcul |
| `deja_allume` | `true` si la machine tourne de toute façon pour autre chose : seule la puissance ajoutée par l'IA compte |
| `zone`, `cloud`, `pue` | `cloud` prend le PUE publié du fournisseur. Serveur local : fourchette large par défaut. Poste de travail : 1 |
| `affectation` | Fabrication : `partage` (au prorata des heures de calcul ou, si la part est plus grande, des heures réservées ; c'est le cas d'une location rendue entre deux usages), `dedie` (louée toute l'année), `achete` (achetée pour cet usage), `existant` (déjà là : de zéro au prorata) |
| `a_renouveler` | `true` si la machine déjà là arrive en fin de vie : sa fabrication compte alors dans la comparaison |
| `fabrication_kgco2e`, `fabrication_kgsbe`, `duree_vie_ans` | Quand le constructeur les publie, ou pour un matériel absent des données (H100 SXM, par exemple), avec `puissance_active_w` |

Repères de veille, à remplacer par une mesure :

- H100 : 72 à 75 W au repos, 121 à 146 W avec un contexte CUDA ouvert ([arXiv 2605.23918](https://arxiv.org/abs/2605.23918)) ;
- un H100 loué dans un serveur partagé : de la carte et de sa mémoire (72 W, plus 67 W pour 180 Go) à un huitième du serveur
  suivant, soit 139 à 232 W ;
- serveur à 8 H100 : 1,86 kW au repos, 8,48 kW au plus ([arXiv 2412.08602](https://arxiv.org/abs/2412.08602)) ;
- Mac mini M4 : 4 W au repos, 65 W au plus ([Apple](https://support.apple.com/103253)).

## Leviers

```json
{"id": "sorties-plus-courtes", "scenario": "S1", "poste": "reponse", "nature": "mesuree", "effort": "faible", "source": "…",
 "effet": {"type": "facteur", "champ": "jetons_sortie", "bas": 0.6, "haut": 0.8}}
```

| `effet.type` | Champs |
|---|---|
| `facteur` | `champ`, `bas`, `haut` : ce qu'il **reste** (0,6 à 0,8 pour un gain de 20 à 40 %) |
| `fixer` | `champ`, `valeur` : nombre ou fourchette. Exemple : `part_cache` |
| `modele` | `modele`, et `fournisseur` s'il change |
| `zone` | `zone` |
| `aiguillage` | `vers` (modèle léger), `renvoi` (part des demandes de ce poste renvoyées au grand modèle), `mode` : `cascade` ou `routeur` |
| `retirer` | Aucun : le poste disparaît |
| `hebergement` | `id` d'un hébergement décrit plus bas |

Un `id` pris dans le catalogue (`scripts/leviers.py`) apporte son titre, son risque et sa vérification dans les deux langues. Pour un levier
sur mesure, donner aussi `titre`, `risque_qualite` et `verification`. Pour réutiliser un levier du catalogue sur deux postes,
changer l'`id` et mettre l'original dans `catalogue`.

`nature` : `mesuree`, `documentee`, `modelisee` (le gain découle du calcul, comme un changement de modèle ou de zone) ou `cible`.

## Hébergements

`id` libre (C1, C2, L1, L2, H), `libelle`, `remplace` (postes visés), `faisable` et `raison`, `ecart_qualite`, `postes`. Les
nouveaux postes héritent des jetons, des appels et des leviers du premier poste de `remplace`, ou de celui que nomme `herite`.
Donner `debit` plutôt que `heures_actives` : le seuil de bascule en dépend.

- Décrire l'hébergement **avant** les leviers. Une machine éteinte la nuit par un levier de S1 se déclare allumée 8 766 heures :
  hériter du levier la ramène aux heures de service. Déclarée déjà réduite, elle le serait deux fois.
- GPU loué : `dedie` s'il est réservé à l'année, `partage` s'il est rendu quand le service s'arrête.
- API servant un modèle réentraîné : vérifier que le fournisseur le sert sur des machines partagées. S'il réserve un GPU, c'est un
  hébergement `calcul`, à décrire comme tel.

`remplace` ne cite que ce qui change. Un fine-tuning ou une indexation qui a lieu dans tous les cas n'y figure pas : le verdict
porte sur la différence, et la colonne « Application entière » du rapport donne le total, ce poste compris. Il n'entre dans
`remplace` que si l'option le supprime ou le déplace.
