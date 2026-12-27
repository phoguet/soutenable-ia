# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
# SPDX-License-Identifier: EUPL-1.2
# Auteur : Pascal Hoguet
"""Estime l'empreinte annuelle d'une application IA, puis celle de scénarios de réduction et d'hébergement.

Exemples :
  uv run scripts/estimer.py empreinte/scenario.json --sortie empreinte/resultat.json
  uv run scripts/estimer.py empreinte/scenario.json --base-carbone export.csv --sortie empreinte/resultat.json
  uv run scripts/estimer.py empreinte/scenario.json --depuis ancien-resultat.json --sortie empreinte/resultat.json     suivi entre deux études
  uv run scripts/estimer.py --rejouer empreinte/resultat.json           même calcul, avec les valeurs archivées, sans réseau

Entrée : un scénario JSON (modèle commenté : assets/scenario-exemple.json). Sortie : JSON, lu par rapport.py.
Toute fourchette est une enveloppe [bas, haut] de scénarios, sans probabilité ni valeur centrale.

Attribution : l'énergie et la fabrication du matériel suivent la méthode Green Algorithms de L. Lannelongue, J. Grealey
et M. Inouye (https://doi.org/10.1002/advs.202100707), calculateur sous CC BY 4.0
(https://creativecommons.org/licenses/by/4.0/). Formules réécrites ici ; ajouts propres au skill : veille, eau et métaux de
l'électricité, règles d'affectation de la fabrication. Les appels d'API sont calculés par EcoLogits (MPL-2.0).
"""
from __future__ import annotations

import argparse
import copy
import difflib
import itertools
import json
import math
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import sources as module_sources
from sources import bi, dire, ecrire, lire_json, signature, sorties_utf8

ICI = Path(__file__).resolve().parent
REFERENCES = ICI.parent / "assets" / "references.json"
IND = ("energie", "co2e_usage", "eau", "metaux_usage", "co2e_fab", "metaux_fab")
UNITES = {"energie": "kWh", "co2e_usage": "kgCO2e", "eau": "L", "metaux_usage": "kgSbe", "co2e_fab": "kgCO2e",
          "metaux_fab": "kgSbe"}
ADDITIONNABLES = ("energie", "co2e_usage")
SCENARIOS = ("S1", "S2", "S3")
SOLIDES = ("mesuree", "documentee", "modelisee")
SEUIL_ROBUSTE = 0.10
CONTEXTE = ("jetons_entree", "jetons_cache", "part_cache")   # non comptés par EcoLogits
ECART_NOMINAL = 2.5          # puissance nominale / EcoLogits à matériel et lot identiques : borne haute, voir methode.md
HEURES_AN = 8766
# mJ par jeton d'entrée et par milliard de paramètres actifs, en centre de données. Dérivation des bornes : references/methode.md.
PART_SANS_LECTURE = 0.5     # au-delà de cette part de l'énergie d'écriture, les postes sans lecture chiffrée empêchent la seconde estimation
COEF_ENTREE = ((10_000, 0.7, 8.0), (100_000, 0.7, 15.0))
CACHE_LU = 0.25              # part du coût d'un jeton neuf qu'un jeton relu en cache peut encore demander ; de 0 à cette valeur
HOTES = {"cloud": ("cloud-server", "cloud_server"), "serveur_local": ("local-server", "local_server"),
         "fixe": ("desktop_computer", "desktop_computer"), "portable": ("laptop", "laptop")}


class ErreurScenario(Exception):
    """Scénario incomplet ou incohérent ; le message dit quel champ corriger."""


class Choix(dict):
    """Position de chaque hypothèse, 0 (bas) ou 1 (haut), et liste des hypothèses rencontrées."""

    def __init__(self, positions=(), defaut=0):
        super().__init__(positions)
        self.defaut, self.vues = defaut, {}

    def lire(self, nom: str, bas: float, haut: float) -> float:
        if bas == haut:
            return bas
        self.vues[nom] = (bas, haut)
        return haut if self.get(nom, self.defaut) else bas


def bornes(h, champ: str = "") -> tuple[float, float]:
    """[bas, haut] d'une hypothèse : nombre, {"valeur"} ou {"bas", "haut"}."""
    # Cas courant d'abord : le moteur passe ici des centaines de milliers de fois.
    if type(h) is dict and "valeur" not in h:
        bas, haut = h.get("bas"), h.get("haut")
        if type(bas) in (int, float) and type(haut) in (int, float) and 0 <= bas <= haut < math.inf:
            return float(bas), float(haut)
    if isinstance(h, bool) or h is None:
        raise ErreurScenario(f"« {champ} » : un nombre, une « valeur » ou une plage « bas » et « haut » est attendu.")
    if isinstance(h, (int, float)):
        b = (h, h)
    elif "valeur" in h:
        b = (h["valeur"], h["valeur"])
    elif "bas" in h and "haut" in h:
        b = (h["bas"], h["haut"])
    else:
        raise ErreurScenario(f"« {champ} » : donner « valeur », ou « bas » et « haut ».")
    if not all(isinstance(x, (int, float)) and math.isfinite(x) and x >= 0 for x in b) or b[0] > b[1]:
        raise ErreurScenario(f"« {champ} » : bornes positives attendues, avec bas ≤ haut (reçu {b[0]} et {b[1]}).")
    return float(b[0]), float(b[1])


def extremes(f, defaut=None):
    """Minimum et maximum de f(choix) aux sommets des plages. Exhaustif jusqu'à 11 hypothèses, sinon par montée
    coordonnée par coordonnée depuis plusieurs départs (f est monotone en chaque hypothèse, les autres étant fixées)."""
    noms = {}
    for d in (0, 1):
        c = Choix(defaut=d)
        if f(c) is None:
            return None
        noms.update(c.vues)
    noms = list(noms)
    if len(noms) <= 11:
        v = [f(Choix(zip(noms, p))) for p in itertools.product((0, 1), repeat=len(noms))]
        return [min(v), max(v)]
    resultats = []
    for signe in (1, -1):
        meilleurs = []
        for depart in (0, 1, 2):
            pos = {n: depart if depart < 2 else i % 2 for i, n in enumerate(noms)}
            courant, bouge = signe * f(Choix(pos)), True
            while bouge:
                bouge = False
                for n in noms:
                    essai = {**pos, n: 1 - pos[n]}
                    v = signe * f(Choix(essai))
                    if v < courant - 1e-15 * abs(courant):
                        pos, courant, bouge = essai, v, True
            meilleurs.append(courant)
        resultats.append(signe * min(meilleurs))
    return resultats


class Vue:
    """Le même choix, lu par une étude antérieure : une hypothèse inchangée reste commune aux deux, une hypothèse révisée varie seule."""

    def __init__(self, choix: Choix, communes: dict):
        self.choix, self.communes = choix, communes

    def lire(self, nom: str, bas: float, haut: float) -> float:
        commune = nom.startswith(("modele:", "methode:")) or self.communes.get(nom) == (bas, haut)
        return self.choix.lire(nom if commune else f"avant:{nom}", bas, haut)


def par_requete(bas: float, haut: float, etapes) -> float:
    """Contexte d'une requête moyenne, dans le cas le plus long. Un appel qui lit plus fait aussi plus d'étapes : les bornes basses
    vont ensemble, les hautes aussi. Croiser le plus de jetons avec le moins d'étapes décrirait un appel qui n'existe pas."""
    e = bornes(etapes, "etapes_par_appel")
    return max(bas / e[0], haut / e[1])


class Lecture(dict):
    """Table de facteurs qui retient ce qui a été lu, pour n'archiver que les valeurs utilisées."""

    def __init__(self, *a):
        super().__init__(*a)
        self.lues = set()

    def __getitem__(self, cle):
        self.lues.add(cle)
        return super().__getitem__(cle)

    def utiles(self) -> dict:
        return {k: dict.__getitem__(self, k) for k in sorted(self.lues)}


def cle_appel(p: dict) -> str:
    return "|".join(str(p.get(k) or "") for k in ("fournisseur", "modele", "zone", "pue", "eau_centre", "actifs", "total"))


