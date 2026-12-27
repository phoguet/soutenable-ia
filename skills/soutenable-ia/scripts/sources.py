# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
# SPDX-License-Identifier: EUPL-1.2
# Auteur : Pascal Hoguet
"""Cherche la dernière version des sources (EcoLogits, Green Algorithms, Base Carbone de l'ADEME) et rend leurs valeurs.

Exemples :
  uv run scripts/sources.py                               dernières versions, JSON sur la sortie standard
  uv run scripts/sources.py --resume                      versions, dates et licences seulement
  uv run scripts/sources.py --base-carbone export.csv     export officiel de base-empreinte.ademe.fr, prioritaire
  uv run scripts/sources.py --hors-ligne                  dernier cache, daté

Licences. Rien n'est redistribué : chaque fichier est téléchargé chez son éditeur, par l'utilisateur, au moment du
calcul. Les fichiers WikiChip (CC BY-NC-SA) et Electricity Maps (ODbL) du dépôt Green Algorithms ne sont jamais lus.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import http.client
import io
import json
import os
import re
import subprocess
import sys
import unicodedata
import urllib.parse
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path

REFERENCES = Path(__file__).resolve().parent.parent / "assets" / "references.json"
GA_DEPOT = "Cambridge-Sustainable-Computing-Lab"
GA_BRUT = f"https://raw.githubusercontent.com/{GA_DEPOT}"
GA_API = f"https://api.github.com/repos/{GA_DEPOT}/Green-Algorithms-data/commits/main"
ADEME = "https://data.ademe.fr/data-fair/api/v1/datasets/base-carboner"
INCUBATEUR = "incubateur-ademe/publicodes-commun"
FICHIER_INCUBATEUR = "src/commun.publicodes"
LICENCE_INCUBATEUR = "MIT"
RTE = "https://odre.opendatasoft.com/api/explore/v2.1/catalog/datasets/eco2mix-national-cons-def"
LISSAGE = 4          # depuis le facteur 2024 : moyenne de l'année et des trois précédentes ; auparavant, des quatre années précédentes
MOIS_PUBLICATION = 7  # l'ADEME publie le facteur d'une année au printemps suivant : en juillet, il est attendu
MIX_FRANCE = "Electricité > Mix réseau électrique > France continentale > Moyen"
MIX_ETRANGER = "Electricité > Mix réseau électrique > Autres pays du monde"
VOITURE = "Transport de personnes > Routier > Voiture particulière > Moyenne parc - toutes motorisations"
LICENCE_ECOLOGITS = "MPL-2.0"
INTERDITS = {"wikichip": "CC BY-NC-SA 4.0 (usage commercial interdit)", "electricitymap": "ODbL"}
PAYS = {"canada": "CAN", "etats-unis": "USA", "australie": "AUS", "japon": "JPN", "belgique": "BEL", "danemark": "DNK",
        "finlande": "FIN", "allemagne": "DEU", "irlande": "IRL", "italie": "ITA", "pays-bas": "NLD", "norvege": "NOR",
        "pologne": "POL", "espagne": "ESP", "suede": "SWE", "suisse": "CHE", "royaume-uni": "GBR", "portugal": "PRT",
        "singapour": "SGP", "inde": "IND", "bresil": "BRA"}

ATTRIBUTIONS = [
    {"id": "ecologits", "titre": "EcoLogits (bibliothèque Python)", "auteurs": "Samuel Rincé et Adrien Banse",
     "licence": "MPL-2.0", "licence_url": "https://www.mozilla.org/en-US/MPL/2.0/",
     "url": "https://github.com/mlco2/ecologits",
     "citation": "Rincé, S., Banse, A. (2025). EcoLogits: Evaluating the Environmental Impacts of Generative AI. "
                 "Journal of Open Source Software, 10(111), 7471. https://doi.org/10.21105/joss.07471",
     "usage": "Bibliothèque installée depuis PyPI et appelée telle quelle ; aucun de ses fichiers n'est livré ici.",
     "usage_en": "Library installed from PyPI and called as is; none of its files is shipped here.",
     "titre_en": "EcoLogits (Python library)",
     "modifications": "Aucune. Le facteur CO2e de l'électricité française est remplacé après coup par celui de l'ADEME.",
     "modifications_en": "None. The CO2e factor of French electricity is replaced afterwards by ADEME's."},
    {"id": "ecologits-methode", "titre": "Méthodologie EcoLogits", "auteurs": "Samuel Rincé, Adrien Banse et contributeurs",
     "licence": "CC BY-SA 4.0", "licence_url": "https://creativecommons.org/licenses/by-sa/4.0/",
     "url": "https://ecologits.ai/latest/methodology/",
     "citation": "Facteurs électriques d'EcoLogits : Our World in Data (CO2e), ADEME Base Empreinte (métaux), "
                 "World Resources Institute (eau).",
     "usage": "Citée en lien ; son texte n'est pas reproduit.", "modifications": "Sans objet.",
     "titre_en": "EcoLogits methodology", "usage_en": "Cited by link; its text is not reproduced.", "modifications_en": "Not applicable.",
     "citation_en": "Electricity factors in EcoLogits: Our World in Data (CO2e), ADEME Base Empreinte (metals), "
                    "World Resources Institute (water)."},
    {"id": "ga-methode", "titre": "Green Algorithms (méthode et calculateur)",
     "auteurs": "Loïc Lannelongue, Jason Grealey, Michael Inouye et contributeurs",
     "licence": "CC BY 4.0", "licence_url": "https://creativecommons.org/licenses/by/4.0/",
     "url": f"https://github.com/{GA_DEPOT}/Green-Algorithms-calculator",
     "citation": "Lannelongue, L., Grealey, J., Inouye, M. (2021). Green Algorithms: Quantifying the Carbon Footprint "
                 "of Computation. Advanced Science, 8(12), 2100707. https://doi.org/10.1002/advs.202100707",
     "usage": "Formules d'énergie et de fabrication réécrites pour ce skill.",
     "titre_en": "Green Algorithms (method and calculator)", "usage_en": "Energy and manufacturing formulas rewritten for this skill.",
     "modifications": "Ajouts du skill : consommation de veille, eau et métaux de l'électricité, autres règles "
                      "d'affectation de la fabrication, facteur électrique de l'ADEME ou d'EcoLogits.",
     "modifications_en": "Added by the skill: idle consumption, water and metals of electricity, other manufacturing "
                         "allocation rules, electricity factor from ADEME or EcoLogits."},
    {"id": "ga-donnees", "titre": "Données Green Algorithms", "auteurs": "Cambridge Sustainable Computing Lab",
     "licence": "Aucune licence générale publiée", "licence_url": "",
     "titre_en": "Green Algorithms data", "licence_en": "No general licence published",
     "url": f"https://github.com/{GA_DEPOT}/Green-Algorithms-data",
     "citation": "Constantes de fabrication, puissances des composants et PUE par défaut ; sources d'origine indiquées "
                 "dans chaque fichier.",
     "citation_en": "Manufacturing constants, component power and default PUE; original sources are given in each file.",
     "usage": "Lues chez l'éditeur au moment du calcul, jamais redistribuées. Fichiers WikiChip et Electricity Maps non lus.",
     "usage_en": "Read from the publisher at run time, never redistributed. WikiChip and Electricity Maps files are not read.",
     "modifications": "Aucune.", "modifications_en": "None."},
    {"id": "ademe", "titre": "Base Carbone®", "auteurs": "ADEME",
     "licence": "Licence Ouverte 2.0 (Etalab)", "licence_url": "https://www.etalab.gouv.fr/licence-ouverte-open-licence/",
     "url": "https://data.ademe.fr/datasets/base-carboner",
     "citation": "Facteurs d'émission de l'électricité et de la voiture moyenne, avec leur version et leur date.",
     "citation_en": "Emission factors for electricity and for the average car, with their version and date.",
     "usage": "Lue par l'API ouverte, ou dans l'export officiel fourni par l'utilisateur.", "modifications": "Aucune.",
     "usage_en": "Read through the open API, or from the official export supplied by the user.", "modifications_en": "None."},
    {"id": "publicodes", "titre": "publicodes-commun", "auteurs": "Incubateur de l'ADEME",
     "licence": "MIT", "licence_url": "https://opensource.org/license/mit", "url": f"https://github.com/{INCUBATEUR}",
     "citation": "Facteur du mix électrique français, repris de la Base Empreinte® de l'ADEME.",
     "citation_en": "French electricity mix factor, taken from ADEME's Base Empreinte®.",
     "usage": "Lue au moment du calcul quand elle donne une année plus récente que l'API ouverte ; aucun fichier n'est livré ici.",
     "usage_en": "Read at run time when it gives a more recent year than the open API; none of its files is shipped here.",
     "modifications": "Aucune.", "modifications_en": "None."},
    {"id": "rte", "titre": "éCO2mix, données nationales consolidées", "titre_en": "éCO2mix, consolidated national data",
     "auteurs": "RTE", "licence": "Licence Ouverte 2.0 (Etalab)",
     "licence_url": "https://www.etalab.gouv.fr/licence-ouverte-open-licence/",
     "url": "https://odre.opendatasoft.com/explore/dataset/eco2mix-national-cons-def/",
     "citation": "Intensité carbone et consommation d'électricité en France, au pas de la demi-heure.",
     "citation_en": "Carbon intensity and electricity consumption in France, every half hour.",
     "usage": "Sert à estimer le facteur de l'année que l'ADEME n'a pas encore publiée ; n'entre dans aucun total.",
     "usage_en": "Used to estimate the factor of the year ADEME has not published yet; not included in any total.",
     "modifications": "Moyennes pondérées par la consommation, calculées par le skill.",
     "modifications_en": "Consumption-weighted averages computed by the skill."},
]


def signature(sc: dict) -> str:
    """Empreinte des données d'entrée : change dès que l'une d'elles change. Les textes du rapport n'en font pas partie."""
    entrees = {k: v for k, v in sc.items() if k not in ("commentaires", "validation", "lire_moi", "langue")}
    return hashlib.sha256(json.dumps(entrees, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]


def sorties_utf8() -> None:
    """Sous Windows, une sortie capturée par un assistant n'est pas en UTF-8 par défaut : accents et espaces fines feraient tout arrêter."""
    for flux in (sys.stdout, sys.stderr):
        if hasattr(flux, "reconfigure"):
            flux.reconfigure(encoding="utf-8")


