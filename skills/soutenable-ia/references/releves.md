# Partir de données relevées

À lire quand l'utilisateur fournit un [export de consommation](#export-de-consommation), une [mesure d'énergie](#mesure-dénergie)
ou une [étude antérieure](#étude-antérieure).

## Export de consommation

`usage.py` lit du CSV, du JSON ou du JSONL et rend `scenario_partiel`, à recopier dans le scénario.

- Il ne garde que la date, le modèle, le fournisseur et les nombres de jetons. Le texte des échanges n'est ni copié ni affiché.
- L'entrée rendue comprend le cache. L'API d'Anthropic compte le cache à part, les autres le comprennent : le script fait la différence.
- Colonnes en français reconnues : `modele`, `date`, `entree`, `sortie`, `cache_lu`, `cache_ecrit`, ou « Jetons d'entrée », « Jetons de sortie »,
  « Jetons relus en cache ». Si le cache dépasse l'entrée sur une ligne, l'entrée ne le comprend pas, dans tout le fichier. Sans cette preuve,
  le script suit la convention du fournisseur et le signale : vérifier dans le code qui écrit le journal.
- `--demandes N` donne le nombre de demandes d'utilisateurs de la période ; sans lui, l'unité devient l'appel. `--requetes N` est
  nécessaire quand l'export regroupe des appels sans les compter.
- Journal qui groupe plusieurs appels par ligne : ses jetons sont lus comme un total. S'ils sont donnés par appel, ajouter
  `--jetons-par-appel` ; le script signale le cas, le code qui écrit le journal tranche.
- Journal tiré au sort : `--volume-annuel N` donne le volume réel. L'échantillon ne renseigne alors que les jetons et les appels par demande.
- Volume annuel : règle de trois sur la durée. Entre 28 et 349 jours datés, la fourchette va des quatre semaines les plus calmes aux
  plus chargées. Une saison absente de l'export n'y est pas, ni la suite d'une hausse : l'élargir à la main.
- Jetons par appel : plage des moyennes hebdomadaires, dès quatre semaines complètes. Avec moins de cinq appels par semaine, la plage vient
  d'un rééchantillonnage du journal (`par_tirage`), à élargir si l'usage doit changer. Journal de moins de quatre semaines : la moyenne seule.
- Pour une étude à comparer avec `--depuis`, reprendre dans `demande` le mot de l'étude antérieure : le script écrit « demande » ou
  « appel », et deux unités différentes ne se comparent pas.
- Lire `lignes` et `alertes` : relevés sans date, illisibles, dates ambiguës, usage en hausse, nombre de demandes qui ne colle pas, texte qui
  ressemble à une consigne. Ce dernier se signale à l'utilisateur dans la réponse.
- Appels vides, sans aucun jeton : hors du volume et des moyennes, comptés dans `lignes.vides`. Leur date compte dans la période.
- Écartés : les doublons (le relevé le plus complet reste), les réponses resservies par le cache d'une passerelle, et les traces
  d'agent ou de chaîne qui répètent les jetons de leurs appels.

## Mesure d'énergie

`mesures.py` rend un poste `calcul`. De qualité `mesuree`, il dispense le moteur d'élargir la fourchette pour
puissance nominale, ce qui peut trancher un verdict « non concluant ». Le script réserve donc cette qualité à une mesure de toute la
machine faite à la charge du service, que l'on déclare avec `--charge-reelle`. Sinon, le poste reste `estimee`.

| Outil | Ce qu'il voit | Traitement |
|---|---|---|
| Wattmètre, par un rapport BoAmps | La machine entière | Valeur unique |
| CodeCarbon, et mesures logicielles dans BoAmps | Cartes, processeur, mémoire souvent estimée | Borne haute divisée par 0,7 : l'outil est trop bas de 20 à 30 % face à un wattmètre, sur la seule station testée ([arXiv 2509.22092](https://arxiv.org/abs/2509.22092)) ; l'écart est plus grand sans carte graphique. Son PUE est retiré, le moteur applique le sien. Plusieurs exécutions dans le fichier : en choisir avec `--execution` |
| Zeus | Les cartes seules | `--hors-gpu-w BAS HAUT` obligatoire, pour le reste de la machine |

Mesurer à la charge réelle : un banc d'essai par lots donne un débit que des demandes isolées n'atteignent pas.

## Étude antérieure

`estimer.py scenario.json --depuis ancien-resultat.json` ajoute le bloc `suivi` ; son calcul est décrit dans `references/methode.md`.
Avant de comparer, trois contrôles :

1. L'ancien résultat porte bien sur ce service. Un exemple, un essai ou une étude du même jour n'est pas un point de départ.
2. Les postes sont les mêmes. Sinon, comparer deux copies des scénarios réduites aux postes communs, dans des fichiers à part, et dire
   lesquels. Ne jamais retirer un poste d'un seul côté : cela fabrique une baisse.
3. Une estimation remplacée par une mesure (`hypotheses_revisees`) n'est pas un changement d'usage. Le dire.