class Etude:
    def __init__(self, scenario: dict, sources: dict, eco: dict | None = None):
        self.sc, self.src = scenario, sources
        ga = sources["green_algorithms"]
        self.k, self.gpu, self.cpu, self.pue = (Lecture(ga[t]) for t in ("constantes", "gpu", "cpu", "pue"))
        self.eco = eco or {"appels": {}, "mix": {}}
        self.volume = scenario["unite_fonctionnelle"]["volume_annuel"]
        self.alertes: list[str] = []
        self._postes: dict[tuple, tuple] = {}

    # --- Lecture des hypothèses

    def lire(self, p: dict, champ: str, c: Choix, defaut=None):
        h = p.get(champ, defaut)
        if h is None:
            return None
        nom = (h.get("lien") if isinstance(h, dict) else None) or f"{p.get('_base', p['id'])}.{champ}"
        v = c.lire(nom, *bornes(h, nom))
        for n, bas, haut in p.get("_facteurs", {}).get(champ, []):
            v *= c.lire(n, bas, haut)
        return v

    def part(self, p: dict, c: Choix) -> float:
        v = self.lire(p, "part", c, 1)
        for n, bas, haut, complement in p.get("_parts", []):
            q = c.lire(n, bas, haut)
            v *= 1 - q if complement else q
        return v

    def demandes(self, p: dict, c: Choix, volume: float) -> float:
        """Nombre annuel de requêtes du poste."""
        if p.get("appels_par_an") is not None:
            return self.lire(p, "appels_par_an", c) * self.part(p, c)
        return volume * c.lire("volume_annuel", *bornes(self.volume, "volume_annuel")) * self.part(p, c) \
            * self.lire(p, "appels_par_unite", c, 1)

    def facteur(self, zone: str, table: str) -> float:
        if zone == "FRA" and table == "ademe":
            return self.src["base_carbone"]["mix_france"]["valeur"]
        return self.mix(zone)["co2e"]

    def mix(self, zone: str) -> dict:
        if zone not in self.eco["mix"]:
            raise ErreurScenario(f"Zone électrique « {zone} » inconnue : code ISO à trois lettres attendu (FRA, USA, WOR…).")
        return self.eco["mix"][zone]

    def zone(self, p: dict) -> str | None:
        """Zone électrique d'un poste : celle du scénario, ou celle qu'EcoLogits attribue au fournisseur."""
        return self.eco["appels"].get(cle_appel(p), {}).get("zone") if p["type"] == "api" else p.get("zone")

    # --- Calcul d'un poste, en valeurs annuelles

    def poste(self, p: dict, c: Choix, volume=1.0, table="ademe", comparaison=False, une_unite=False) -> dict:
        """Résultat d'un poste pour ce choix. Un poste ne lit que ses propres hypothèses, toujours les mêmes : son résultat est gardé
        par position de celles-ci, et resservi quand seules bougent celles des autres postes."""
        if type(c) is not Choix:
            return self._poste(p, c, volume, table, comparaison, une_unite)
        cle = (id(p), volume, table, comparaison, une_unite)
        connu = self._postes.get(cle)
        if connu is None:
            # `p` est gardé dans la mémoire : tant qu'il y est, aucun autre objet ne prend son identifiant.
            seul = Choix(c, c.defaut)
            r = self._poste(p, seul, volume, table, comparaison, une_unite)
            connu = self._postes[cle] = (p, seul.vues, {tuple([c.get(n, c.defaut) for n in seul.vues]): r})
            c.vues.update(seul.vues)
            return r
        _, vues, resultats = connu
        c.vues.update(vues)
        position = tuple([c.get(n, c.defaut) for n in vues])
        r = resultats.get(position)
        if r is None:
            r = resultats[position] = self._poste(p, c, volume, table, comparaison, une_unite)
        return r

    def _poste(self, p: dict, c: Choix, volume, table, comparaison, une_unite) -> dict:
        vide = dict.fromkeys(IND)
        if p["type"] == "non_estime":
            return {**vide, "outil": None, "raison": p.get("raison", bi("raison non précisée", "reason not given"))}
        if p.get("jetons_sortie") is None and (p["type"] == "api" or p.get("debit")):
            raise ErreurScenario(f"Poste « {p['id']} » : « jetons_sortie » manque. Un hébergement reprend ceux du poste qu'il "
                                 "remplace ; s'il n'en a pas, les écrire sur le poste de l'hébergement.")
        if p["type"] == "api":
            e = self.eco["appels"].get(cle_appel(p)) or {"erreur": bi("non calculé", "not computed")}
            if "erreur" in e:
                return {**vide, "outil": None, "raison": e["erreur"]}
            n, t = self.demandes(p, c, volume), self.lire(p, "jetons_sortie", c)
            large = any(e[x]["energie"][0] != e[x]["energie"][1] for x in ("pente", "fixe"))
            i = int(c.lire(f"modele:{p['fournisseur']}/{p['modele']}", 0, 1)) if large else 1
            etapes = self.lire(p, "etapes_par_appel", c, 1)
            r = {k: n * (etapes * e["fixe"][k][i] + t * e["pente"][k][i]) for k in IND}
            r["co2e_usage"] = r["energie"] * self.facteur(e["zone"], table)
            return {**r, "outil": "EcoLogits", "zone": e["zone"], "fixe": dict.fromkeys(IND, 0.0)}
        return self.calcul(p, c, volume, table, comparaison, une_unite)

    def composant(self, table: Lecture, nom: str, quoi: str) -> dict:
        if nom not in table:
            proches = difflib.get_close_matches(nom, table, 4, 0.4)
            raise ErreurScenario(f"{quoi} « {nom} » absent des données Green Algorithms. Noms proches : "
                                 f"{', '.join(proches) or 'aucun'}. Sinon, donner « puissance_active_w » et « fabrication_kgco2e ».")
        return table[nom]

    def puissance(self, p: dict, c: Choix) -> tuple[float, bool]:
        """Puissance active d'une unité, en W, et si elle est nominale (donc majorante) plutôt que mesurée."""
        if p.get("puissance_active_w") is not None:
            mesuree = isinstance(p["puissance_active_w"], dict) and p["puissance_active_w"].get("qualite") == "mesuree"
            return self.lire(p, "puissance_active_w", c), not mesuree
        w = self.lire(p, "memoire_go", c, 0) * self.k["memoryPower"]
        if p.get("gpu"):
            w += p.get("nb_gpu", 1) * self.composant(self.gpu, p["gpu"], "GPU")["tdp"] * self.lire(p, "usage_gpu", c, 1)
        if p.get("cpu"):
            x = self.composant(self.cpu, p["cpu"], "Processeur")
            w += p.get("coeurs", x["coeurs"]) * x["tdp"] / x["coeurs"] * self.lire(p, "usage_cpu", c, 1)
        if not p.get("gpu") and not p.get("cpu"):
            raise ErreurScenario(f"Poste « {p['id']} » : donner « gpu », « cpu » ou « puissance_active_w ».")
        return w, True

    def fabrication(self, p: dict, c: Choix, comparaison: bool) -> tuple[float, float] | None:
        """Fabrication d'une unité complète : kgCO2e et kgSbe. None si le matériel n'est pas décrit."""
        k = self.k
        if p.get("fabrication_kgco2e") is not None:
            sb = self.lire(p, "fabrication_kgsbe", c)
            return self.lire(p, "fabrication_kgco2e", c), sb
        if not p.get("gpu") and not p.get("cpu"):
            return None
        g = sb = 0.0
        hote = p.get("hote", "cloud")
        x = self.composant(self.cpu, p["cpu"], "Processeur") if p.get("cpu") else None
        coeurs = p.get("coeurs", x["coeurs"]) if x else 0
        if x:
            g += coeurs * (x["die"] / x["coeurs"] * k["cpu_die_impact_gwp"] + k["cpu_base_impact_gwp"] / x["coeurs"])
            sb += coeurs * (x["die"] / x["coeurs"] * k["cpu_die_impact_adp"] + k["cpu_base_impact_adp"] / x["coeurs"])
        n = p.get("nb_gpu", 1) if p.get("gpu") else 0
        if n:
            y = self.composant(self.gpu, p["gpu"], "GPU")
            un = y["die"] * k["gpu_die_impact_gwp"] + k["gpu_base_impact_gwp"] + y["memoire"] * k["ram_die_impact_gwp"] / k["ram_density"]
            if comparaison and "H100" in p["gpu"] and "h100" in self.eco:
                ademe = self.eco["h100"]["co2e"] * 1000
                un = c.lire("methode:fabrication_gpu", min(un, ademe), max(un, ademe))
            g += n * un
            sb += n * (y["die"] * k["gpu_die_impact_adp"] + k["gpu_base_impact_adp"] + y["memoire"] * k["ram_die_impact_adp"] / k["ram_density"])
        barrettes = self.lire(p, "memoire_go", c, 0) / k["ram_default_strip_size"]
        surface = k["ram_default_strip_size"] / k["ram_density"]
        g += barrettes * (surface * k["ram_die_impact_gwp"] + k["ram_base_impact_gwp"])
        sb += barrettes * (surface * k["ram_die_impact_adp"] + k["ram_base_impact_adp"])
        if hote in ("fixe", "portable"):
            base = "desktop_computer" if hote == "fixe" else "laptop"
            g, sb = g + k[f"{base}_base_impact_gwp"], sb + k[f"{base}_base_impact_adp"]
        else:
            serveurs = coeurs / (x["coeurs"] * k["nb_CPU_per_server"]) if x \
                else n / k["nb_GPU_cloud_per_server" if hote == "cloud" else "nb_GPU_local_per_server"]
            for piece in ("motherboard", "assembly", "rack_casing", "PSU"):
                g += serveurs * k[f"{piece}_impact_gwp"]
                sb += serveurs * k[f"{piece}_impact_adp"]
        return g / 1000, sb

    def secondes(self, p: dict, c: Choix) -> float:
        """Durée machine d'une requête quand le poste est décrit par son débit."""
        d = p["debit"]
        s = self.lire(p, "jetons_sortie", c) / c.lire(f"{p['id']}.debit.sortie", *bornes(d["sortie_s"], "debit.sortie_s"))
        if d.get("entree_s"):
            s += self.lire(p, "jetons_entree", c, 0) / c.lire(f"{p['id']}.debit.entree", *bornes(d["entree_s"], "debit.entree_s"))
        return s / c.lire(f"{p['id']}.debit.parallele", *bornes(d.get("parallele", 1), "debit.parallele"))

    def calcul(self, p, c, volume, table, comparaison, une_unite) -> dict:
        """Énergie = PUE × (P active × h actives + P veille × (h allumées − h actives)). Sans veille : Green Algorithms."""
        k, hote = self.k, p.get("hote", "cloud")
        if hote not in HOTES:
            raise ErreurScenario(f"Poste « {p['id']} » : hote « {hote} » inconnu ({', '.join(HOTES)}).")
        if p.get("debit"):
            actives = self.demandes(p, c, volume) * self.secondes(p, c) / 3600
            for n, bas, haut in p.get("_facteurs", {}).get("heures_actives", []):
                actives *= c.lire(n, bas, haut)
        elif p.get("heures_actives") is not None:
            actives = self.lire(p, "heures_actives", c) * (volume if p.get("suit_volume") else 1)
        else:
            raise ErreurScenario(f"Poste « {p['id']} » : donner « heures_actives » (par an) ou « debit ».")
        allumees = self.lire(p, "heures_allumees", c)
        if allumees is not None and allumees > 8784:
            raise ErreurScenario(f"Poste « {p['id']} » : heures_allumees se compte par unité et par an (8 784 au plus).")
        capacite = allumees or HEURES_AN
        unites = 1 if une_unite else max(1, math.ceil(actives / capacite - 1e-9))
        w, nominale = self.puissance(p, c)
        ecart = c.lire("methode:puissance_nominale", 1 / ECART_NOMINAL, 1) if comparaison and nominale else 1
        pue = self.lire(p, "pue", c, self.pue_defaut(p, hote))
        veille = 0.0
        if p.get("deja_allume") or allumees is not None:
            if p.get("puissance_veille_w") is None:
                raise ErreurScenario(f"Poste « {p['id']} » : « puissance_veille_w » est nécessaire dès que la machine est "
                                     "allumée hors calcul. La mesurer ; repères dans references/scenario.md.")
            veille = self.lire(p, "puissance_veille_w", c)
        # La veille est relevée, la puissance active peut être nominale : c'est la seconde qui cède si elles se contredisent.
        marginale = pue * max(w * ecart - veille, 0) * actives / 1000
        fixe = 0.0 if p.get("deja_allume") or allumees is None else pue * veille * unites * allumees / 1000
        energie, zone = marginale + fixe, p.get("zone")
        if not zone:
            raise ErreurScenario(f"Poste « {p['id']} » : donner la « zone » électrique (FRA, USA…).")
        m, f = self.mix(zone), self.facteur(zone, table)
        parts = {ind: (marginale * x, fixe * x) for ind, x in
                 (("energie", 1), ("co2e_usage", f), ("eau", m["eau"]), ("metaux_usage", m["metaux"]))}
        parts |= self.affecter(p, c, hote, actives, unites, comparaison)
        return {**{i: None if parts[i] is None else sum(parts[i]) for i in IND}, "outil": "Green Algorithms", "zone": zone,
                "fixe": {i: None if parts[i] is None else parts[i][1] for i in IND}, "heures_actives": actives,
                "unites": unites, "puissance_w": w, "pue": pue, "nominale": nominale, "capacite": capacite}

    def affecter(self, p, c, hote, actives, unites, comparaison) -> dict:
        """Part annuelle de la fabrication, (variable, fixe), selon la règle d'affectation."""
        if p.get("_deja_emise"):
            return dict.fromkeys(("co2e_fab", "metaux_fab"), (0, 0))
        fab = self.fabrication(p, c, comparaison)
        if fab is None:
            return {"co2e_fab": None, "metaux_fab": None}
        regle = p.get("affectation", "partage")
        annees, actives_vie = self.k[f"lifespan_{HOTES[hote][0]}"], self.k[f"active_lifespan_{HOTES[hote][1]}"]
        if p.get("duree_vie_ans") is not None:
            v = self.lire(p, "duree_vie_ans", c)
            actives_vie, annees = actives_vie * v / annees, v
        if regle in ("achete", "dedie"):
            t = (0, unites / annees)
        elif regle in ("partage", "existant"):
            # Une machine allumée pour ce seul usage est réservée : ses heures d'attente comptent aussi. Les heures de calcul se
            # rapportent à la vie active, les heures réservées à la vie calendaire : réservée toute l'année, elle vaut « dedie ».
            reservees = 0 if p.get("deja_allume") else unites * (self.lire(p, "heures_allumees", c) or 0)
            x = max(actives / actives_vie, reservees / (annees * HEURES_AN))
            t = (x if regle == "partage" else c.lire(f"{p['id']}.affectation", 0, 1) * x, 0)
        else:
            raise ErreurScenario(f"Poste « {p['id']} » : affectation « {regle} » inconnue (partage, dedie, achete, existant).")
        return {i: None if v is None else (v * t[0], v * t[1]) for i, v in zip(("co2e_fab", "metaux_fab"), fab)}

    def pue_defaut(self, p, hote):
        if hote in ("fixe", "portable"):
            return 1
        if hote == "serveur_local":
            return {"bas": self.pue["Unknown"], "haut": max(2.1, self.pue["Unknown"])}
        return self.pue[p["cloud"]] if p.get("cloud") in self.pue else self.pue["Unknown"]

    # --- États : la liste des postes après des leviers

    def etat_initial(self) -> list[dict]:
        return copy.deepcopy(self.sc["postes"])

    def appliquer(self, etat: list[dict], levier: dict) -> list[dict]:
        e, etat = levier["effet"], copy.deepcopy(etat)
        cibles = levier["poste"] if isinstance(levier["poste"], list) else [levier["poste"]]
        if not any(p.get("_base", p["id"]) in cibles for p in etat):
            raise ErreurScenario(f"Levier « {levier['id']} » : poste {cibles} introuvable, ou déjà retiré par un autre levier.")
        if e["type"] == "hebergement":
            return self.heberger(etat, self.hebergement(e["id"]))
        sortie = []
        for p in etat:
            if p.get("_base", p["id"]) not in cibles:
                sortie.append(p)
            elif e["type"] == "facteur":
                b = bornes(e, f"{levier['id']}.effet")
                p.setdefault("_facteurs", {}).setdefault(e["champ"], []).append((f"levier:{levier['id']}", *b))
                sortie.append(p)
            elif e["type"] == "fixer":
                p[e["champ"]] = e["valeur"]
                sortie.append(p)
            elif e["type"] in ("modele", "zone"):
                sortie.append({**p, **{x: v for x, v in e.items() if x != "type"}})
            elif e["type"] == "aiguillage":
                q = (f"levier:{levier['id']}", *bornes(e["renvoi"], f"{levier['id']}.renvoi"))
                petit = {**copy.deepcopy(p), "id": p["id"] + ":petit", "_base": p.get("_base", p["id"]),
                         "libelle": f"{p.get('libelle', p['id'])} (modèle léger)", **{x: v for x, v in e["vers"].items()}}
                grand = {**copy.deepcopy(p), "id": p["id"] + ":grand", "_base": p.get("_base", p["id"]),
                         "libelle": f"{p.get('libelle', p['id'])} (cas renvoyés)"}
                grand.setdefault("_parts", []).append((*q, False))
                if e.get("mode", "cascade") == "routeur":
                    petit.setdefault("_parts", []).append((*q, True))
                sortie += [petit, grand] + ([{**e["routeur"], "id": p["id"] + ":routeur"}] if e.get("routeur") else [])
            elif e["type"] != "retirer":
                raise ErreurScenario(f"Levier « {levier['id']} » : effet « {e['type']} » inconnu.")
        return sortie

    def hebergement(self, id_: str) -> dict:
        h = next((h for h in self.sc.get("hebergements", []) if h["id"] == id_), None)
        if h is None:
            raise ErreurScenario(f"Hébergement « {id_} » absent de « hebergements ».")
        return h

    def heberger(self, etat: list[dict], h: dict) -> list[dict]:
        """Remplace les postes visés ; les nouveaux héritent des jetons, des appels et des leviers du poste d'origine."""
        vises = [p for p in etat if p.get("_base", p["id"]) in h["remplace"]]
        if not vises:
            raise ErreurScenario(f"Hébergement « {h['id']} » : aucun poste à remplacer parmi {h['remplace']}.")
        gardes = [p for p in etat if p not in vises]
        nouveaux = []
        for q in h["postes"]:
            origine = next((p for p in vises if p.get("_base", p["id"]) == q.get("herite", h["remplace"][0])), vises[0])
            commun = {x: copy.deepcopy(origine[x]) for x in ("jetons_sortie", *CONTEXTE,
                                                              "etapes_par_appel", "appels_par_unite", "appels_par_an", "_facteurs") if x in origine}
            nouveaux.append({**commun, **copy.deepcopy(q), "id": f"{h['id']}:{q['id']}", "_base": origine.get("_base", origine["id"]),
                             "_hebergement": h["id"]})
        return gardes + nouveaux

    # --- Agrégats

    def total(self, etat, ind, c, **k):
        s = 0.0
        for p in etat:
            v = self.poste(p, c, **k)[ind]
            if v is None:
                return None
            s += v
        return s

    def zones(self, etat) -> set:
        return {(p.get("_base", p["id"]), self.poste(p, Choix()).get("zone")) for p in etat}

    def outils(self, etat) -> set:
        return {(p.get("_base", p["id"]), self.poste(p, Choix())["outil"]) for p in etat if p["type"] != "non_estime"}

    def bilan(self, etat, volume=1.0) -> dict:
        postes, manquants = [], []
        for p in etat:
            r = self.poste(p, Choix(), volume)
            ligne = {"id": p["id"], "libelle": p.get("libelle", p["id"]), "outil": r["outil"], "zone": r.get("zone"),
                     **{i: extremes(lambda c: self.poste(p, c, volume)[i]) for i in IND}}
            if r["outil"] is None:
                ligne["raison"] = r["raison"]
                manquants.append(ligne["libelle"])
            elif p["type"] == "calcul":
                ligne["detail"] = {x: extremes(lambda c: self.poste(p, c, volume)[x])
                                   for x in ("heures_actives", "unites", "puissance_w", "pue")} | {"puissance_nominale": r["nominale"]}
            postes.append(ligne)
        estimes = [p for p, l in zip(etat, postes) if l["outil"]]
        cumul = {i: extremes(lambda c: self.total(estimes, i, c, volume=volume)) for i in ADDITIONNABLES} if estimes else {}
        n = bornes(self.volume)
        sous_totaux = {}
        for o in ("EcoLogits", "Green Algorithms"):
            ceux = [p for p, l in zip(etat, postes) if l["outil"] == o]
            if ceux:
                sous_totaux[o] = {i: extremes(lambda c: self.total(ceux, i, c, volume=volume)) for i in IND if i not in ADDITIONNABLES}
        par_unite = {i: extremes(lambda c: self.total(estimes, i, c, volume=volume) / (volume * c.lire("volume_annuel", *n)))
                     for i in ADDITIONNABLES} if estimes and n[0] else {}
        return {"postes": postes, "manquants": manquants, "total": None if manquants or not cumul else cumul, "hors_manquants": cumul,
                "sous_totaux": sous_totaux, "par_unite": par_unite}

    def cadre(self, avant, apres) -> dict:
        """Règles communes à deux états comparés : écart de méthode si l'outil change, une seule source de facteurs si le pays change."""
        restants = {p.get("_base", p["id"]) for p in apres}
        autre_outil = {b for b, _ in self.outils(avant) ^ self.outils(apres)} & restants
        autre_zone = {b for b, _ in self.zones(avant) ^ self.zones(apres)} & restants
        return {"comparaison": bool(autre_outil), "table": "ecologits" if autre_zone else "ademe"}

    def gains(self, avant, apres, leviers) -> dict:
        """Gain relatif à hypothèses communes, et sa solidité, indicateur par indicateur."""
        avant = [p for p in avant if self.poste(p, Choix())["outil"]]
        manque = [p["id"] for p in apres if self.poste(p, Choix())["outil"] is None and p["type"] != "non_estime"]
        apres = [p for p in apres if self.poste(p, Choix())["outil"]]
        k = self.cadre(avant, apres)
        autre_outil = k["comparaison"]
        naturel = all(l.get("nature", "cible") in SOLIDES for l in leviers)
        # Changer pour ou depuis un modèle de taille supposée : le gain repose sur cette supposition.
        modeles = lambda e: {(p["fournisseur"], p.get("modele")): self.eco["appels"][cle_appel(p)] for p in e if p["type"] == "api"}
        m0, m1 = modeles(avant), modeles(apres)
        naturel = naturel and not any("model-arch-not-released" in (m0.get(x) or m1[x])["avertissements"] for x in m0.keys() ^ m1.keys() if m1.keys() - m0.keys())
        # Un nouveau modèle peut lire plus cher que l'ancien, et EcoLogits ne compte pas la lecture : le signe doit tenir avec elle.
        nouveaux = [p for p in apres if p["type"] == "api" and p.get("jetons_entree") is not None and (p["fournisseur"], p.get("modele")) not in m0]

        def lecture_renverse(i, sans):
            if not nouveaux or i not in ADDITIONNABLES:
                return False
            avec = [[p for p in e if p.get("jetons_entree") is not None] for e in (avant, apres)]
            lue = lambda e, c: self.lecture(e, c, i == "energie", k["table"])
            if any(lue(e, Choix(defaut=j)) is None for e in avec for j in (0, 1)):
                taille = lambda p: self.eco["appels"][cle_appel(p)]["actifs"]
                return any(taille(p)[1] > taille(q)[0] for p in nouveaux for q in avant
                           if q["type"] == "api" and q.get("_base", q["id"]) == p.get("_base", p["id"]))
            a, b = (lambda c: self.total(avant, i, c, **k) + lue(avec[0], c)), (lambda c: self.total(apres, i, c, **k) + lue(avec[1], c))
            if sans[0] > 0:
                return extremes(lambda c: a(c) - b(c))[0] <= 0
            x, y = extremes(a), extremes(b)
            return not (y[0] < x[0] and y[1] < x[1])
        sortie = {"facteurs": k["table"], "indicateurs": {}}
        if manque:
            return {**sortie, "impossible": bi(f"Poste non estimé après le levier : {', '.join(manque)}.",
                                               f"Item not estimated after the lever: {', '.join(manque)}.")}
        for i in IND:
            s0, s1 = (extremes(lambda c: self.total(e, i, c, **k)) for e in (avant, apres))
            if autre_outil and i not in ADDITIONNABLES or s0 is None or s1 is None or not s0[1]:
                sortie["indicateurs"][i] = {"gain": None, "solidite": "non comparable", "avant": s0, "apres": s1}
                continue

            def gain(c):
                a, b = self.total(avant, i, c, **k), self.total(apres, i, c, **k)
                return 1 - b / a if a else 0.0
            g = extremes(gain)
            if abs(g[0]) < 1e-9 and abs(g[1]) < 1e-9:
                solidite, g = "sans effet", [0.0, 0.0]
            elif g[0] >= SEUIL_ROBUSTE and naturel:
                solidite = "robuste"
            elif g[0] > 0 or (s1[0] < s0[0] and s1[1] < s0[1]):
                solidite = "probable"
            elif g[1] <= 0 or (s1[0] > s0[0] and s1[1] > s0[1]):
                solidite = "degrade"
            else:
                solidite = "incertain"
            if solidite in ("robuste", "probable") and lecture_renverse(i, g):
                solidite = "incertain"
            sortie["indicateurs"][i] = {"gain": g, "solidite": solidite, "avant": s0, "apres": s1}
        etats = {i: v["solidite"] for i, v in sortie["indicateurs"].items()}
        sortie["transfert_impact"] = [i for i, s in etats.items() if s == "degrade"] \
            if any(s in ("robuste", "probable") for s in etats.values()) else []
        if sortie["transfert_impact"]:
            for v in sortie["indicateurs"].values():
                if v["solidite"] == "robuste":
                    v["solidite"] = "probable"
        return sortie

    def annulation(self, avant, apres, ind, table) -> list:
        """Hausse de volume qui efface le gain, à hypothèses communes. None : la consommation ne suit pas le volume."""
        avant, apres = ([p for p in e if self.poste(p, Choix())["outil"]] for e in (avant, apres))

        def hausse(c):
            a, b, double = (self.total(e, ind, c, volume=v, table=table) for e, v in ((avant, 1.0), (apres, 1.0), (apres, 2.0)))
            return (a - b) / (double - b) if double - b > 1e-12 * a else math.inf
        return [None if math.isinf(x) else x for x in extremes(hausse)]

    # --- Jetons d'entrée : exploratoire, hors de tout total

    def relus(self, p: dict, c: Choix, t: float) -> float:
        """Jetons d'entrée relus en cache par requête : « part_cache », ou « jetons_cache »."""
        part = self.lire(p, "part_cache", c)
        return min(t, t * part if part is not None else self.lire(p, "jetons_cache", c, 0))

    def neufs(self, p: dict, c: Choix) -> float:
        """Jetons d'entrée annuels hors cache : un compte exact, quand l'énergie ne se chiffre pas."""
        t = self.lire(p, "jetons_entree", c)
        return self.demandes(p, c, 1.0) * (t - self.relus(p, c, t))

    def entree(self, p: dict, c: Choix, volume=1.0, commun=None) -> float | None:
        """Énergie annuelle possible des jetons d'entrée, en kWh. None si le contexte dépasse le domaine de la dérivation."""
        e = self.eco["appels"].get(cle_appel(p), {})
        t = self.lire(p, "jetons_entree", c)
        if t is None or "erreur" in e or not e:
            return None
        requete = t
        if p.get("etapes_par_appel") is not None:
            # Le journal cumule les étapes d'un agent ; le coefficient, lui, dépend du contexte d'une seule requête.
            requete = par_requete(*(self.lire(p, "jetons_entree", Choix(defaut=j)) for j in (0, 1)), p["etapes_par_appel"])
        coef = next(((b, h) for seuil, b, h in COEF_ENTREE if requete <= seuil), None)
        if coef is None:
            return None
        base = p.get("_base", p["id"])
        j, relus = c.lire(commun or f"{base}.entree", 0, 1), self.relus(p, c, t)
        lus = t - relus * (1 - c.lire("methode:cache" if commun else f"{base}.cache_lu", 0, CACHE_LU)) if relus else t
        # Pour comparer deux modèles : coefficient commun, mais tailles indépendantes, les mêmes que pour la sortie.
        i = int(c.lire(f"modele:{p['fournisseur']}/{p.get('modele')}", 0, 1)) if commun else int(j)
        return self.demandes(p, c, volume) * e["pue"][i] * lus * e["actifs"][i] * coef[int(j)] / 3.6e9

    def lecture(self, etat, c: Choix, energie: bool, table: str, sauf=()) -> float | None:
        """Entrée possible de tous les appels d'API d'un état, au même coefficient : kWh, ou kgCO2e. None hors du domaine."""
        s = 0.0
        for p in etat:
            if p["type"] == "api" and p.get("_base", p["id"]) not in sauf:
                x = self.entree(p, c, commun="methode:entree")
                if x is None:
                    return None
                s += x * (1 if energie else self.facteur(self.poste(p, c)["zone"], table))
        return s

    def exploratoire(self, leviers) -> list[dict]:
        sortie = []
        for p in self.sc["postes"]:
            if p["type"] != "api" or not self.poste(p, Choix())["outil"]:
                continue
            if p.get("jetons_entree") is None:
                sortie.append({"poste": p["id"], "statut": "st_absent"})
                continue
            t, s = bornes(p["jetons_entree"]), bornes(p["jetons_sortie"])
            ligne = {"poste": p["id"], "ratio_entree_sortie": [t[0] / s[1], t[1] / s[0]] if s[0] else None,
                     "jetons": extremes(lambda c: self.neufs(p, c)), "energie": extremes(lambda c: self.entree(p, c)), "sortie": extremes(lambda c: self.poste(p, c)["energie"])}
            ligne["statut"] = "st_borne" if ligne["energie"] else "st_hors"
            for l in leviers:
                if p["id"] in (l["poste"] if isinstance(l["poste"], list) else [l["poste"]]):
                    q = self.appliquer([p], l)[0]
                    ligne.setdefault("leviers", []).append({
                        "id": l["id"], "jetons": extremes(lambda c: self.neufs(q, c)), "energie": extremes(lambda c: self.entree(q, c)) if ligne["energie"] else None,
                        "gain_jetons": extremes(lambda c: 1 - self.neufs(q, c) / self.neufs(p, c) if self.neufs(p, c) else 0.0)})
            sortie.append(ligne)
        return sortie

    def jetons_scenarios(self) -> list[dict]:
        """Jetons d'entrée hors cache, par scénario cumulé, tous leviers compris : appels évités, cache et contexte."""
        etat = self.etat_initial()
        if not any(p["type"] == "api" and p.get("jetons_entree") is not None for p in etat):
            return []

        def somme(e, c):
            return sum(self.neufs(p, c) for p in e if p.get("jetons_entree") is not None)
        sortie = [{"id": "S0", "jetons": extremes(lambda c: somme(etat, c)), "gain": None}]
        courant = etat
        for nom in SCENARIOS:
            ajoutes = [l for l in self.sc.get("leviers", []) if l["scenario"] == nom]
            for l in ajoutes:
                courant = self.appliquer(courant, l)
            if ajoutes:
                sortie.append({"id": nom, "jetons": extremes(lambda c: somme(courant, c)),
                               "gain": extremes(lambda c: 1 - somme(courant, c) / somme(etat, c) if somme(etat, c) else 0.0)})
        return sortie

    def avec_lecture(self, leviers: list | None = None) -> dict | None:
        """Seconde estimation, jetons d'entrée compris, au même coefficient pour tous les appels. À côté des totaux, jamais dedans.
        Tous les leviers y comptent, y compris ceux qui n'agissent que sur l'entrée ou le cache."""
        s0, leviers = self.etat_initial(), self.sc.get("leviers", []) if leviers is None else leviers
        estimes = lambda e: [p for p in e if self.poste(p, Choix())["outil"]]
        if not any(p["type"] == "api" for p in estimes(s0)):
            return None

        # Un poste dont la lecture ne se chiffre pas n'en prive pas toute l'application : il est mis de côté et nommé, tant qu'il ne
        # fait pas l'essentiel des jetons écrits.
        base = lambda p: p.get("_base", p["id"])
        def muet(p):
            return "st_absent" if p.get("jetons_entree") is None else "st_hors" if any(self.entree(p, Choix(defaut=j)) is None for j in (0, 1)) else None
        api0 = [p for p in estimes(s0) if p["type"] == "api"]
        ecartes = {base(p): m for p in api0 if (m := muet(p))}
        energie = lambda e, j: sum(self.poste(p, Choix(defaut=j))["energie"] for p in e)
        if any(energie([p for p in api0 if base(p) in ecartes], j) > PART_SANS_LECTURE * energie(api0, j) for j in (0, 1)):
            ecartes = {}

        def statut(e):
            api = [p for p in estimes(e) if p["type"] == "api" and base(p) not in ecartes]
            raisons = {base(p): m for p in api if (m := muet(p))}
            return ("st_borne" if not raisons else "st_hors" if "st_hors" in raisons.values() else "st_absent"), raisons

        def valeur(e, i, c, table="ademe", **k):
            return self.total(e, i, c, table=table, **k) + self.lecture(e, c, i == "energie", table, ecartes)

        def gains(apres):
            if statut(s0)[1] or statut(apres)[1] or len(estimes(apres)) < len([p for p in apres if p["type"] != "non_estime"]):
                return None
            a, b = estimes(s0), estimes(apres)
            # Un levier sur un poste mis de côté : son effet sur la lecture n'est pas connu.
            if [p for p in a if base(p) in ecartes] != [p for p in b if base(p) in ecartes]:
                return None
            k = self.cadre(a, b)
            return {i: extremes(lambda c: 1 - valeur(b, i, c, **k) / x if (x := valeur(a, i, c, **k)) else 0.0) for i in ADDITIONNABLES}

        def ligne(nom, e):
            st, _ = statut(e)
            return {"id": nom, "statut": st, "gains": gains(e) if nom != "S0" else None,
                    "total": {i: extremes(lambda c: valeur(estimes(e), i, c)) for i in ADDITIONNABLES} if st == "st_borne" else None}
        scenarios, courant = [ligne("S0", s0)], s0
        for nom in SCENARIOS:
            ajoutes = [l for l in leviers if l["scenario"] == nom]
            for l in ajoutes:
                courant = self.appliquer(courant, l)
            if ajoutes:
                scenarios.append(ligne(nom, courant))
        st, raisons = statut(s0)
        return {"statut": st, "postes": list(raisons), "raisons": raisons, "ecartes": ecartes, "partiel": len(estimes(s0)) < len(s0), "scenarios": scenarios,
                "leviers": [{"id": l["id"], "gains": gains(self.appliquer(s0, l))} for l in leviers]}

    # --- Où exécuter : cloud ou local

    def comparer_hebergements(self, etat, nom: str) -> list[dict]:
        sortie = []
        for h in self.sc.get("hebergements", []):
            ligne = {"id": h["id"], "libelle": h.get("libelle", h["id"]), "etat": nom, "ecart_qualite": h.get("ecart_qualite")}
            if not h.get("faisable", True):
                sortie.append({**ligne, "verdict": "infaisable", "raison": h.get("raison", bi("raison non précisée", "reason not given"))})
                continue
            avant = [p for p in etat if p.get("_base", p["id"]) in h["remplace"]]
            apres = self.heberger(avant, h)
            # Une machine déjà là est déjà fabriquée : sa fabrication ne départage pas les choix à venir. « achete » désigne une
            # machine déjà payée dans la solution actuelle, mais un achat à faire dans l'alternative.
            def sans_passe(postes, regles):
                emis = [p for p in postes if p["type"] == "calcul" and p.get("affectation") in regles and not p.get("a_renouveler")]
                return ([{**p, "_deja_emise": True} if p in emis else p for p in postes],
                        extremes(lambda c: self.total(emis, "co2e_fab", c)) if emis else None)
            avant, ligne["fabrication_deja_emise"] = sans_passe(avant, ("achete", "existant"))
            apres, ligne["fabrication_deja_emise_alternative"] = sans_passe(apres, ("existant",))
            table = "ecologits" if self.zones(avant) != self.zones(apres) else "ademe"
            memes = {o for _, o in self.outils(avant)} == {o for _, o in self.outils(apres)}
            k = {"comparaison": not memes, "table": table}

            def groupe(e, i, c, **o):
                a = self.total(e, i, c, **k, **o)
                if i == "energie" or a is None:
                    return a
                b = self.total(e, "co2e_fab", c, **k, **o)
                return None if b is None else a + b
            entrees = [extremes(lambda c: self.entree(p, c)) if p["type"] == "api" else [0.0, 0.0] for p in avant]
            inconnue = any(x is None for x in entrees)
            entrees_alt = [extremes(lambda c: self.entree(p, c)) if p["type"] == "api" else [0.0, 0.0] for p in apres]
            inconnue_alt = any(x is None for x in entrees_alt)
            verdicts = {}
            for i, cle in (("energie", "energie"), ("co2e_usage", "co2e")):
                a, b = (extremes(lambda c: groupe(e, i, c)) for e in (avant, apres))
                if a is None or b is None:
                    verdicts[cle] = {"actuel": a, "alternatif": b, "verdict": "non conclu"}
                    continue
                if memes:
                    v, plafond, plafond_alt = self.departager(avant, apres, lambda e, c: groupe(e, i, c), i == "energie", table), a[1], b[1]
                else:
                    f = 1 if i == "energie" else max(self.facteur(self.poste(p, Choix()).get("zone"), table) for p in avant)
                    plafond = None if inconnue else a[1] + f * sum(x[1] for x in entrees)
                    f_alt = 1 if i == "energie" else max(self.facteur(self.poste(p, Choix()).get("zone"), table) for p in apres)
                    plafond_alt = None if inconnue_alt else b[1] + f_alt * sum(x[1] for x in entrees_alt)
                    v = "alternatif" if plafond_alt is not None and plafond_alt < a[0] else "actuel" if plafond is not None and plafond < b[0] else "non concluant"
                verdicts[cle] = {"actuel": a, "actuel_avec_entree_haut": plafond, "alternatif": b,
                                 "alternatif_avec_entree_haut": plafond_alt, "verdict": v}
            # Un indicateur à égalité ne contredit pas l'autre.
            issus = {v["verdict"] for v in verdicts.values()}
            issus = issus - {"égal"} or issus
            entier = self.heberger(etat, h)
            ligne["application"] = {i: extremes(lambda c: self.total(entier, i, c, table=table)) for i in ADDITIONNABLES}
            ligne.update(indicateurs=verdicts, facteurs=table, verdict=issus.pop() if len(issus) == 1 else "non concluant",
                         meme_methode=memes, metaux=[extremes(lambda c: self.total(e, "metaux_fab", c, **k)) for e in (avant, apres)],
                         eau=[extremes(lambda c: self.total(e, "eau", c, **k)) for e in (avant, apres)])
            if all(p["type"] == "calcul" and p.get("debit") for p in apres) and len(apres) == 1 and verdicts["energie"]["actuel"]:
                ligne["bascule"] = self.bascule(avant, apres[0], k, inconnue, entrees)
            sortie.append(ligne)
        return sortie

    def departager(self, avant, apres, valeur, energie: bool, table: str) -> str:
        """Deux solutions calculées par les mêmes outils. EcoLogits ignore l'entrée des deux côtés : le signe doit tenir sans elle,
        puis avec elle, au même coefficient bas puis haut des deux côtés."""
        ecarts = [extremes(lambda c: valeur(avant, c) - valeur(apres, c))]
        api = [[p for p in e if p["type"] == "api"] for e in (avant, apres)]
        # Même modèle et mêmes jetons : l'entrée suit la même proportion que la sortie, elle ne change pas le signe.
        profil = lambda e: sorted(json.dumps([p.get(x) for x in ("fournisseur", "modele", "actifs", *CONTEXTE, "jetons_sortie", "appels_par_unite",
                                                                 "etapes_par_appel", "appels_par_an", "part", "_facteurs", "_parts")], sort_keys=True, default=str) for p in e)
        if any(api) and profil(api[0]) != profil(api[1]):
            lue = lambda e, c: self.lecture(e, c, energie, table)
            if any(lue(e, Choix(defaut=j)) is None for e in api for j in (0, 1)):
                return "non concluant"
            ecarts.append(extremes(lambda c: valeur(avant, c) - valeur(apres, c) + lue(api[0], c) - lue(api[1], c)))
        seuil = 1e-9 * max(abs(x) for x in extremes(lambda c: valeur(avant, c)))
        if all(abs(x) <= seuil for d in ecarts for x in d):
            return "égal"
        return "alternatif" if all(d[0] > seuil for d in ecarts) else "actuel" if all(d[1] < -seuil for d in ecarts) else "non concluant"

    def bascule(self, avant, local, k, inconnue, entrees) -> dict:
        """Volume annuel à partir duquel l'alternative devient préférable : D* = F / (a − b)."""
        sortie = {}
        n = bornes(self.volume, "volume_annuel")

        def capacite(c):
            r = self.poste(local, c, une_unite=True, **k)
            return r["capacite"] * c.lire("volume_annuel", *n) / r["heures_actives"] if r["heures_actives"] else math.inf
        dmax = extremes(capacite)
        for cle, inds in (("energie", ("energie",)), ("co2e", ("co2e_usage", "co2e_fab"))):
            def a(c):
                return sum(self.total(avant, i, c, **k) for i in inds) / c.lire("volume_annuel", *n)

            def morceaux(c):
                r = self.poste(local, c, une_unite=True, **k)
                if any(r[i] is None for i in inds):
                    return None
                fixe = sum(r["fixe"][i] for i in inds)
                return (sum(r[i] for i in inds) - fixe) / c.lire("volume_annuel", *n), fixe
            if morceaux(Choix()) is None:
                sortie[cle] = {"cas": "fabrication non estimée"}
                continue
            ra, rb, rf = extremes(a), extremes(lambda c: morceaux(c)[0]), extremes(lambda c: morceaux(c)[1])
            if not inconnue:
                f = 1 if cle == "energie" else max(self.facteur(self.poste(p, Choix()).get("zone"), k["table"]) for p in avant)
                ra[1] += f * sum(x[1] for x in entrees) / n[0]
            s = {"actuel_par_unite": ra, "marginal_par_unite": rb, "fixe_annuel": rf, "capacite_unite": dmax}
            if ra[1] <= rb[0]:
                s["cas"] = "jamais"
            elif rf[1] == 0:
                s["cas"] = "volume sans effet"
                if cle == "co2e":
                    kwh = extremes(lambda c: self.poste(local, c, une_unite=True, **k)["energie"] / c.lire("volume_annuel", *n))
                    # Une veille au niveau de la puissance de calcul ne laisse aucune énergie marginale : pas de facteur d'équilibre.
                    if kwh[0]:
                        s["facteur_equilibre"] = [ra[0] / kwh[1], ra[1] / kwh[0]]
            else:
                s["seuil"] = [rf[0] / (ra[1] - rb[0]), rf[1] / (ra[0] - rb[1]) if ra[0] > rb[1] else None]
                s["cas"] = "pas avec une unité" if s["seuil"][0] > dmax[1] else "seuil" if s["seuil"][1] and s["seuil"][1] <= dmax[0] \
                    else "pas de seuil garanti"
            sortie[cle] = s
        return sortie

    # --- Hypothèses et sensibilité

    def sensibilite(self, etat) -> list[dict]:
        """Effet de chaque hypothèse ramenée à sa borne basse, les autres restant à leur borne haute."""
        etat = [p for p in etat if self.poste(p, Choix())["outil"]]
        if not etat:
            return []
        haut = Choix(defaut=1)
        ref = {i: self.total(etat, i, haut) for i in ADDITIONNABLES}
        lignes = [{"hypothese": nom, "bas": b, "haut": h,
                   **{i: self.total(etat, i, Choix({nom: 0}, 1)) / ref[i] - 1 if ref[i] else 0.0 for i in ADDITIONNABLES}}
                  for nom, (b, h) in haut.vues.items()]
        return sorted(lignes, key=lambda l: min(l["co2e_usage"], l["energie"]))

    def influentes(self, etat) -> list[str]:
        """Noms des données de l'utilisateur, de la plus à la moins influente sur l'énergie, lecture comprise quand elle se chiffre.
        Le poids vient de la largeur de la plage ; un nombre sans plage n'y est pas. Les tailles de modèles n'en sont pas : personne ne peut les corriger."""
        etat = [p for p in etat if self.poste(p, Choix())["outil"]]
        lisibles = [p for p in etat if p["type"] == "api" and self.entree(p, Choix(defaut=1)) is not None]
        f = lambda c: self.total(etat, "energie", c) + self.lecture(lisibles, c, True, "ademe")
        haut = Choix(defaut=1)
        ref = f(haut)
        poids = {n: 1 - f(Choix({n: 0}, 1)) / ref for n in haut.vues if not n.startswith(("modele:", "methode:"))} if ref else {}
        return [n for n, x in sorted(poids.items(), key=lambda y: -abs(y[1])) if abs(x) >= 0.01]

    def hypotheses(self) -> list[dict]:
        lignes = []

        def ajouter(nom, h):
            if isinstance(h, (int, float)) and not isinstance(h, bool):
                h = {"valeur": h}
            if isinstance(h, dict) and ("valeur" in h or "bas" in h):
                b = bornes(h, nom)
                lignes.append({"nom": nom, "bas": b[0], "haut": b[1], "unite": h.get("unite", ""), "qualite": h.get("qualite", "non renseignée"),
                               "source": h.get("source", ""), "date": h.get("date", "")})
        ajouter("volume_annuel", self.volume)
        groupes = [(p["id"], p) for p in self.sc["postes"]]
        groupes += [(f"{h['id']}:{p['id']}", p) for h in self.sc.get("hebergements", []) for p in h.get("postes", [])]
        for nom, p in groupes:
            for champ, h in p.items():
                if champ == "debit":
                    for x, v in h.items():
                        ajouter(f"{nom}.debit.{x}", v)
                elif champ not in ("nb_gpu", "coeurs"):
                    ajouter(f"{nom}.{champ}", h)
        return lignes