def dire(x: Exception) -> str:
    """Une erreur de lecture en français courant ; les messages du skill passent tels quels."""
    if isinstance(x, FileNotFoundError):
        return f"fichier introuvable : {x.filename}. Vérifier le chemin et le dossier de lancement."
    if isinstance(x, UnicodeDecodeError):
        return f"{getattr(x, 'fichier', 'le fichier')} n'est pas en UTF-8. L'enregistrer dans cet encodage, puis relancer."
    if isinstance(x, subprocess.TimeoutExpired):
        return "EcoLogits n'a pas répondu à temps. Au premier lancement, uv le télécharge : relancer la même commande, le téléchargement reprendra."
    if isinstance(x, json.JSONDecodeError):
        return f"{getattr(x, 'fichier', 'le fichier')} n'est pas un JSON valide, ligne {x.lineno}, colonne {x.colno} ({x.msg}). Souvent une virgule ou un guillemet en trop ou oublié."
    return str(x)


def ecrire(chemin: Path, texte: str) -> None:
    """Écrit un fichier de l'étude, en créant son dossier au besoin."""
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(texte, encoding="utf-8")


def lire_json(chemin: Path):
    """Un fichier JSON en UTF-8, avec ou sans marque d'ordre ; une erreur de lecture porte le nom du fichier."""
    try:
        return json.loads(Path(chemin).read_text(encoding="utf-8-sig"))
    except ValueError as x:
        x.fichier = str(chemin)
        raise


