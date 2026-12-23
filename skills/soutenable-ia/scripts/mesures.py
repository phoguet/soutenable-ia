# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
# SPDX-License-Identifier: EUPL-1.2
# Auteur : Pascal Hoguet
"""Transforme une mesure d'énergie en poste « calcul » du scénario : puissance, durée, débit et veille relevés.

Exemples :
  uv run scripts/mesures.py emissions.csv --requetes 200 --jetons-sortie 91000          CodeCarbon, banc d'essai de 200 requêtes
  uv run scripts/mesures.py zeus.csv --fenetre inference --hors-gpu-w 120 200            Zeus ne relève que les cartes
  uv run scripts/mesures.py rapport_boamps.json --executions-par-an 12                  BoAmps, traitement mensuel

Une mesure logicielle (CodeCarbon, NVML) ne voit ni l'alimentation ni les périphériques : comparée à un wattmètre, elle est
trop basse de 20 à 30 % sur la seule station testée par https://arxiv.org/abs/2509.22092, et davantage sans carte graphique.
La borne haute est donc relevée d'autant. Un wattmètre donne une valeur unique. Sortie : JSON, dont `poste` se recopie dans le scénario.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from datetime import date
from pathlib import Path

from sources import bi, dire, sorties_utf8

SOUS_ESTIMATION = 0.30          # part de la consommation que la mesure logicielle peut manquer
PAYS = {"france": "FRA", "germany": "DEU", "allemagne": "DEU", "belgium": "BEL", "belgique": "BEL", "spain": "ESP", "espagne": "ESP",
        "italy": "ITA", "italie": "ITA", "switzerland": "CHE", "suisse": "CHE", "ireland": "IRL", "irlande": "IRL", "netherlands": "NLD",
        "sweden": "SWE", "finland": "FIN", "poland": "POL", "united kingdom": "GBR", "united states": "USA", "usa": "USA", "canada": "CAN"}


class ErreurMesure(Exception):
    """Fichier inconnu ou insuffisant ; le message dit quoi ajouter."""


def rond(x: float) -> float:
    return float(f"{x:.6g}")


def flottant(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def lire_codecarbon(lignes: list[dict], alertes: list, choisies: list[str] | None) -> dict:
    # Une exécution peut écrire plusieurs lignes, toutes cumulées depuis son début : la plus longue la résume.
    executions = {}
    for l in lignes:
        if l["run_id"] not in executions or flottant(l["duration"]) > flottant(executions[l["run_id"]]["duration"]):
            executions[l["run_id"]] = l
    if choisies is None and len(executions) > 1:
        liste = "; ".join(f"{k} ({l.get('project_name') or '?'}, {flottant(l['duration']):.0f} s)" for k, l in executions.items())
        raise ErreurMesure(f"plusieurs exécutions dans ce fichier : {liste}. En choisir avec --execution ; en citer plusieurs les additionne.")
    if absentes := set(choisies or []) - set(executions):
        raise ErreurMesure(f"exécution absente du fichier : {', '.join(sorted(absentes))}. Présentes : {', '.join(executions)}.")
    ls = [l for k, l in executions.items() if choisies is None or k in choisies]
    if len({l.get("gpu_model") for l in ls}) > 1:
        raise ErreurMesure("les lignes de ce fichier viennent de machines différentes : les séparer, une mesure par machine.")
    x = ls[-1]
    if any(l.get("tracking_mode") == "process" for l in ls):
        alertes.append(bi("Mesure limitée à un processus : le reste de la machine n'y figure pas. Refaire la mesure avec tracking_mode=\"machine\", "
                          "ou la réserver à une machine partagée.",
                          "Measurement limited to one process: the rest of the machine is not included. Measure again with tracking_mode=\"machine\", "
                          "or use it only for a shared machine."))
    if x.get("country_iso_code"):
        alertes.append(bi(f"Zone {x['country_iso_code']} déduite par CodeCarbon de l'adresse réseau : à vérifier.",
                          f"Zone {x['country_iso_code']} inferred by CodeCarbon from the network address: to be checked."))
    # CodeCarbon multiplie déjà l'énergie par le PUE qu'on lui donne ; le moteur applique le sien.
    return {"outil": "CodeCarbon", "partielle": any(l.get("tracking_mode") == "process" for l in ls),
            "kwh": sum(flottant(l["energy_consumed"]) / (flottant(l.get("pue")) or 1) for l in ls),
            "secondes": sum(flottant(l["duration"]) for l in ls), "exacte": False, "zone": x.get("country_iso_code") or None,
            "hote": "cloud" if x.get("on_cloud") == "Y" or x.get("cloud_provider") else "serveur_local",
            "materiel": [m for m in (x.get("cpu_model"), x.get("gpu_model")) if m]}


def lire_zeus(lignes: list[dict], fenetre: str | None, hors_gpu_w) -> dict:
    noms = list(dict.fromkeys(l["window_name"] for l in lignes))
    if fenetre is None and len(noms) > 1:
        raise ErreurMesure(f"plusieurs fenêtres de mesure ({', '.join(noms)}), qui peuvent se recouvrir : en choisir une avec --fenetre.")
    ls = [l for l in lignes if fenetre is None or l["window_name"] == fenetre]
    if not ls:
        raise ErreurMesure(f"fenêtre « {fenetre} » absente. Fenêtres du fichier : {', '.join(noms)}.")
    if hors_gpu_w is None:
        raise ErreurMesure("Zeus ne relève que les cartes graphiques. Ajouter --hors-gpu-w BAS HAUT, la puissance du reste de la machine "
                           "(processeur, mémoire, ventilation, alimentation), relevée à la prise ou estimée.")
    s = sum(flottant(l["elapsed_time"]) for l in ls)
    j = sum(flottant(v) for l in ls for k, v in l.items() if k and k.startswith("gpu") and k.endswith("_energy"))
    return {"outil": "Zeus", "kwh": j / 3.6e6, "secondes": s, "exacte": True, "ajout_w": tuple(hors_gpu_w), "zone": None, "hote": "serveur_local",
            "materiel": []}


def lire_boamps(r: dict, alertes: list) -> dict:
    ms = [m for m in r["measures"] if m.get("powerConsumption") and m.get("measurementDuration")]
    if not ms:
        raise ErreurMesure("aucune mesure BoAmps avec « powerConsumption » et « measurementDuration ».")
    if len(ms) > 1:
        alertes.append(bi("Plusieurs mesures dans le rapport : la première est retenue.", "Several measurements in the report: the first one is used."))
    m, t = ms[0], r.get("task", {})
    methode = str(m.get("measurementMethod", ""))
    x = {"outil": f"BoAmps, {methode}" if methode else "BoAmps", "kwh": flottant(m["powerConsumption"]), "secondes": flottant(m["measurementDuration"]),
         "exacte": "watt" in methode.lower(), "zone": PAYS.get(str(r.get("environment", {}).get("country", "")).lower()),
         "hote": "cloud" if "cloud" in str(r.get("infrastructure", {}).get("infraType", "")).lower() else "serveur_local",
         "materiel": [c["componentName"] for c in r.get("infrastructure", {}).get("components", []) if c.get("componentName")]}
    if m.get("powerCalibrationMeasurement") and m.get("durationCalibrationMeasurement"):
        x["veille_w"] = flottant(m["powerCalibrationMeasurement"]) * 3.6e6 / flottant(m["durationCalibrationMeasurement"])
    if t.get("nbRequest"):
        x["requetes"] = flottant(t["nbRequest"])
        # Pour une inférence, BoAmps donne la taille moyenne d'une requête, pas la somme.
        for sens, champ in (("input", "entree"), ("output", "sortie")):
            q = sum(flottant(d.get("dataQuantity")) for d in t.get("dataset", []) if d.get("dataUsage") == sens and d.get("dataType") == "token")
            if q:
                x[champ] = q
    return x


def analyser(fichier: Path, requetes=None, jetons_sortie=None, jetons_entree=None, fenetre=None, hors_gpu_w=None, executions_par_an=1.0,
             executions=None, charge_reelle=False) -> dict:
    texte, alertes = fichier.read_text(encoding="utf-8-sig"), []
    if texte.lstrip().startswith("{"):
        r = json.loads(texte)
        if "measures" not in r:
            raise ErreurMesure("JSON sans « measures » : un rapport BoAmps est attendu.")
        x = lire_boamps(r, alertes)
    else:
        lignes = list(csv.DictReader(io.StringIO(texte)))
        champs = set(lignes[0]) if lignes else set()
        if {"run_id", "duration", "energy_consumed"} <= champs:
            x = lire_codecarbon(lignes, alertes, executions)
        elif {"window_name", "elapsed_time"} <= champs:
            x = lire_zeus(lignes, fenetre, hors_gpu_w)
        else:
            raise ErreurMesure("format non reconnu. Attendu : le CSV de CodeCarbon, le journal CSV de Zeus ou un rapport JSON BoAmps.")
    if x["secondes"] <= 0 or x["kwh"] <= 0:
        raise ErreurMesure("énergie ou durée nulle dans ce fichier.")
    n = requetes or x.get("requetes")
    sortie = jetons_sortie / n if jetons_sortie and n else x.get("sortie")
    entree = jetons_entree / n if jetons_entree and n else x.get("entree")
    partielle = x.get("partielle", False)
    # « mesuree » permet au moteur de trancher entre deux hébergements : réservé à une mesure de toute la machine, à la charge du service.
    franche = not partielle and (charge_reelle or not (n and sortie))
    trace = {"qualite": "mesuree" if franche else "estimee",
             "source": bi(f"Mesure {x['outil']}" + (", un seul processus" if partielle else "") + ("" if franche or partielle else ", charge du service non confirmée"),
                          f"{x['outil']} measurement" + (", single process" if partielle else "") + ("" if franche or partielle else ", service load not confirmed")),
             "date": date.today().isoformat()}
    if not franche and not partielle:
        alertes.append(bi("Poste marqué « estimee » : le verdict d'hébergement garde sa marge. Si le banc reproduit la charge du service (demandes simultanées, "
                          "longueur des textes), relancer avec --charge-reelle.",
                          "Item marked \"estimee\": the hosting verdict keeps its margin. If the test reproduces the service load (concurrent requests, "
                          "text lengths), run again with --charge-reelle."))

    def h(v, unite, haut=None):
        return {**({"valeur": rond(v)} if haut is None or haut == v else {"bas": rond(v), "haut": rond(haut)}), "unite": unite, **trace}
    w = x["kwh"] * 3.6e6 / x["secondes"]
    ajout = x.get("ajout_w", (0, 0))
    poste = {"id": "mesure", "type": "calcul", "libelle": "À compléter", "hote": x["hote"],
             "puissance_active_w": h(w + ajout[0], "W", (w if x["exacte"] else w / (1 - SOUS_ESTIMATION)) + ajout[1])}
    if x["zone"]:
        poste["zone"] = x["zone"]
    if x.get("veille_w"):
        poste["puissance_veille_w"] = h(x["veille_w"], "W")
    if n and sortie:
        # Débit de la machine entière, lecture de l'entrée comprise dans la durée.
        poste |= {"appels_par_unite": 1, "jetons_sortie": h(sortie, "jetons/requête"), "debit": {"sortie_s": h(n * sortie / x["secondes"], "jetons/s")}}
        if entree:
            poste["jetons_entree"] = h(entree, "jetons/requête")
            alertes.append(bi("Le débit de lecture n'est pas séparé : un levier sur le contexte resterait sans effet. Pour l'étudier, mesurer aussi « debit.entree_s ».",
                              "Reading throughput is not separated: a lever on context would show no effect. To study it, also measure \"debit.entree_s\"."))
        alertes.append(bi("Débit et puissance valent pour la charge et la longueur de contexte du banc d'essai. Des demandes qui arrivent une à une "
                          "coûtent plus cher que des lots.",
                          "Throughput and power hold for the load and context length of the test. Requests arriving one at a time cost more than batches."))
    else:
        poste["heures_actives"] = h(x["secondes"] / 3600 * executions_par_an, "h/an")
        alertes.append(bi(f"Durée comptée pour {executions_par_an:g} exécution(s) par an. Pour un service qui suit le volume, donner --requetes et --jetons-sortie.",
                          f"Duration counted for {executions_par_an:g} run(s) a year. For a service that follows volume, give --requetes and --jetons-sortie."))
    manque = [c for c in ("zone",) if c not in poste]
    alertes.append(bi("Reste à compléter : libellé, " + ("zone électrique, " if manque else "") + "PUE du site, matériel (« gpu », « cpu » ou « fabrication_kgco2e ») "
                      "pour la fabrication, heures allumées et veille si la machine attend entre deux calculs."
                      + (f" Matériel relevé : {', '.join(x['materiel'])}." if x["materiel"] else ""),
                      "Still to fill in: label, " + ("electricity zone, " if manque else "") + "site PUE, hardware (\"gpu\", \"cpu\" or \"fabrication_kgco2e\") "
                      "for manufacturing, powered-on hours and idle power if the machine waits between jobs."
                      + (f" Hardware found: {', '.join(x['materiel'])}." if x["materiel"] else "")))
    return {"mesure": {"outil": x["outil"], "energie_kwh": x["kwh"], "duree_s": x["secondes"], "puissance_moyenne_w": w}, "poste": poste, "alertes": alertes}


def main() -> int:
    sorties_utf8()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("fichier", type=Path, help="CSV de CodeCarbon, journal CSV de Zeus ou rapport JSON BoAmps")
    p.add_argument("--requetes", type=float, help="requêtes traitées pendant la mesure")
    p.add_argument("--jetons-sortie", type=float, help="jetons écrits pendant la mesure, au total")
    p.add_argument("--jetons-entree", type=float, help="jetons lus pendant la mesure, au total")
    p.add_argument("--fenetre", help="fenêtre Zeus à retenir")
    p.add_argument("--hors-gpu-w", type=float, nargs=2, metavar=("BAS", "HAUT"), help="puissance de la machine hors cartes graphiques (Zeus)")
    p.add_argument("--executions-par-an", type=float, default=1.0, help="pour un traitement qui ne suit pas le volume (1 par défaut)")
    p.add_argument("--execution", nargs="+", help="run_id CodeCarbon à retenir, si le fichier en contient plusieurs")
    p.add_argument("--charge-reelle", action="store_true", help="la mesure reproduit la charge du service : demandes simultanées et longueur des textes")
    p.add_argument("--sortie", type=Path, help="fichier JSON (par défaut : sortie standard)")
    a = p.parse_args()
    try:
        r = analyser(a.fichier, a.requetes, a.jetons_sortie, a.jetons_entree, a.fenetre, a.hors_gpu_w, a.executions_par_an, a.execution,
                     a.charge_reelle)
    except (ErreurMesure, OSError, json.JSONDecodeError, UnicodeDecodeError) as x:
        print(f"Erreur : {dire(x)}", file=sys.stderr)
        return 1
    texte = json.dumps(r, ensure_ascii=False, indent=1)
    if a.sortie:
        a.sortie.write_text(texte + "\n", encoding="utf-8")
        texte = json.dumps({"poste": str(a.sortie), "mesure": r["mesure"], "alertes": r["alertes"]}, ensure_ascii=False, indent=1)
    print(texte)
    return 0


if __name__ == "__main__":
    sys.exit(main())