# --- Mise en forme de l'étude

CHAMPS_POSTE = {"id", "type", "libelle", "raison", "fournisseur", "modele", "actifs", "total", "pue", "eau_centre", "zone", "appels_par_unite",
                "appels_par_an", "etapes_par_appel", "part", "jetons_sortie", "jetons_entree", "jetons_cache", "part_cache", "hote", "cloud", "cpu", "coeurs", "gpu",
                "nb_gpu", "memoire_go", "usage_cpu", "usage_gpu", "puissance_active_w", "puissance_veille_w", "heures_actives", "heures_allumees",
                "suit_volume", "debit", "affectation", "a_renouveler", "deja_allume", "duree_vie_ans", "fabrication_kgco2e", "fabrication_kgsbe",
                "note", "source", "date"}


def alertes_saisie(sc: dict, eco: dict) -> list[dict]:
    """Ce que le calcul ignorerait en silence : champ mal nommé, cache plus grand que l'entrée, appel qu'EcoLogits ne sait pas estimer."""
    sortie = []

    def inconnu(nom, champ):
        proche = (difflib.get_close_matches(champ, CHAMPS_POSTE, 1, 0.7) or [None])[0]
        sortie.append(bi(f"{nom} : champ « {champ} » inconnu, ignoré par le calcul." + (f" Sans doute « {proche} »." if proche else ""),
                         f"{nom}: unknown field “{champ}”, ignored by the calculation." + (f" Probably “{proche}”." if proche else "")))
    for l in sc.get("leviers", []):
        if l["effet"]["type"] in ("facteur", "fixer") and l["effet"]["champ"] not in CHAMPS_POSTE:
            inconnu(l["id"], l["effet"]["champ"])
    for p in sc["postes"] + [q for h in sc.get("hebergements", []) for q in h.get("postes", [])]:
        nom = p.get("libelle", p["id"])
        for champ in sorted(k for k in set(p) - CHAMPS_POSTE if not k.startswith("_")):
            inconnu(nom, champ)
        if p.get("jetons_cache") is not None and p.get("jetons_entree") is not None \
                and bornes(p["jetons_cache"], "jetons_cache")[0] > bornes(p["jetons_entree"], "jetons_entree")[1]:
            sortie.append(bi(f"{nom} : plus de jetons relus en cache que de jetons lus. « jetons_entree » doit comprendre le cache.",
                             f"{nom}: more tokens reread from cache than tokens read. \"jetons_entree\" must include the cache."))
        if p["type"] == "api" and p.get("jetons_entree") is not None:
            lus = par_requete(*bornes(p["jetons_entree"], "jetons_entree"), p.get("etapes_par_appel") or 1)
            if lus > COEF_ENTREE[-1][0]:
                sortie.append(bi(f"{nom} : jusqu'à {f'{lus:,.0f}'.replace(',', ' ')} jetons lus par requête, l'énergie de lecture ne sera pas chiffrée. Si ce nombre cumule les étapes d'un agent, donner « etapes_par_appel ».",
                                 f"{nom}: up to {lus:,.0f} tokens read per request, so reading energy will not be estimated. If this adds up the steps of an agent, give \"etapes_par_appel\"."))
        x = eco["appels"].get(cle_appel(p), {}) if p["type"] == "api" else {}
        if "erreur" in x:
            e = x["erreur"] if isinstance(x["erreur"], dict) else bi(x["erreur"], x["erreur"])
            sortie.append(bi(f"{nom} : non estimé. {e['fr']}", f"{nom}: not estimated. {e['en']}"))
    return sortie