def sans_image(texte: str) -> str:
    """Un libellé venu du code ou d'un journal ne doit pas charger une image distante à l'affichage du Markdown."""
    return re.sub(r"!(?=\[[^\]\n]*\][(\[])", r"!\\", texte)


def bi(fr: str, en: str) -> dict:
    """Message dans les deux langues du rapport."""
    return {"fr": fr, "en": en}


class ErreurSource(Exception):
    """Source inaccessible ou illisible ; le message dit quoi faire."""


# Tout ce qu'une réponse absente, tronquée ou présentée autrement peut lever.
ILLISIBLE = (OSError, LookupError, TypeError, ValueError, http.client.HTTPException, ErreurSource)


def raison(e: Exception, langue: str) -> str:
    """Motif lisible d'une lecture ratée. GitHub accepte 60 appels par heure et par adresse, sans compte."""
    if isinstance(e, urllib.error.HTTPError) and e.code in (403, 429):
        return {"fr": "trop de demandes à ce site, réessayer dans une heure", "en": "too many requests to this site, try again in an hour"}[langue]
    return str(e) or type(e).__name__


def lire_reseau(url: str) -> bytes:
    requete = urllib.request.Request(url, headers={"User-Agent": "soutenable-ia-skill"})
    with urllib.request.urlopen(requete, timeout=25) as r:
        return r.read()


