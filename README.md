# Soutenable

**Votre projet d'IA est-il soutenable ?**

[English version](README.en.md)

Soutenable aide à répondre, puis à agir. C'est un skill (un mode d'emploi que votre assistant de code sait suivre, au format
[Agent Skills](https://agentskills.io)). Il estime l'énergie, le CO2e, l'eau et les métaux que demande votre application d'IA en
un an, vous explique d'où ils viennent, et prépare les changements qui les réduisent.

Vous ouvrez votre projet, ou vous décrivez votre application si vous n'avez pas le code. L'assistant fait l'inventaire, pose
quelques questions, vous montre toutes les données retenues, puis calcule. Vous recevez trois fichiers,
dans un dossier `empreinte` créé à la racine de votre projet, ou ailleurs si vous le demandez :

| Fichier | Pour qui | Contenu |
|---|---|---|
| `rapport.html` | Vous, votre équipe | L'essentiel en un coup d'œil, le plan d'action, et tout le calcul en annexes. La même chose existe en Markdown (`rapport.md`) |
| `actions.md` | Votre assistant de code | Une fiche par changement : fichier et ligne, quoi modifier, quoi préserver, comment vérifier |
| `resultat.json` | Vos outils, votre prochaine étude | Toutes les données et leurs sources, pour refaire le calcul ou mesurer les progrès |

Dans `rapport.html`, des graphiques montrent d'où vient l'empreinte et combien chaque scénario peut faire gagner. Selon l'étude,
d'autres comparent les pays et les hébergements. Chaque barre va de l'estimation basse à l'estimation haute, et
chaque graphique cite ses sources.

Pour passer à l'action, écrivez à votre assistant de code : « Lis empreinte/actions.md et applique l'action 1 ».

## Installation

1. Installer [uv](https://docs.astral.sh/uv/getting-started/installation/), un seul programme, qui se charge ensuite de Python et
   d'EcoLogits. Sur macOS et Linux : `curl -LsSf https://astral.sh/uv/install.sh | sh`. Sous Windows :
   `winget install --id=astral-sh.uv -e`. Rouvrir ensuite le terminal.
2. Installer le skill. Dans Claude Code, version 2.1.275 ou plus récente :

   ```
   /plugin install soutenable-ia --marketplace phoguet/soutenable-ia
   ```

   Pour un autre assistant (Codex, Cursor, Gemini CLI, Copilot…), télécharger ce dépôt (bouton « Code », puis « Download ZIP »),
   le décompresser et copier son dossier `skills/soutenable-ia` dans le dossier de skills de l'assistant : `.agents/skills`, dans
   votre dossier personnel, convient à la plupart. Pour Claude Code sans plugin, c'est `.claude/skills`.

   <details><summary>La même chose en ligne de commande</summary>

   macOS et Linux :

   ```bash
   git clone https://github.com/phoguet/soutenable-ia.git
   mkdir -p ~/.agents/skills && cp -R soutenable-ia/skills/soutenable-ia ~/.agents/skills/
   ```

   Windows (PowerShell) :

   ```powershell
   git clone https://github.com/phoguet/soutenable-ia.git
   New-Item -ItemType Directory -Force "$HOME\.agents\skills"
   Copy-Item -Recurse soutenable-ia\skills\soutenable-ia "$HOME\.agents\skills\"
   ```

   </details>

3. Rouvrir l'assistant et, dans le projet à étudier, demander : « Quelle est l'empreinte environnementale de cette application, et
   par quoi commencer pour la réduire ? »

Il faut un accès réseau au premier calcul : le skill installe alors la dernière version publiée d'EcoLogits, et la cherche de nouveau
à chaque étude. Il garde les dernières valeurs lues dans `~/.cache/soutenable-ia`, pour travailler hors ligne ; ce dossier s'efface
sans risque.

Pour voir un rapport avant d'étudier votre projet, sans assistant :

```bash
git clone https://github.com/phoguet/soutenable-ia.git
cd soutenable-ia/skills/soutenable-ia
uv run scripts/estimer.py assets/scenario-exemple.json --sortie empreinte/resultat.json
uv run scripts/rapport.py empreinte/resultat.json
```

Puis ouvrir `empreinte/rapport.html` dans un navigateur.

## D'où viennent les chiffres

- **Appels d'API** : [EcoLogits](https://ecologits.ai).
- **Machines louées, achetées ou déjà là, fine-tuning compris** : méthode de
  [Green Algorithms](https://www.green-algorithms.org).
- **Électricité en France** : facteur de l'[ADEME](https://data.ademe.fr/datasets/base-carboner) le plus récent, 2025 à ce jour,
  et une estimation à part pour 2026 d'après les mesures de [RTE](https://odre.opendatasoft.com/explore/dataset/eco2mix-national-cons-def/).

Le skill cherche la dernière version de ces sources à chaque calcul, et signale quand elle change les résultats de plus de 10 %.

## Exemple

Extrait du rapport de l'[exemple](skills/soutenable-ia/assets/scenario-exemple.json) livré avec le skill. Il vient d'une application
réelle, rendue anonyme : une assistante qui répond aux questions des agents et des élus d'une intercommunalité sur les données
publiques de leur territoire. Les jetons sont relevés dans ses journaux. L'application n'étant pas encore en service, le volume est
le plafond qu'elle autorise, 15 000 questions par an.

| Scénario | Énergie par an | CO2e d'usage par an | Gain, hors lecture |
|---|---:|---:|---:|
| Existant | 7,4 à 25 kWh | 2,9 à 9,5 kg | |
| S1 Réglages | 3,7 à 19 kWh | 1,4 à 7,5 kg | 19 à 55 % |
| S2 Sobriété | 0,98 à 12 kWh | 0,38 à 4,4 kg | 49 à 89 % |
| S3 Refonte frugale | 0,63 à 9,3 kWh | 0,24 à 3,5 kg | 59 à 93 % |

Ces chiffres sont incomplets : EcoLogits ne compte pas les jetons lus par le modèle, ici 10 à 27 fois plus nombreux que les jetons
écrits. Le rapport donne donc une seconde estimation, lecture comprise, encore exploratoire : 3 à 29 kg pour l'existant. Ils supposent
aussi une électricité américaine, pays qu'EcoLogits attribue à ce fournisseur ; avec l'électricité moyenne mondiale, ce serait 3,4 à
11 kg. Le rapport le dit dès la première page.

Première action conseillée : réutiliser les réponses déjà préparées. Réserver un GPU en France pour ce volume émettrait bien davantage,
190 à 280 kg par an avec la fabrication du matériel, parce qu'il passerait l'année à attendre. Un modèle ouvert appelé par API en
France émettrait moins que la solution actuelle, si sa qualité suffit. Pour un petit modèle sur un portable, le rapport répond « non
concluant » et donne la mesure à faire.

## Avec ou sans le code

Si le dépôt est ouvert, l'assistant lit le code et les journaux, puis pose trois questions au plus, une par une. Sans code, sept
questions au plus suffisent : utilité, volume, modèle, longueur des réponses, hébergement. Vous pouvez répondre « je ne sais pas », la
fourchette s'élargit. Il prépare aussi un message pour demander à votre prestataire les chiffres qui manquent.

Avant de calculer, il montre **toutes les données d'entrée** dans un tableau numéroté, avec leur origine, et attend votre accord. Le
rapport dit si elles ont été validées. Il vous demande aussi la permission avant de lire quoi que ce soit hors du projet.

## Comprendre ce que l'on mesure

Chaque action du rapport dit pourquoi elle réduit le calcul, et une annexe définit les mots employés. Avant toute optimisation, le
skill demande si la fonction sert et si une IA générative est nécessaire pour la rendre. Il rappelle aussi ce que les réglages ne
règlent pas : la durée de vie du matériel, et l'usage qui augmente quand un service devient plus léger.

## Avec vos données

Donnez le fichier à l'assistant, il lance la commande. Les commandes servent à ceux qui préfèrent s'en passer.

| Vous avez | Commande |
|---|---|
| Un export de consommation (OpenAI, Anthropic, LiteLLM, OpenTelemetry, ou un tableau) | `usage.py export.csv` : volumes et jetons par modèle, sans copier le texte des échanges |
| Une mesure CodeCarbon, Zeus ou BoAmps | `mesures.py emissions.csv` : un poste mesuré, qui peut trancher un « non concluant » |
| Une étude de l'an dernier | `estimer.py scenario.json --depuis ancien-resultat.json` : ce qui vient de l'usage, séparé de ce qui vient des sources |
| Des élus, une direction ou des acheteurs à informer | `rapport.py resultat.json --decision` : une note courte, avec les questions à poser au fournisseur |

## Ce que les chiffres valent

Ce skill ne décerne pas de label : aucun de ces chiffres ne permet d'écrire qu'une IA est « soutenable ».

Ce sont des ordres de grandeur pour choisir des actions d'écoconception. Ils ne remplacent ni une analyse du cycle de vie, ni un
bilan d'émissions, et ne prouvent aucune allégation : le skill refuse de déclarer une IA « neutre en carbone ».

- **Fourchettes seulement.** Le rapport ne donne pas de valeur centrale.
- **Un gain a une solidité** : robuste, probable ou incertain, selon qu'il résiste aux hypothèses défavorables.
- **Jetons d'entrée.** EcoLogits ne les compte pas. Le skill le dit et compte les jetons évités. Ses propres bornes, non validées,
  donnent une seconde estimation à côté du total et servent de garde-fou quand il compare des hébergements.
- **Entraînement.** Celui du modèle par son fournisseur n'est pas estimé. Le vôtre l'est.
- **Modèles fermés.** Leur taille est une supposition d'EcoLogits : un écart entre deux d'entre eux en dépend directement.
- **Texte seulement.** Image, son et vidéo ne sont pas chiffrés.

Méthode détaillée : [references/methode.md](skills/soutenable-ia/references/methode.md). Champs d'un scénario :
[references/scenario.md](skills/soutenable-ia/references/scenario.md).

## Licence et sources

Écrit par Pascal Hoguet, sous [licence publique de l'Union européenne (EUPL-1.2)](LICENSE).

Ce projet est indépendant d'EcoLogits, de Green Algorithms et de l'ADEME, qui ne l'ont ni relu ni approuvé. Il appelle EcoLogits
(MPL-2.0) comme une dépendance non modifiée, réécrit les formules de Green Algorithms (CC BY 4.0) et télécharge les données
chez leurs éditeurs sans les redistribuer. La note de décision cite des clauses du
[Clausier Numérique Responsable](https://clausier.institutnr.org/) de l'INR (CC BY 4.0). Attributions et citations scientifiques : [NOTICE](NOTICE).

Une erreur de méthode, un facteur périmé, un cas mal traité ? Ouvrez une issue avec votre `scenario.json`, après en avoir retiré
les informations confidentielles et le nom inscrit dans `validation`.