def valider(sc: dict) -> None:
    for champ, forme, dit in (("application", dict, "un objet avec « nom »"), ("unite_fonctionnelle", dict, "un objet avec « volume_annuel »"),
                              ("postes", list, "une liste de postes")):
        if not sc.get(champ):
            raise ErreurScenario(f"Champ « {champ} » absent ou vide.")
        if not isinstance(sc[champ], forme):
            raise ErreurScenario(f"Champ « {champ} » : {dit} est attendu.")
    if not sc["application"].get("nom"):
        raise ErreurScenario("« application » : le champ « nom » est attendu.")
    if not isinstance((sc.get("commentaires") or {}).get("actions") or {}, dict):
        raise ErreurScenario("« commentaires.actions » : un objet est attendu, avec une entrée par identifiant de levier.")
    for h in sc.get("hebergements", []):
        if not h.get("id"):
            raise ErreurScenario("Hébergement sans « id ».")
        if h.get("faisable", True) and not (isinstance(h.get("remplace"), list) and h["remplace"] and h.get("postes")):
            raise ErreurScenario(f"Hébergement « {h['id']} » : « remplace » (liste d'identifiants de postes) et « postes » attendus.")
    if bornes(sc["unite_fonctionnelle"].get("volume_annuel"), "volume_annuel")[0] <= 0:
        raise ErreurScenario("« volume_annuel » : un volume positif est attendu.")
    vus = set()
    for p in sc["postes"] + [q for h in sc.get("hebergements", []) for q in h.get("postes", [])]:
        if not p.get("id"):
            raise ErreurScenario(f"Poste sans « id » : « {p.get('libelle') or p.get('type') or '?'} ».")
        if p.get("etapes_par_appel") is not None and bornes(p["etapes_par_appel"], f"{p['id']}.etapes_par_appel")[0] < 1:
            raise ErreurScenario(f"Poste « {p['id']} » : « etapes_par_appel » vaut au moins 1.")
        for champ, debit in (p.get("debit") or {}).items():
            if bornes(debit, f"{p['id']}.debit.{champ}")[0] <= 0:
                raise ErreurScenario(f"Poste « {p['id']} » : « debit.{champ} » doit être supérieur à zéro.")
        if p.get("type") not in ("api", "calcul", "non_estime"):
            raise ErreurScenario(f"Poste « {p.get('id')} » : type attendu « api », « calcul » ou « non_estime ».")
        if p["type"] == "api" and not (p.get("fournisseur") and (p.get("modele") or p.get("actifs"))):
            raise ErreurScenario(f"Poste « {p['id']} » : « fournisseur » et « modele » attendus.")
        if p.get("zone") and not re.fullmatch("[A-Z]{3}", str(p["zone"])):
            raise ErreurScenario(f"Poste « {p['id']} » : zone « {p['zone']} » inconnue. Un code de pays à trois lettres est attendu : FRA pour la "
                                 "France, DEU pour l'Allemagne, USA pour les États-Unis, WOR pour la moyenne mondiale.")
    for p in sc["postes"]:
        if p["id"] in vus:
            raise ErreurScenario(f"Identifiant de poste en double : « {p['id']} ».")
        vus.add(p["id"])
        if p["type"] == "api" and p.get("jetons_sortie") is None:
            raise ErreurScenario(f"Poste « {p['id']} » : « jetons_sortie » attendu (raisonnement compris).")
    for l in sc.get("leviers", []):
        if l.get("scenario") not in SCENARIOS or not l.get("effet") or not l.get("poste"):
            raise ErreurScenario(f"Levier « {l.get('id')} » : « scenario » (S1, S2 ou S3), « poste » et « effet » attendus.")
        if not l.get("id") or not isinstance(l["effet"], dict) or not l["effet"].get("type"):
            raise ErreurScenario(f"Levier « {l.get('id')} » : « id » et « effet.type » attendus.")
        if l["effet"]["type"] in ("facteur", "fixer") and not l["effet"].get("champ"):
            raise ErreurScenario(f"Levier « {l['id']} » : « effet.champ » attendu, le champ du poste que ce levier modifie.")
        if l.get("effort") not in (None, "faible", "moyen", "fort"):
            raise ErreurScenario(f"Levier « {l['id']} » : effort « {l['effort']} » inconnu (faible, moyen ou fort).")