def _json(octets: bytes) -> dict:
    return json.loads(octets.decode("utf-8", "replace"), strict=False)


def _nombre(texte) -> float | None:
    try:
        return float(str(texte).replace(",", ".").replace("\u202f", "").strip())
    except ValueError:
        return None


def _sans_accent(texte: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texte) if not unicodedata.combining(c)).lower().strip()


# --- EcoLogits

def lire_ecologits(lire) -> tuple[dict, list[str]]:
    d = _json(lire("https://pypi.org/pypi/ecologits/json"))
    info, urls = d["info"], d.get("urls") or []
    licence = info.get("license_expression") or info.get("license") or "non indiquée"
    alertes = [] if licence == LICENCE_ECOLOGITS else [
        bi(f"EcoLogits {info['version']} annonce la licence « {licence} » au lieu de {LICENCE_ECOLOGITS} : à relire avant usage.",
           f"EcoLogits {info['version']} declares licence “{licence}” instead of {LICENCE_ECOLOGITS}: review before use.")]
    date = urls[0]["upload_time_iso_8601"][:10] if urls else None
    return {"version": info["version"], "date": date, "licence": licence}, alertes


# --- Green Algorithms

def _versions(yml: str) -> dict[str, dict[str, str]]:
    """Lit la liste des fichiers par version : un YAML à deux niveaux, sans dépendance."""
    blocs, courant = {}, None
    for ligne in yml.splitlines():
        if m := re.match(r"^(v[\d.]+):\s*(#.*)?$", ligne):
            courant = blocs.setdefault(m[1], {})
        elif courant is not None and (m := re.match(r'^\s+(\w+):\s*"([^"]+)"', ligne)):
            courant[m[1]] = m[2]
    return blocs


def _table(octets: bytes, cle: str) -> list[dict]:
    """Lignes d'un CSV dont l'en-tête, parfois précédé d'une ligne d'unités, commence par `cle`."""
    lignes = list(csv.reader(io.StringIO(octets.decode("utf-8-sig", "replace"))))
    debut = next((i for i, l in enumerate(lignes) if l and l[0].strip() == cle), None)
    if debut is None:
        raise ErreurSource(f"Format inattendu dans les données Green Algorithms : colonne « {cle} » absente.")
    return [dict(zip(lignes[debut], l)) for l in lignes[debut + 1:] if l and l[0].strip()]


