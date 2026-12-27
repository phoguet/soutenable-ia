# Soutenable

**Is your AI project sustainable?** In French, *soutenable* means both "sustainable" and "defensible".

[Version française](README.md)

Soutenable helps you answer, then act. It is a skill (instructions your coding assistant knows how to follow, in the
[Agent Skills](https://agentskills.io) format). It estimates the energy, CO2e, water and metals your AI application needs over a
year, explains where they come from, and prepares the changes that reduce them.

Open your project, or describe your application if you do not have the code. The assistant takes the inventory, asks a few
questions, shows you all the data it will use, then calculates. You get three files, in an `empreinte`
("footprint") folder created at the root of your project, or elsewhere if you ask:

| File | For whom | Contents |
|---|---|---|
| `rapport.html` | You, your team | The essentials at a glance, the action plan, and the whole calculation in appendices. Also available in Markdown (`rapport.md`) |
| `actions.md` | Your coding assistant | One sheet per change: file and line, what to modify, what to preserve, how to check |
| `resultat.json` | Your tools, your next study | All the data and its sources, to redo the calculation or measure progress |

In `rapport.html`, charts show where the footprint comes from and how much each scenario could save. Depending on the study, others
compare countries and hosting options. Each bar runs from the low estimate to the high one, and every chart
cites its sources.

To act on it, tell your coding assistant: "Read empreinte/actions.md and apply action 1".

Reports come in English or French. The skill's own instructions and its file names are in French; your assistant answers in your language.

## Installation

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/), a single program that then takes care of Python and
   EcoLogits. On macOS and Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`. On Windows:
   `winget install --id=astral-sh.uv -e`. Then reopen the terminal.
2. Install the skill. In Claude Code 2.1.275 or later:

   ```
   /plugin install soutenable-ia --marketplace phoguet/soutenable-ia
   ```

   For another assistant (Codex, Cursor, Gemini CLI, Copilot…), download this repository ("Code" button, then "Download ZIP"),
   unzip it and copy its `skills/soutenable-ia` folder into the assistant's skills folder: `.agents/skills`, in your home folder,
   suits most of them. For Claude Code without the plugin, it is `.claude/skills`.

   <details><summary>The same from the command line</summary>

   macOS and Linux:

   ```bash
   git clone https://github.com/phoguet/soutenable-ia.git
   mkdir -p ~/.agents/skills && cp -R soutenable-ia/skills/soutenable-ia ~/.agents/skills/
   ```

   Windows (PowerShell):

   ```powershell
   git clone https://github.com/phoguet/soutenable-ia.git
   New-Item -ItemType Directory -Force "$HOME\.agents\skills"
   Copy-Item -Recurse soutenable-ia\skills\soutenable-ia "$HOME\.agents\skills\"
   ```

   </details>

3. Reopen the assistant and, in the project you want to study, ask: "What is the environmental footprint of this application, and
   where should we start to reduce it?"

The first run needs network access: the skill then installs the latest published version of EcoLogits, and looks for it again on
every study. It keeps the last values it read in `~/.cache/soutenable-ia`, to work offline; that folder can be deleted safely.

To see a report before studying your own project, without an assistant:

```bash
git clone https://github.com/phoguet/soutenable-ia.git
cd soutenable-ia/skills/soutenable-ia
uv run scripts/estimer.py assets/scenario-example.en.json --sortie empreinte/resultat.json
uv run scripts/rapport.py empreinte/resultat.json
```

Then open `empreinte/rapport.html` in a browser.

## Where the figures come from

- **API calls**: [EcoLogits](https://ecologits.ai).
- **Rented, purchased or existing machines, fine-tuning included**: the [Green Algorithms](https://www.green-algorithms.org)
  method.
- **Electricity in France**: the most recent factor from [ADEME](https://data.ademe.fr/datasets/base-carboner), the French
  agency for ecological transition, currently 2025, plus a separate estimate for 2026 based on
  [RTE](https://odre.opendatasoft.com/explore/dataset/eco2mix-national-cons-def/) measurements. Other countries use the factors
  shipped with EcoLogits.

The skill looks up the latest version of these sources on every run and tells you when an update shifts results by more than 10%.

## Example

From the report on the bundled [example](skills/soutenable-ia/assets/scenario-example.en.json). It comes from a real application, made
anonymous: an assistant that answers questions from the staff and elected officials of a French group of municipalities about their
area's public data. Token counts come from its logs. As the application is not in service yet, the volume is the cap it allows,
15,000 questions per year.

| Scenario | Energy per year | Use-phase CO2e per year | Gain, reading excluded |
|---|---:|---:|---:|
| Current | 7.4 to 25 kWh | 2.9 to 9.5 kg | |
| S1 Settings | 3.7 to 19 kWh | 1.4 to 7.5 kg | 19 to 55% |
| S2 Sufficiency | 0.98 to 12 kWh | 0.38 to 4.4 kg | 49 to 89% |
| S3 Frugal redesign | 0.63 to 9.3 kWh | 0.24 to 3.5 kg | 59 to 93% |

These figures are incomplete: EcoLogits does not count the tokens the model reads, here 10 to 27 times more numerous than the tokens it
writes. The report therefore gives a second estimate, reading included and still exploratory: 3 to 29 kg for the current situation. They
also assume US electricity, the country EcoLogits assigns to this provider; with world-average electricity, it would be 3.4 to 11 kg.
The report says so on its first page.

First recommended action: reuse the answers already prepared. Reserving a GPU in France for this volume would emit far more, 190 to
280 kg per year with hardware manufacturing, because it would spend the year waiting. An open model called through an API in France would
emit less than the current solution, if its quality is good enough. For a small model on a laptop, the report answers "inconclusive" and
names the measurement that would settle it.

## With or without the code

With the repository open, the assistant reads the code and logs, then asks at most three questions, one at a time. Without code, up to
seven questions do the job: purpose, volume, model, length of answers, hosting. "I don't know" is a valid answer: the range widens. It
also drafts a message asking your provider for the missing figures.

Before calculating, it shows **every input** in a numbered table with its origin, and waits for your approval. The report says whether
the data was validated. The assistant asks before reading anything outside the project.

## Understanding what you measure

Every action in the report says why it reduces computation, and an appendix defines the terms used. Before any optimisation, the
skill asks whether the feature is useful and whether it needs generative AI at all. It also recalls what settings cannot fix: how
long hardware lasts, and usage that grows when a service gets lighter.

## With your own data

Give the file to the assistant and it runs the command. The commands below are for those who prefer to do without it.

| You have | Command |
|---|---|
| A usage export (OpenAI, Anthropic, LiteLLM, OpenTelemetry, or a table) | `usage.py export.csv`: volumes and tokens per model, without copying the text of exchanges |
| A CodeCarbon, Zeus or BoAmps measurement | `mesures.py emissions.csv`: a measured item, which can settle an "inconclusive" |
| Last year's study | `estimer.py scenario.json --depuis old-result.json`: the effect of usage, separate from the effect of updated sources |
| Elected officials, managers or buyers to brief | `rapport.py resultat.json --decision`: a short note, with questions for the provider |

## What the figures are worth

This skill awards no label: none of these figures entitles anyone to call an AI "sustainable".

They are orders of magnitude for choosing ecodesign actions. They replace neither a life cycle assessment nor an emissions
inventory, and they prove no claim: the skill refuses to declare an AI "carbon neutral".

- **Ranges only.** The report gives no central value.
- **Every gain has a rating**: robust, likely or uncertain, depending on whether it survives unfavourable assumptions.
- **Input tokens.** EcoLogits does not count them. The skill says so and counts the tokens avoided. Its own bounds, not validated,
  give a second estimate next to the total and act as a safeguard when it compares hosting options.
- **Training.** The provider's training of the model is not estimated. Yours is.
- **Closed models.** Their size is an EcoLogits assumption, and any gap between two of them depends directly on it.
- **Text only.** Images, audio and video are not quantified.

Detailed method, in French: [references/methode.md](skills/soutenable-ia/references/methode.md). Scenario fields, in French:
[references/scenario.md](skills/soutenable-ia/references/scenario.md).

## Licence and sources

Written by Pascal Hoguet, under the [European Union Public Licence (EUPL-1.2)](LICENSE).

This project is independent of EcoLogits, Green Algorithms and ADEME, none of which has reviewed or endorsed it. It calls EcoLogits
(MPL-2.0) as an unmodified dependency, rewrites the Green Algorithms formulas (CC BY 4.0), and downloads data from its publishers
without redistributing it. The decision note cites clauses of the
[Clausier Numérique Responsable](https://clausier.institutnr.org/en/) by INR (CC BY 4.0). Attributions and scientific citations: [NOTICE](NOTICE).

Found a method error, an outdated factor or a badly handled case? Open an issue with your `scenario.json`, once you have removed any
confidential information and the name recorded in `validation`.