def alerte_validation(sc: dict) -> dict | None:
    accord = sc.get("validation")
    if not accord:
        return bi("Données d'entrée non validées par l'utilisateur : les lui présenter avec entrees.py.",
                  "Input data not validated by the user: show it to them with entrees.py.")
    if accord.get("signature") != signature(sc):
        return bi("Données d'entrée modifiées depuis l'accord de l'utilisateur : lui présenter les changements avec entrees.py.",
                  "Input data changed since the user's approval: show them the changes with entrees.py.")
    return None


PAYS_COMPARES = ("SWE", "FRA", "CAN", "GBR", "DEU", "USA", "CHN", "WOR")     # éventail de mix électriques, moyenne mondiale comprise


def demande_ecologits(sc: dict) -> dict:
    """Tous les appels et toutes les zones dont l'étude aura besoin, leviers compris."""
    appels, zones = {}, set()
    candidats = sc["postes"] + [p for h in sc.get("hebergements", []) for p in h.get("postes", [])]
    for l in sc.get("leviers", []):
        e, cibles = l["effet"], l["poste"] if isinstance(l["poste"], list) else [l["poste"]]
        change = {k: v for k, v in e.items() if k != "type"} if e["type"] in ("modele", "zone") else e.get("vers")
        # Un levier s'applique au poste d'origine et à ce que les leviers précédents en ont fait.
        if change:
            candidats = candidats + [{**p, **change, "_de": p.get("_de", p["id"])} for p in candidats
                                     if p["type"] == "api" and p.get("_de", p["id"]) in cibles]
        if e.get("routeur"):
            candidats.append(e["routeur"])
        if e["type"] == "fixer" and e["champ"] == "zone":
            zones.add(e["valeur"])
    for p in candidats:
        if p.get("zone"):
            zones.add(p["zone"])
        if p["type"] == "api":
            appels[cle_appel(p)] = {k: p[k] for k in ("fournisseur", "modele", "zone") if p.get(k)} | {
                k: list(p[k]) if isinstance(p[k], (list, tuple)) else list(bornes(p[k], k)) for k in ("pue", "eau_centre", "actifs", "total") if p.get(k)}
    zones |= {l["effet"]["zone"] for l in sc.get("leviers", []) if l["effet"].get("zone")}
    return {"zones": sorted(zones | set(PAYS_COMPARES)), "appels": [{"cle": k, **v} for k, v in appels.items()]}