def lire_green_algorithms(lire, commit: str | None = None) -> tuple[dict, list[str]]:
    date = None
    if commit is None:
        c = _json(lire(GA_API))
        commit, date = c["sha"], c["commit"]["committer"]["date"][:10]
    blocs = _versions(lire(f"{GA_BRUT}/Green-Algorithms-calculator/master/utils/data_sources.yml").decode())
    blocs = {v: f for v, f in blocs.items() if "hardware_impacts" in f}
    if not blocs:
        raise ErreurSource("Aucune version des données Green Algorithms avec les constantes de fabrication.")
    version = max(blocs, key=lambda v: [int(x) for x in v[1:].split(".") if x])
    alertes = []

    def table(nom: str, cle: str) -> list[dict]:
        chemin = blocs[version].get(nom, "")
        for motif, licence in INTERDITS.items():
            if motif in chemin.lower():
                alertes.append(bi(f"Fichier {chemin} non lu : licence {licence}. Donner la puissance du composant à la main.",
                                  f"File {chemin} not read: licence {licence}. Enter the component power by hand."))
                return []
        return _table(lire(f"{GA_BRUT}/Green-Algorithms-data/{commit}/{version}/{chemin}"), cle) if chemin else []

    constantes = {l["variable"].strip(): n for l in table("hardware_impacts", "variable")
                  if (n := _nombre(l["value"])) is not None}
    gpu = {l["model"].strip(): {"tdp": _nombre(l["TDP"]), "die": _nombre(l["die_area"]), "memoire": _nombre(l["memory"])}
           for l in table("GPUs", "model")}
    cpu = {l["model"].strip(): {"tdp": _nombre(l["TDP"]), "coeurs": _nombre(l["n_cores"]), "die": _nombre(l["die_area"])}
           for l in table("CPUs", "model")}
    pue = {l["provider"].strip(): _nombre(l["PUE"]) for l in table("PUE", "provider")}
    return {"version": version, "commit": commit, "date": date, "constantes": constantes, "gpu": gpu, "cpu": cpu,
            "pue": pue}, alertes


# --- Base Carbone

def _mix(lignes: list[dict], origine: str) -> dict:
    """Mix moyen français : élément valide de l'année la plus récente. Accepte les noms de l'API et ceux de l'export."""
    retenues = []
    for brut in lignes:
        l = {k.replace("_", " "): v for k, v in brut.items() if k}
        annee = re.match(r"^(\d{4}) - mix moyen", l.get("Nom attribut français") or "")
        valeur = _nombre(l.get("Total poste non décomposé"))
        if (annee and valeur and l.get("Type Ligne") == "Elément" and l.get("Code de la catégorie") == MIX_FRANCE
                and (l.get("Statut de l'élément") or "").startswith("Valide")):
            retenues.append({"valeur": valeur, "annee": int(annee[1]), "unite": "kgCO2e/kWh",
                             "modifie_le": l.get("Date de modification"), "incertitude_pc": _nombre(l.get("Incertitude"))})
    if not retenues:
        raise ErreurSource(f"{origine} : aucune ligne « mix moyen » valide pour la France. Vérifier qu'il s'agit de "
                           "l'export complet de la Base Carbone, au format CSV.")
    return max(retenues, key=lambda m: m["annee"])


def _lignes_ademe(lire, categorie: str) -> list[dict]:
    q = urllib.parse.urlencode({"qs": f'Code_de_la_catégorie:"{categorie}"', "size": 200}, quote_via=urllib.parse.quote)
    return _json(lire(f"{ADEME}/lines?{q}"))["results"]


def lire_voiture(lire) -> dict | None:
    """Voiture moyenne en France, en kgCO2e par km d'usage : l'équivalence du rapport. La fabrication est retirée, comme
    dans le total de l'étude. None si la ligne manque ou se lit mal : une image ne doit jamais bloquer le calcul."""
    try:
        lignes = [l for l in _lignes_ademe(lire, VOITURE) if l.get("Nom_attribut_français") == "Motorisation moyenne"
                  and l.get("Unité_français") == "kgCO2e/km" and (l.get("Statut_de_l'élément") or "").startswith("Valide")]
        e = max((l for l in lignes if l["Type_Ligne"] == "Elément"), key=lambda l: l["Nom_frontière_français"])
        id_ = e["Identifiant_de_l'élément"]
        fab = next(l for l in lignes if l["Type_Ligne"] == "Poste" and l["Identifiant_de_l'élément"] == id_ and l.get("Type_poste") == "Fabrication")
        total, fab = _nombre(e["Total_poste_non_décomposé"]), _nombre(fab["Total_poste_non_décomposé"])
        return {"valeur": round(total - fab, 6), "total": total, "fabrication": fab, "annee": e["Nom_frontière_français"], "id": id_}
    except (*ILLISIBLE, StopIteration):
        return None


def lire_base_carbone(lire) -> tuple[dict, list[str]]:
    fiche = _json(lire(ADEME))
    version = re.search(r"V\d+(\.\d+)*", fiche.get("description") or "")
    etranger = {}
    for l in _lignes_ademe(lire, MIX_ETRANGER):
        code = PAYS.get(_sans_accent(l.get("Sous-localisation_géographique_français") or ""))
        if code and l.get("Type_Ligne") == "Elément" and (l.get("Statut_de_l'élément") or "").startswith("Valide"):
            etranger[code] = l.get("Total_poste_non_décomposé")
    return {"version": version[0] if version else "non indiquée", "date": (fiche.get("dataUpdatedAt") or "")[:10] or None,
            "origine": "API ouverte", "mix_france": _mix(_lignes_ademe(lire, MIX_FRANCE), "API ouverte de l'ADEME"),
            "etranger": etranger, "voiture": lire_voiture(lire)}, []


def lire_incubateur(lire) -> tuple[dict, list[str]]:
    """Mix moyen français repris de la Base Empreinte par l'incubateur de l'ADEME, souvent en avance sur l'API ouverte."""
    c = _json(lire(f"https://api.github.com/repos/{INCUBATEUR}/commits?path={FICHIER_INCUBATEUR}&per_page=1"))[0]
    brut = f"https://raw.githubusercontent.com/{INCUBATEUR}/{c['sha']}"
    regle = re.search(r"^mix électrique \. empreinte carbone:\n((?:[ \t].*\n|\n)+)",
                      lire(f"{brut}/{FICHIER_INCUBATEUR}").decode("utf-8") + "\n", re.M)
    corps = regle[1] if regle else ""
    valeur = re.search(r"^\s+formule:\s*([\d.]+)\s*$", corps, re.M)
    annee = re.search(r"(\d{4}) - mix moyen/consommation", corps)
    if not (valeur and annee and re.search(r"^\s+unité:\s*kgCO2e/kWh\s*$", corps, re.M) and 0.005 < float(valeur[1]) < 0.5):
        raise ErreurSource("facteur du mix électrique absent, ou présenté autrement")
    licence = _json(lire(f"{brut}/package.json")).get("license") or "non indiquée"
    alertes = [] if licence == LICENCE_INCUBATEUR else [
        bi(f"publicodes-commun annonce la licence « {licence} » au lieu de {LICENCE_INCUBATEUR} : à relire avant usage.",
           f"publicodes-commun declares licence “{licence}” instead of {LICENCE_INCUBATEUR}: review before use.")]
    return {"mix_france": {"valeur": float(valeur[1]), "annee": int(annee[1]), "unite": "kgCO2e/kWh"}, "licence": licence,
            "commit": c["sha"], "date": c["commit"]["committer"]["date"][:10]}, alertes


def lire_rte(lire) -> tuple[dict, list[str]]:
    """Émissions et consommation mensuelles consolidées : combustion en France seulement, sans amont ni importations."""
    q = urllib.parse.urlencode({
        "select": "sum(taux_co2*consommation) as emis,sum(consommation) as conso,count(*) as n",
        "where": f"taux_co2 is not null and consommation is not null and date_heure>=date'{date.today().year - 6}-01-01'",
        "group_by": "year(date_heure) as a,month(date_heure) as m", "order_by": "a,m", "limit": 100,
        "timezone": "Europe/Paris"}, quote_via=urllib.parse.quote)
    lignes = _json(lire(f"{RTE}/records?{q}"))["results"]
    # Un mois compte environ 1 440 demi-heures ; un mois entamé est écarté.
    mois = {f"{l['a']}-{l['m']:02d}": [l["emis"], l["conso"]] for l in lignes if l["n"] >= 1300 and l["conso"]}
    if not mois:
        raise ErreurSource("aucun mois complet")
    return {"mois": mois}, []