def est_exploratoire(l: dict, sc: dict) -> bool:
    """EcoLogits ne compte ni les jetons d'entrée ni le cache : un tel levier, sur un appel d'API, reste hors des totaux."""
    api = {p["id"] for p in sc["postes"] if p["type"] == "api"}
    cibles = l["poste"] if isinstance(l["poste"], list) else [l["poste"]]
    return l["effet"].get("champ") in CONTEXTE and set(cibles) <= api


def confirmer(gains: dict, lecture: dict | None) -> None:
    """Rapproche un gain de sa seconde estimation : il n'est « robuste » que s'il garde 10 % une fois la lecture comptée."""
    for i, g in (lecture or {}).items():
        x = gains.get("indicateurs", {}).get(i)
        if x and x["gain"]:
            x["gain_avec_lecture"] = g
            if x["solidite"] == "robuste" and g[0] < SEUIL_ROBUSTE:
                x["solidite"] = "probable"


def etudier(sc: dict, src: dict, eco: dict, ancien: dict | None = None) -> dict:
    valider(sc)
    e = Etude(sc, src, eco)
    s0 = e.etat_initial()
    leviers = [l for l in sc.get("leviers", []) if not est_exploratoire(l, sc)]
    seuls = []
    for l in leviers:
        seuls.append({**{k: l.get(k) for k in ("id", "titre", "scenario", "poste", "effort", "risque_qualite", "verification", "catalogue",
                                               "source", "reference")}, "nature": l.get("nature", "cible"),
                      **e.gains(s0, e.appliquer(s0, l), [l])})
    lue = e.avec_lecture()
    memes = lue if len(leviers) == len(sc.get("leviers", [])) else e.avec_lecture(leviers)     # les scénarios chiffrés, avec leurs seuls leviers
    for x, y in ((x, y) for x in seuls for y in (memes or {}).get("leviers", []) if x["id"] == y["id"]):
        confirmer(x, y["gains"])
    volumes = sc.get("volumes", [1, 1.5, 3])
    etats, scenarios, courant, cumules, cascade = {"S0": s0}, [], s0, [], []
    b0 = e.bilan(s0)
    scenarios.append({"id": "S0", "leviers": [], "bilan": b0, "volumes": {str(v): e.bilan(s0, v)["hors_manquants"] for v in volumes}})
    for nom in SCENARIOS:
        ajoutes = [l for l in leviers if l["scenario"] == nom]
        for l in ajoutes:
            courant = e.appliquer(courant, l)
            cumules.append(l)
            cascade.append({"levier": l["id"], "scenario": nom, **e.bilan(courant)["hors_manquants"]})
        if not ajoutes:
            continue
        etats[nom] = courant
        g = e.gains(s0, courant, cumules)
        confirmer(g, next((x["gains"] for x in (memes or {}).get("scenarios", []) if x["id"] == nom), None))
        seuil = {i: e.annulation(s0, courant, i, g["facteurs"]) for i, v in g["indicateurs"].items()
                 if i in ADDITIONNABLES and v["gain"] and v["gain"][0] > 0}
        scenarios.append({"id": nom, "leviers": [l["id"] for l in cumules], "bilan": e.bilan(courant), "gains": g,
                          "seuil_annulation": seuil,
                          "volumes": {str(v): e.bilan(courant, v)["hors_manquants"] for v in volumes}})
    reco = recommander(seuls, scenarios, leviers)
    reco["leviers_en_jetons"] = [l["id"] for l in sc.get("leviers", []) if est_exploratoire(l, sc)]
    # L'hébergement se compare à usage égal : dernier état retenu avant tout changement d'hébergement.
    ref = "S0"
    for s in scenarios[1:]:
        if any(l["effet"]["type"] == "hebergement" for l in leviers if l["id"] in s["leviers"]):
            break
        if reco.get("scenario") and s["id"] <= reco["scenario"]:
            ref = s["id"]
    heb = e.comparer_hebergements(s0, "S0") + (e.comparer_hebergements(etats[ref], ref) if ref != "S0" else [])
    facteurs = []
    etudes = [p for x in etats.values() for p in x]
    for h in sc.get("hebergements", []):
        etudes += h.get("postes", []) if h.get("faisable", True) else []
    for z in sorted({e.zone(p) for p in etudes} - {None}):
        mix = src["base_carbone"]["mix_france"]
        ademe = mix["valeur"] if z == "FRA" else src["base_carbone"]["etranger"].get(z)
        facteurs.append({"zone": z, "retenu": e.facteur(z, "ademe"), "source": "ADEME, Base Carbone" if z == "FRA" else "EcoLogits (Our World in Data)",
                         "ecologits": e.mix(z)["co2e"], "ademe": ademe,
                         **({"annee": mix["annee"]} if z == "FRA" else {}),
                         **({"estimation": x} if z == "FRA" and (x := src["base_carbone"].get("estimation")) else {})})
    # Même énergie, autre électricité : une seule source de facteurs pour tous les pays, France comprise.
    energie = b0["hors_manquants"].get("energie")
    zones = {*PAYS_COMPARES, *(e.zone(p) for p in s0)} & set(eco["mix"]) if energie else ()
    pays = sorted(({"zone": z, "facteur": eco["mix"][z]["co2e"], "co2e_usage": [x * eco["mix"][z]["co2e"] for x in energie],
                    "actuelle": any(e.zone(p) == z for p in s0)} for z in zones), key=lambda x: x["facteur"])
    hyp = e.hypotheses()
    alertes = [bi(f"{h['nom']} : hypothèse sans source ni qualité.", f"{h['nom']}: assumption with no source or quality.") for h in hyp if h["qualite"] == "non renseignée"]
    for p in {p["id"]: p for p in etudes if p["type"] == "calcul" and p.get("gpu") and not p.get("cpu")
              and p.get("puissance_active_w") is None and not p.get("deja_allume")}.values():
        alertes.append(bi(f"{p.get('libelle', p['id'])} : GPU décrit sans son serveur. Ajouter « cpu », « coeurs » et « memoire_go », ou une puissance mesurée ; sinon l'énergie est sous-estimée.",
                          f"{p.get('libelle', p['id'])}: GPU described without its host server. Add \"cpu\", \"coeurs\" and \"memoire_go\", or a measured power; otherwise energy is underestimated."))
    suivi = suivre(e, ancien) if ancien else None
    return {**({"suivi": suivi} if suivi else {}), "existant": b0, "scenarios": scenarios, "leviers": seuls, "cascade": cascade, "recommandation": reco, "hebergements": heb,
            "exploratoire": e.exploratoire([l for l in sc.get("leviers", []) if est_exploratoire(l, sc)]),
            "jetons_scenarios": e.jetons_scenarios(), "avec_lecture": lue, "sensibilite": e.sensibilite(s0), "facteurs_electricite": facteurs, "pays": pays, "hypotheses": hyp, "alertes": alertes,
            "facteurs_utilises": {"constantes": e.k.utiles(), "gpu": e.gpu.utiles(), "cpu": e.cpu.utiles(), "pue": e.pue.utiles()}}


# --- Suivi entre deux études

def reunir(a: dict, b: dict) -> dict:
    """Une seule demande à EcoLogits pour deux scénarios."""
    return {"zones": sorted({*a["zones"], *b["zones"]}), "appels": list({x["cle"]: x for x in a["appels"] + b["appels"]}.values())}


def suivre(e: Etude, ancien: dict) -> dict:
    """Sépare, entre une étude publiée et la nouvelle, l'effet des sources mises à jour et l'effet de l'usage.

    Sources : l'ancien scénario, calculé avec ses valeurs archivées puis avec celles du jour.
    Usage : l'ancien et le nouveau scénario, calculés tous deux avec les valeurs du jour."""
    sc0, archive = ancien["scenario"], ancien["archive"]
    e00, e01 = Etude(sc0, archive["sources"], archive["ecologits"]), Etude(sc0, e.src, e.eco)
    e01.k, e01.gpu, e01.cpu, e01.pue = e.k, e.gpu, e.cpu, e.pue            # mêmes tables, pour n'archiver qu'une fois ce qui est lu
    avant, apres, alertes = e00.etat_initial(), e.etat_initial(), []
    estimes = lambda x, etat: [p for p in etat if x.poste(p, Choix())["outil"]]
    trous = lambda x, etat: {p["id"] for p in etat} - {p["id"] for p in estimes(x, etat)}
    nom = lambda etat, ids: [p.get("libelle", p["id"]) for p in etat if p["id"] in ids]
    ids0, ids1 = {p["id"] for p in avant}, {p["id"] for p in apres}

    def effet(f0, f1):
        """Écart relatif de f1 à f0 ; il n'a un sens que si son signe tient dans toutes les hypothèses."""
        v = extremes(lambda c: (f1(c) / x - 1) if (x := f0(c)) else 0.0)
        if v is None:
            return None
        sens = "stable" if max(map(abs, v)) < 1e-6 else "hausse" if v[0] > 0 else "baisse" if v[1] < 0 else "indetermine"
        return {"ecart": v, "sens": sens}

    publie = ancien["existant"]["hors_manquants"]
    recalcul = e00.bilan(avant)["hors_manquants"]
    if set(publie) != set(recalcul) or any(abs(x - y) > 1e-6 * max(abs(y), 1e-12) for i in publie for x, y in zip(publie[i], recalcul[i])):
        alertes.append(bi("Le moteur a changé depuis l'ancien résultat : ses propres valeurs archivées ne redonnent plus ses chiffres. "
                          "Une part de l'écart vient de la méthode.",
                          "The engine has changed since the earlier result: its own archived values no longer give its figures. "
                          "Part of the difference comes from the method."))
    a0, a1, b1 = estimes(e00, avant), estimes(e01, avant), estimes(e, apres)
    sources = usage = volume = par_unite = lue = None
    if sc0["application"]["nom"] != e.sc["application"]["nom"]:
        alertes.append(bi(f"Les deux études ne portent pas le même nom d'application (« {sc0['application']['nom']} » avant) : vérifier qu'il s'agit du même service.",
                          f"The two studies do not carry the same application name (“{sc0['application']['nom']}” before): check that they cover the same service."))
    if trous(e00, avant) == trous(e01, avant):
        sources = {i: effet(lambda c: e00.total(a0, i, c), lambda c: e01.total(a1, i, c)) for i in ADDITIONNABLES} if a0 else None
    else:
        alertes.append(bi("Un poste de l'ancienne étude n'est plus calculable avec les sources du jour : effet des sources non donné.",
                          "An item of the earlier study can no longer be computed with today's sources: effect of sources not given."))
    if trous(e01, avant) != trous(e, apres):
        alertes.append(bi("Les postes non estimés ne sont pas les mêmes dans les deux études : effet de l'usage non donné.",
                          "The items not estimated differ between the two studies: effect of usage not given."))
    elif a1 and b1:
        k, communes = e.cadre(a1, b1), {}
        for d in (0, 1):
            c = Choix(defaut=d)
            for i in ADDITIONNABLES:
                e.total(b1, i, c, **k)
            e.lecture(b1, c, True, k["table"])
            c.lire("volume_annuel", *bornes(e.volume, "volume_annuel"))
            communes |= c.vues
        n0, n1 = (lambda c: Vue(c, communes).lire("volume_annuel", *bornes(e01.volume))), (lambda c: c.lire("volume_annuel", *bornes(e.volume)))
        t0, t1 = (lambda i, c: e01.total(a1, i, Vue(c, communes), **k)), (lambda i, c: e.total(b1, i, c, **k))
        usage = {i: effet(lambda c: t0(i, c), lambda c: t1(i, c)) for i in ADDITIONNABLES}
        meme_unite = sc0["unite_fonctionnelle"].get("demande") == e.sc["unite_fonctionnelle"].get("demande")
        if meme_unite:
            volume = effet(n0, n1)
            par_unite = {i: effet(lambda c: t0(i, c) / n0(c), lambda c: t1(i, c) / n1(c)) for i in ADDITIONNABLES}
        # Moins de texte écrit ne prouve pas une baisse si l'application lit davantage : le sens doit tenir lecture comprise.
        if any(p["type"] == "api" for p in a1 + b1):
            l0 = lambda i, c: e01.lecture(a1, Vue(c, communes), i == "energie", k["table"])
            l1 = lambda i, c: e.lecture(b1, c, i == "energie", k["table"])
            if any(f("energie", Choix(defaut=d)) is None for f in (l0, l1) for d in (0, 1)):
                if any(x["sens"] != "stable" for x in usage.values()):
                    alertes.append(bi("L'effet de l'usage ne compte que les jetons écrits : les jetons lus manquent, ou dépassent 100 000 par requête, dans l'une des études.",
                                      "The effect of usage only counts tokens written: tokens read are missing, or exceed 100,000 per request, in one of the studies."))
            else:
                u0, u1 = (lambda i, c: t0(i, c) + l0(i, c)), (lambda i, c: t1(i, c) + l1(i, c))
                lue = {i: effet(lambda c: u0(i, c), lambda c: u1(i, c)) for i in ADDITIONNABLES}
                unite_lue = {i: effet(lambda c: u0(i, c) / n0(c), lambda c: u1(i, c) / n1(c)) for i in ADDITIONNABLES} if meme_unite else {}
                contredits = [x for x, y in [(usage[i], lue[i]) for i in ADDITIONNABLES] + [(par_unite[i], unite_lue[i]) for i in unite_lue]
                              if x["sens"] != y["sens"] and x["sens"] != "indetermine"]
                for x in contredits:
                    x["sens"] = "indetermine"
                if contredits:
                    alertes.append(bi("Le sens de l'évolution ne tient plus une fois les jetons lus comptés : ne pas annoncer de baisse ni de hausse.",
                                      "The direction of change no longer holds once tokens read are counted: do not announce a decrease or an increase."))
        if not meme_unite:
            alertes.append(bi("L'unité a changé entre les deux études : volume et empreinte par demande ne se comparent pas.",
                              "The unit has changed between the two studies: volume and footprint per request cannot be compared."))
    # Une estimation remplacée par une mesure change le chiffre sans que l'application ait changé.
    h0, h1 = ({h["nom"]: h for h in x.hypotheses()} for x in (e01, e))
    revisees = [n for n in h0 if n in h1 and h0[n]["qualite"] != h1[n]["qualite"] and (h0[n]["bas"], h0[n]["haut"]) != (h1[n]["bas"], h1[n]["haut"])]
    if revisees and usage:
        alertes.append(bi(f"Mieux connues qu'avant, ou connues autrement : {', '.join(revisees)}. Une part de l'effet peut venir de cette correction, et non d'un changement d'usage.",
                          f"Known better than before, or differently: {', '.join(revisees)}. Part of the effect may come from this correction, not from a change in usage."))
    return {"origine": {"genere_le": ancien["genere_le"], "ecologits": archive["sources"]["ecologits"]["version"],
                        "green_algorithms": archive["sources"]["green_algorithms"].get("version"), "mix_france": archive["sources"]["base_carbone"]["mix_france"]},
            "totaux": {"publie": publie, "recalcule": e01.bilan(avant)["hors_manquants"], "actuel": e.bilan(apres)["hors_manquants"]},
            "effet_sources": sources, "effet_usage": usage, "effet_usage_avec_lecture": lue, "effet_volume": volume, "effet_par_unite": par_unite,
            "hypotheses_revisees": revisees,
            "postes_ajoutes": nom(apres, ids1 - ids0), "postes_retires": nom(avant, ids0 - ids1), "alertes": alertes}