def estimer_annee_suivante(mix: dict, mois: dict) -> dict | None:
    """Facteur ADEME de l'année suivante : dans la moyenne sur quatre ans, cette année remplace la plus ancienne."""
    suivante, sortante = mix["annee"] + 1, mix["annee"] + 1 - LISSAGE
    anciens = [k for k in mois if k.startswith(f"{sortante}-")]
    fenetre = sorted(k for k in mois if k <= f"{suivante}-12")[-12:]
    debut = f"{suivante - 1}-{int(fenetre[-1][5:]) % 12 + 1:02d}" if fenetre and fenetre[-1] < f"{suivante}-12" else f"{suivante}-01"
    if len(anciens) < 12 or len(fenetre) < 12 or fenetre[0] != debut or sum(k.startswith(f"{suivante}-") for k in fenetre) < 6:
        return None

    def intensite(cles):
        return sum(mois[k][0] for k in cles) / sum(mois[k][1] for k in cles) / 1000
    return {"annee": suivante, "valeur": mix["valeur"] + (intensite(fenetre) - intensite(anciens)) / LISSAGE,
            "jusqu_a": fenetre[-1], "sortante": sortante}


def lire_export(chemin: Path) -> dict:
    octets = Path(chemin).read_bytes()
    try:
        texte = octets.decode("utf-8-sig")
    except UnicodeDecodeError:
        texte = octets.decode("cp1252", "replace")
    return _mix(list(csv.DictReader(io.StringIO(texte), delimiter=";")), "Export officiel")


def retenir_mix(api: dict, incubateur: dict | None, rte: dict | None, export: dict | None, jour: date) -> tuple[dict, list[dict]]:
    """Facteur français : l'export fourni par l'utilisateur, sinon l'année la plus récente ; à année égale, l'API ouverte."""
    bc, alertes = {**api, "mix_api_ouverte": api["mix_france"], "version_api": api["version"]}, []
    recent = incubateur["mix_france"] if incubateur else None
    if export:
        bc.update(mix_france=export, origine="export officiel", version="export")
        connue = max(api["mix_france"]["annee"], recent["annee"] if recent else 0)
        if export["annee"] < connue:
            alertes.append(bi(f"L'export de la Base Carbone s'arrête au mix {export['annee']}, alors que celui de {connue} est publié : "
                              "télécharger un export plus récent.",
                              f"The Base Carbone export stops at the {export['annee']} mix, although the {connue} mix is published: "
                              "download a more recent export."))
    elif recent and recent["annee"] > api["mix_france"]["annee"]:
        bc.update(mix_france=recent, origine="incubateur", version=f"publicodes-commun {incubateur['commit'][:7]}",
                  date_incubateur=incubateur["date"])
    annee = bc["mix_france"]["annee"]
    attendue = jour.year - (1 if jour.month >= MOIS_PUBLICATION else 2)
    if annee < attendue:
        alertes.append(bi(f"Facteur électrique français trop ancien : mix {annee}, alors que celui de {attendue} devrait être publié. "
                          "Télécharger l'export officiel sur base-empreinte.ademe.fr et le passer avec --base-carbone.",
                          f"French electricity factor too old: {annee} mix, although the {attendue} one should be published. "
                          "Download the official export from base-empreinte.ademe.fr and pass it with --base-carbone."))
    if rte and (estimation := estimer_annee_suivante(bc["mix_france"], rte["mois"])):
        bc["estimation"] = estimation
    return bc, alertes


# --- Ensemble

def dossier_cache() -> Path:
    return Path(os.environ.get("SOUTENABLE_IA_CACHE") or Path.home() / ".cache" / "soutenable-ia")