def recommander(seuls: list[dict], scenarios: list[dict], leviers: list[dict]) -> dict:
    """Premier levier et scénario conseillés, fondés sur les seuls gains robustes ou probables ; sinon la mesure à faire."""
    ordre, efforts = {"robuste": 0, "probable": 1}, {"faible": 0, "moyen": 1, "fort": 2}

    def rang(l):
        i = l["indicateurs"].get("co2e_usage", {})
        # À solidité et effort égaux, le gain le plus sûr : celui du cas défavorable, jetons lus compris quand ils se chiffrent.
        return ordre.get(i.get("solidite")), efforts.get(l.get("effort"), 1), -min((i.get("gain") or [0])[0], (i.get("gain_avec_lecture") or i.get("gain") or [0])[0])
    bons = [l for l in seuls if rang(l)[0] is not None and "impossible" not in l and not l["transfert_impact"]]
    if not bons:
        transferts = any(rang(l)[0] is not None and "impossible" not in l for l in seuls)
        return {"statut": "non concluante",
                "motif": bi("les gains robustes ou probables augmentent tous un autre impact (voir le plan d'action)",
                            "every robust or likely gain raises another impact (see the action plan)") if transferts
                else bi("aucun gain robuste ou probable", "no robust or likely gain"),
                "mesure": bi("Mesurer dans les journaux les jetons de sortie, les jetons d'entrée et le nombre d'appels par demande.",
                             "Measure output tokens, input tokens and calls per request in the logs.")}
    premier = min(bons, key=rang)
    retenus = [s for s in scenarios[1:] if "impossible" not in s["gains"]
               and s["gains"]["indicateurs"]["co2e_usage"]["solidite"] in ordre and not s["gains"]["transfert_impact"]]
    # À gain voisin (moins de 10 points sur les deux bornes), le scénario le plus simple suffit.
    gain = lambda s: s["gains"]["indicateurs"]["co2e_usage"]["gain"]
    while len(retenus) > 1 and all(a - b < SEUIL_ROBUSTE for a, b in zip(gain(retenus[-1]), gain(retenus[-2]))):
        retenus.pop()
    natures = {l["id"]: l.get("nature", "cible") for l in leviers}
    actifs = retenus[-1]["leviers"] if retenus else []
    cibles = [i for i in actifs if natures[i] not in SOLIDES]
    transferts = [l["id"] for l in seuls if l["id"] in actifs and l.get("transfert_impact")]
    return {"statut": "tranchée", "premier_levier": premier["id"], "scenario": retenus[-1]["id"] if retenus else None,
            "solidite": premier["indicateurs"]["co2e_usage"]["solidite"], "leviers_a_verifier": cibles,
            "leviers_avec_transfert": transferts}


# --- Versions, et passage par EcoLogits

def interroger(demande: dict, version: str, hors_ligne: bool = False) -> dict:
    uv = shutil.which("uv")
    if uv is None:
        raise ErreurScenario("`uv` est introuvable : l'installer (https://docs.astral.sh/uv/) puis relancer.")
    commande = [uv, "run", "--quiet", "--no-project", "--python", ">=3.11", "--with", f"ecologits=={version}"] \
        + (["--offline"] if hors_ligne else []) + ["python", str(ICI / "appels_ecologits.py")]
    r = subprocess.run(commande, input=json.dumps(demande), capture_output=True, text=True, encoding="utf-8",
                       env={**os.environ, "PYTHONUTF8": "1"}, timeout=240)
    if r.returncode:
        raise RuntimeError((r.stderr.strip().splitlines() or ["erreur inconnue"])[-1])
    return json.loads(r.stdout)


def ecart_versions(eco: dict, valide: dict) -> float:
    """Plus grand écart relatif d'énergie, pour 500 jetons de sortie, entre deux versions d'EcoLogits."""
    ecarts = [0.0]
    for cle, a in eco["appels"].items():
        b = valide["appels"].get(cle, {})
        if "erreur" in a or "erreur" in b or not b:
            continue
        for j in (0, 1):
            x, y = (v["fixe"]["energie"][j] + 500 * v["pente"]["energie"][j] for v in (a, b))
            ecarts.append(abs(x / y - 1) if y else 0.0)
    return max(ecarts)


def ecart_tables(a: dict, b: dict) -> float:
    ecarts = [0.0]
    for table in ("constantes", "pue"):
        for k in a[table]:
            x, y = a[table][k], b[table].get(k)
            ecarts.append(abs(x / y - 1) if y else 0.0 if x == y else 1.0)
    for table in ("gpu", "cpu"):
        for k, v in a[table].items():
            for champ, x in v.items():
                y = b[table].get(k, {}).get(champ)
                ecarts.append(abs(x / y - 1) if x and y else 0.0 if x == y else 1.0)
    return max(ecarts)


def controler(demande: dict, src: dict, ref: dict, hors_ligne=False, interroge=interroger, lire_ga=None) -> tuple[dict, dict, list[str]]:
    """EcoLogits dans sa dernière version, comparé à la version validée ; retour à celle-ci si la nouvelle casse le calcul."""
    seuil, alertes = ref["seuil_rupture_pc"] / 100, []
    derniere, validee = src["ecologits"]["version"], ref["ecologits"]
    controle = {"ecologits": {"utilisee": derniere, "validee": validee, "ecart": 0.0}}
    if derniere == validee:
        eco = interroge(demande, derniere, hors_ligne)
    else:
        valide = None
        try:
            valide = interroge(demande, validee, hors_ligne)
        except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as x:
            alertes.append(bi(f"EcoLogits {validee}, version validée, n'a pas pu être relancé ({x}) : écart inconnu.",
                              f"EcoLogits {validee}, the validated version, could not be run ({x}): difference unknown."))
            controle["ecologits"]["ecart"] = None
        try:
            eco = interroge(demande, derniere, hors_ligne)
            if valide:
                controle["ecologits"]["ecart"] = ecart_versions(eco, valide)
        except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as x:
            if valide is None:
                raise
            eco, controle["ecologits"] = valide, {"utilisee": validee, "validee": validee, "derniere": derniere, "ecart": 0.0}
            alertes.append(bi(f"EcoLogits {derniere} ne donne pas de résultat exploitable ({x}) : version validée {validee} utilisée.",
                              f"EcoLogits {derniere} gives no usable result ({x}): validated version {validee} used."))
    ga = src["green_algorithms"]
    controle["green_algorithms"] = {"utilisee": f"{ga['version']} ({ga['commit'][:7]})", "ecart": 0.0,
                                    "validee": f"{ref['green_algorithms']['version']} ({ref['green_algorithms']['commit'][:7]})"}
    if ga["commit"] != ref["green_algorithms"]["commit"]:
        try:
            ancien = (lire_ga or (lambda x: module_sources.lire_green_algorithms(module_sources.lire_reseau, x)[0]))(ref["green_algorithms"]["commit"])
            controle["green_algorithms"]["ecart"] = ecart_tables(ga, ancien)
        except (OSError, KeyError, module_sources.ErreurSource):
            controle["green_algorithms"]["ecart"] = None
            alertes.append(bi("Données Green Algorithms plus récentes que la version validée : écart non calculé.",
                              "Green Algorithms data newer than the validated version: difference not computed."))
    bc = src["base_carbone"]
    controle["base_carbone"] = {"utilisee": f"mix {bc['mix_france']['annee']}, {bc['version']}",
                                "validee": f"mix {ref['base_carbone']['annee']}, {ref['base_carbone']['version']}",
                                "ecart": abs(bc["mix_france"]["valeur"] / ref["base_carbone"]["mix_france"] - 1)}
    for nom, x in controle.items():
        x["rupture"] = x["ecart"] is not None and x["ecart"] > seuil
        if x["rupture"]:
            pc, titre = ref["seuil_rupture_pc"], {"ecologits": "EcoLogits", "green_algorithms": "Green Algorithms"}.get(nom, "Base Carbone")
            alertes.append(bi(f"Rupture de série : {titre} s'écarte de plus de {pc} % de la version validée. Recalculer les anciens "
                              "rapports avant de les comparer à celui-ci.",
                              f"Series break: {titre} differs by more than {pc}% from the validated version. Recompute earlier "
                              "reports before comparing them with this one."))
    return eco, controle, alertes


def main() -> int:
    sorties_utf8()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("scenario", type=Path, nargs="?", help="scénario JSON")
    p.add_argument("--rejouer", type=Path, metavar="RESULTAT.json", help="recalcule un ancien résultat avec ses valeurs archivées")
    p.add_argument("--depuis", type=Path, metavar="RESULTAT.json", help="résultat d'une étude antérieure, pour mesurer l'évolution")
    p.add_argument("--sortie", type=Path, help="fichier de résultat (par défaut : sortie standard)")
    p.add_argument("--base-carbone", type=Path, metavar="EXPORT.csv", help="export officiel de la Base Carbone")
    p.add_argument("--hors-ligne", action="store_true", help="dernier cache des sources, sans réseau")
    a = p.parse_args()
    if bool(a.scenario) == bool(a.rejouer):
        p.error("donner un scénario, ou --rejouer un résultat")
    if a.depuis and a.rejouer:
        p.error("--depuis accompagne un scénario ; un résultat rejoué garde déjà son suivi")
    try:
        if a.rejouer:
            ancien = lire_json(a.rejouer)
            sc, archive = ancien["scenario"], ancien["archive"]
            src, eco, controle, alertes = archive["sources"], archive["ecologits"], ancien["versions"], ancien["avertissements_sources"]
            depuis = archive.get("depuis")
        else:
            sc = lire_json(a.scenario)
            valider(sc)
            depuis = lire_json(a.depuis) if a.depuis else None
            if depuis:
                if "archive" not in depuis or "scenario" not in depuis:
                    raise ErreurScenario("--depuis attend la sortie d'estimer.py (--sortie resultat.json), pas un scénario.")
                # Le strict nécessaire pour refaire le suivi : l'ancienne archive, sans son propre passé.
                depuis = {k: depuis[k] for k in ("genere_le", "scenario")} | {"existant": {"hors_manquants": depuis["existant"]["hors_manquants"]},
                          "archive": {k: depuis["archive"][k] for k in ("sources", "ecologits")}}
            src = module_sources.mettre_a_jour(hors_ligne=a.hors_ligne, base_carbone=a.base_carbone)
            ref = json.loads(REFERENCES.read_text(encoding="utf-8"))
            demande = demande_ecologits(sc)
            eco, controle, alertes = controler(reunir(demande, demande_ecologits(depuis["scenario"])) if depuis else demande, src, ref, a.hors_ligne)
            alertes = src["avertissements"] + alertes
        etude = etudier(sc, src, eco, depuis)
        etude["alertes"] = alertes_saisie(sc, eco) + etude["alertes"]
        if not a.rejouer and (alerte := alerte_validation(sc)):
            etude["alertes"].insert(0, alerte)
    except (ErreurScenario, module_sources.ErreurSource, RuntimeError, OSError, json.JSONDecodeError, UnicodeDecodeError, subprocess.TimeoutExpired) as x:
        print(f"Erreur : {dire(x)}", file=sys.stderr)
        return 1
    utiles = etude.pop("facteurs_utilises")
    ga = {k: src["green_algorithms"].get(k) for k in ("version", "commit", "date")} | utiles
    resultat = {"format": 1, "genere_le": datetime.now(timezone.utc).isoformat(timespec="seconds"), "rejeu": bool(a.rejouer),
                "scenario": sc, **etude, "versions": controle, "avertissements_sources": alertes,
                "attributions": module_sources.ATTRIBUTIONS,
                "registre": json.loads(REFERENCES.read_text(encoding="utf-8"))["registre"],
                "archive": {"sources": {"lu_le": src["lu_le"], "ecologits": src["ecologits"], "green_algorithms": ga,
                                        "base_carbone": src["base_carbone"]}, "ecologits": eco, **({"depuis": depuis} if depuis else {})}}
    texte = json.dumps(resultat, ensure_ascii=False, indent=1)
    if a.sortie:
        ecrire(a.sortie, texte + "\n")
        t = resultat["existant"]["total"] or {}
        print(json.dumps({"resultat": str(a.sortie), "total": t or None, "manquants": resultat["existant"]["manquants"],
                          "recommandation": resultat["recommandation"], "avertissements": alertes + resultat["alertes"]},
                         ensure_ascii=False, indent=1))
    else:
        print(texte)
    return 0


if __name__ == "__main__":
    sys.exit(main())