def mettre_a_jour(cache: Path | None = None, lire=lire_reseau, hors_ligne: bool = False,
                  base_carbone: Path | None = None, jour: date | None = None) -> dict:
    fichier = (cache or dossier_cache()) / "sources.json"
    try:
        ancien = lire_json(fichier) if fichier.exists() else {}
    except (OSError, ValueError):
        ancien = {}     # cache abîmé : comme s'il n'existait pas, il sera réécrit
    if hors_ligne and not ancien:
        raise ErreurSource("Aucun cache : une première exécution avec une connexion est nécessaire.")
    maintenant = datetime.now(timezone.utc).isoformat(timespec="seconds")
    resultat, alertes = {}, []
    if hors_ligne:
        lu = ancien["lu_le"][:10]
        alertes.append(bi(f"Hors ligne : valeurs du cache, lues le {lu}. Une version plus récente existe peut-être.",
                          f"Offline: cached values, read on {lu}. A newer version may exist."))
        resultat = {k: ancien[k] for k in ("ecologits", "green_algorithms", "base_carbone", "incubateur", "rte") if k in ancien}
    else:
        a_lire = (("ecologits", "EcoLogits", lire_ecologits), ("green_algorithms", "Green Algorithms", lire_green_algorithms),
                  ("base_carbone", "Base Carbone", lire_base_carbone), ("incubateur", "publicodes-commun", lire_incubateur),
                  ("rte", "RTE", lire_rte))
        # Cinq sites différents, lus en même temps ; les réponses se traitent dans l'ordre, pour des avertissements stables.
        with ThreadPoolExecutor(len(a_lire)) as fils:
            lectures = {cle: fils.submit(fonction, lire) for cle, _, fonction in a_lire}
        for cle, nom, _ in a_lire:
            try:
                resultat[cle], a = lectures[cle].result()
                resultat[cle]["lu_le"] = maintenant
                alertes += a
            except ILLISIBLE as e:
                if cle not in ancien and cle in ("incubateur", "rte"):
                    alertes.append(bi(f"{nom} : lecture impossible ({e}), calcul poursuivi sans cette source.",
                                      f"{nom}: could not be read ({e}), calculation continued without this source."))
                    continue
                if cle not in ancien and cle == "green_algorithms":
                    # Premier usage derrière une adresse partagée : l'API de GitHub limite les appels, pas ses fichiers.
                    try:
                        valide = json.loads(REFERENCES.read_text(encoding="utf-8"))["green_algorithms"]["commit"]
                        resultat[cle], a = lire_green_algorithms(lire, valide)
                        resultat[cle]["lu_le"] = maintenant
                        alertes += a + [bi(f"{nom} : dernière version introuvable ({e}), version validée du skill utilisée.",
                                           f"{nom}: latest version could not be found ({e}), the version validated with the skill was used.")]
                        continue
                    except ILLISIBLE:
                        pass
                if cle not in ancien:
                    raise ErreurSource(f"{nom} : lecture impossible ({e}) et aucun cache. Vérifier la connexion.") from e
                resultat[cle] = ancien[cle]
                lu = ancien[cle].get("lu_le", "?")[:10]
                alertes.append(bi(f"{nom} : lecture impossible ({raison(e, 'fr')}), valeurs du cache du {lu}.",
                                  f"{nom}: could not be read ({raison(e, 'en')}), cached values from {lu} used."))
        try:
            fichier.parent.mkdir(parents=True, exist_ok=True)
            provisoire = fichier.with_suffix(f".{os.getpid()}.tmp")
            provisoire.write_text(json.dumps({"lu_le": maintenant, **resultat}, ensure_ascii=False), encoding="utf-8")
            os.replace(provisoire, fichier)
        except OSError as e:
            alertes.append(bi(f"Cache des sources non enregistré ({e}) : le calcul est complet, mais ne pourra pas se refaire hors ligne.",
                              f"Source cache not saved ({e}): the calculation is complete, but cannot be redone offline."))
    incubateur, rte = resultat.pop("incubateur", None), resultat.pop("rte", None)
    resultat["base_carbone"], a = retenir_mix(resultat["base_carbone"], incubateur, rte,
                                              lire_export(base_carbone) if base_carbone else None, jour or date.today())
    alertes += a
    return {"lu_le": ancien["lu_le"] if hors_ligne else maintenant, **resultat, "attributions": ATTRIBUTIONS,
            "avertissements": alertes}


def main() -> int:
    sorties_utf8()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--base-carbone", type=Path, metavar="EXPORT.csv", help="export officiel de la Base Carbone")
    p.add_argument("--hors-ligne", action="store_true", help="utiliser le dernier cache, sans réseau")
    p.add_argument("--resume", action="store_true", help="versions et licences, sans les tables de valeurs")
    a = p.parse_args()
    try:
        s = mettre_a_jour(hors_ligne=a.hors_ligne, base_carbone=a.base_carbone)
    except (ErreurSource, OSError) as e:
        print(f"Erreur : {dire(e)}", file=sys.stderr)
        return 1
    if a.resume:
        s["green_algorithms"] = {k: v for k, v in s["green_algorithms"].items() if k in ("version", "commit", "date", "lu_le")}
    json.dump(s, sys.stdout, ensure_ascii=False, indent=2)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
