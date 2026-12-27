# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
# SPDX-License-Identifier: EUPL-1.2
# Auteur : Pascal Hoguet
"""Liste toutes les données d'entrée d'un scénario, pour que l'utilisateur les valide avant le calcul.

Exemples :
  uv run scripts/entrees.py empreinte/scenario.json                              tableau numéroté, en Markdown
  uv run scripts/entrees.py empreinte/scenario.json --valide-par "Prénom Nom"    inscrit l'accord reçu dans le scénario

L'accord porte sur les données telles qu'elles sont à ce moment-là : si l'une change ensuite, estimer.py le signale.
Un champ que ce script ne connaît pas est affiché sous son nom brut, jamais ignoré.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

from estimer import REFERENCES, ErreurScenario, Etude, bornes, cle_appel, demande_ecologits, interroger, signature, valider
from sources import ErreurSource, bi, dire, lire_json, mettre_a_jour, sans_image, sorties_utf8

ASSETS = Path(__file__).resolve().parent.parent / "assets"
A_VERIFIER = ("estimee", "defaut", "cible", "non renseignée")
CHAMPS = {
    "volume_annuel": bi("Volume par an", "Volume per year"), "demande": bi("Ce que l'on compte", "What is counted"),
    "volumes": bi("Volumes testés (multiples)", "Volumes tested (multiples)"),
    "fournisseur": bi("Fournisseur", "Provider"), "modele": bi("Modèle", "Model"), "zone": bi("Pays du calcul", "Country of computation"),
    "appels_par_unite": bi("Appels par demande", "Calls per request"), "appels_par_an": bi("Appels par an", "Calls per year"),
    "jetons_sortie": bi("Jetons écrits par appel", "Tokens written per call"), "jetons_entree": bi("Jetons lus par appel", "Tokens read per call"),
    "etapes_par_appel": bi("Étapes par appel", "Steps per call"),
    "jetons_cache": bi("Dont relus en cache", "Of which reread from cache"), "part_cache": bi("Part relue en cache", "Share reread from cache"),
    "actifs": bi("Taille du modèle (milliards de paramètres actifs)", "Model size (billions of active parameters)"), "total": bi("Paramètres au total (milliards)", "Total parameters (billions)"),
    "hote": bi("Type de machine", "Machine type"), "cloud": bi("Hébergeur", "Cloud provider"), "gpu": bi("Carte graphique", "GPU"),
    "nb_gpu": bi("Nombre de cartes", "Number of GPUs"), "cpu": bi("Processeur", "CPU"), "coeurs": bi("Cœurs", "Cores"), "memoire_go": bi("Mémoire", "Memory"),
    "puissance_active_w": bi("Puissance en calcul", "Power under load"), "puissance_veille_w": bi("Puissance au repos", "Idle power"),
    "heures_actives": bi("Heures de calcul", "Compute hours"), "heures_allumees": bi("Heures allumées", "Hours switched on"),
    "sortie_s": bi("Débit d'écriture", "Writing speed"), "entree_s": bi("Débit de lecture", "Reading speed"),
    "affectation": bi("Part de la fabrication comptée", "Share of manufacturing counted"), "deja_allume": bi("Machine déjà allumée pour autre chose", "Machine already on for other work"),
    "suit_volume": bi("Heures liées au volume", "Hours follow volume"), "a_renouveler": bi("Machine en fin de vie", "Machine due for renewal"),
    "duree_vie_ans": bi("Durée de vie", "Lifespan"), "pue": bi("PUE du centre", "Data centre PUE"),
    "raison": bi("Raison", "Reason"), "remplace": bi("Postes remplacés", "Items replaced"), "faisable": bi("Faisable", "Feasible"),
    "ecart_qualite": bi("Écart de qualité", "Quality gap"), "renvoi": bi("Part renvoyée au grand modèle", "Share sent to the large model"), "mode": bi("Mode", "Mode"), "part": bi("Part des demandes", "Share of requests"),
}
# Codes du scénario, dits en clair. Un code absent de la liste s'affiche tel quel.
CODES = {
    "hote": {"cloud": bi("serveur loué dans le cloud", "rented cloud server"), "serveur_local": bi("serveur local", "local server"),
             "fixe": bi("ordinateur fixe", "desktop computer"), "portable": bi("ordinateur portable", "laptop")},
    "affectation": {"partage": bi("au prorata des heures", "in proportion to hours"), "dedie": bi("entière, machine réservée", "full, dedicated machine"),
                    "achete": bi("entière, achetée pour cet usage", "full, bought for this use"), "existant": bi("de zéro au prorata, machine déjà là", "from zero to proportional, machine already there")},
    "zone": {"FRA": bi("France", "France"), "SWE": bi("Suède", "Sweden"), "USA": bi("États-Unis", "United States"), "WOR": bi("moyenne mondiale", "world average"),
             "DEU": bi("Allemagne", "Germany"), "IRL": bi("Irlande", "Ireland"), "NLD": bi("Pays-Bas", "Netherlands"), "GBR": bi("Royaume-Uni", "United Kingdom"),
             "BEL": bi("Belgique", "Belgium"), "ESP": bi("Espagne", "Spain"), "ITA": bi("Italie", "Italy"), "CHE": bi("Suisse", "Switzerland"),
             "CAN": bi("Canada", "Canada"), "FIN": bi("Finlande", "Finland"), "NOR": bi("Norvège", "Norway"), "POL": bi("Pologne", "Poland")},
}
MOTS = {
    "titre": bi("Données d'entrée à valider", "Input data to validate"), "service": bi("Service", "Service"), "leviers": bi("Pistes de réduction", "Reduction options"),
    "exclus": bi("Ce qui n'est pas compté", "What is not counted"), "hebergement": bi("Hébergement à comparer", "Hosting option"),
    "donnee": bi("Donnée", "Item"), "valeur": bi("Valeur", "Value"), "origine": bi("Origine", "Origin"), "source": bi("Source", "Source"),
    "a": bi("à", "to"), "oui": bi("oui", "yes"), "non": bi("non", "no"), "verifier": bi("à vérifier", "to check"),
    "sans_origine": bi("sans source indiquée", "no source given"), "besoin": bi("Utilité", "Need"), "application": bi("Application", "Application"),
    "zone_defaut": bi("celui du fournisseur, d'après EcoLogits", "the provider's, according to EcoLogits"),
    "zone_source": bi("Pays du fournisseur selon EcoLogits", "Provider's country according to EcoLogits"),
    "taille_source": bi("Taille publiée ou supposée par EcoLogits", "Size published, or assumed by EcoLogits"),
    "entree_absente": bi("inconnu : la lecture ne sera pas estimée", "unknown: reading will not be estimated"),
    "choix": bi("choix de l'étude", "study choice"),
    "reste": bi("il en reste", "remaining"), "devient": bi("devient", "becomes"), "supprime": bi("poste supprimé", "item removed"),
    "vers": bi("vers", "to"), "effort": bi("effort", "effort"), "faible": bi("faible", "low"), "moyen": bi("moyen", "medium"), "fort": bi("fort", "high"),
    "influentes": bi("Les {n} à regarder d'abord : ce sont celles qui pèsent le plus dans le total.", "The {n} to look at first: they weigh the most in the total."),
    "ou": bi("Partie", "Section"), "toutes": bi("Toutes les données", "All the data"),
    "compte": bi("{n} données, dont {v} à vérifier en priorité.", "{n} items, of which {v} to check first."),
}


class Tableau:
    def __init__(self, sc: dict, langue: str, eco: dict | None = None):
        self.sc, self.langue, self.sections, self.eco = sc, langue, [], (eco or {}).get("appels", {})
        self.reperes: dict[str, list[int]] = {}       # nom d'une hypothèse du moteur : lignes du tableau qui la portent
        self.textes = json.loads((ASSETS / "textes.json").read_text(encoding="utf-8"))[langue]
        self.catalogue = {l["id"]: l for l in json.loads((ASSETS / "leviers.json").read_text(encoding="utf-8"))["leviers"]}
        self.libelles = {p["id"]: self.brut(p.get("libelle", p["id"])) for p in sc["postes"]}

    # --- Mise en forme

    def brut(self, x) -> str:
        if isinstance(x, dict) and set(x) <= {"fr", "en"}:
            x = x.get(self.langue) or next(iter(x.values()), "")
        if isinstance(x, bool):
            return self.mot("oui" if x else "non")
        if isinstance(x, (int, float)):
            return self.nombre(x)
        if isinstance(x, list):
            return ", ".join(self.brut(y) for y in x)
        if isinstance(x, dict):
            return ", ".join(f"{self.champ(k)} : {self.valeur(v, k)}" for k, v in x.items())
        return str(x)

    def mot(self, cle: str) -> str:
        return MOTS[cle][self.langue]

    def champ(self, cle: str) -> str:
        return CHAMPS[cle][self.langue] if cle in CHAMPS else cle

    def nombre(self, x: float) -> str:
        t = f"{x:,.6f}".rstrip("0").rstrip(".") if abs(x) >= 0.001 or not x else f"{x:g}"
        return t.replace(",", "\u202f").replace(".", ",") if self.langue == "fr" else t

    def plage(self, h, pourcent=False) -> str:
        b, k = bornes(h), 100 if pourcent else 1
        t = self.nombre(b[0] * k) if b[0] == b[1] else f"{self.nombre(b[0] * k)} {self.mot('a')} {self.nombre(b[1] * k)}"
        unite = "%" if pourcent else self.brut(h.get("unite", "")) if isinstance(h, dict) else ""
        return f"{t} {unite}".strip()

    def valeur(self, v, cle: str = "") -> str:
        if est_hypothese(v):
            return self.plage(v)
        if cle == "remplace":
            return ", ".join(self.libelles.get(x, x) for x in v)
        code = CODES.get(cle, {}).get(v) if isinstance(v, str) else None
        return f"{self.brut(code)} ({v})" if code and cle == "zone" else self.brut(code or v)

    # --- Lignes

    def ligne(self, donnee: str, valeur: str, qualite: str | None = None, source="", quand="") -> None:
        q = self.mot("sans_origine") if not qualite else self.mot(qualite) if qualite in MOTS else self.textes.get(qualite, qualite)
        verifier = qualite in A_VERIFIER
        source = ", ".join(x for x in (self.brut(source), str(quand or "")) if x)
        self.sections[-1][1].append((donnee, valeur, f"{q}, {self.mot('verifier')}" if verifier else q, source, verifier))

    def objet(self, o: dict, prefixe="", sauf=(), base="") -> None:
        for k, v in o.items():
            if k in sauf or v is None:
                continue
            nom = prefixe + self.champ(k)
            if est_hypothese(v) and isinstance(v, dict):
                self.ligne(nom, self.plage(v), v.get("qualite", "non renseignée"), v.get("source", ""), v.get("date", ""))
                self.reperes.setdefault(v.get("lien") or f"{base}{k.removesuffix('_s') if base.endswith('.debit.') else k}", []).append(sum(len(ls) for _, ls in self.sections))
            elif isinstance(v, dict) and not set(v) <= {"fr", "en"}:
                self.objet(v, prefixe, base=f"{base}{k}.")
            else:
                self.ligne(nom, self.valeur(v, k))

    def poste(self, p: dict, titre: str, base: str) -> None:
        self.sections.append((titre, []))
        self.objet(p, sauf=("id", "libelle", "type"), base=base)
        connu = self.eco.get(cle_appel(p), {}) if p["type"] == "api" else {}
        if p["type"] == "api" and not p.get("zone"):
            zone = connu.get("zone")
            self.ligne(self.champ("zone"), self.valeur(zone, "zone") if zone else self.mot("zone_defaut"), "defaut", self.mot("zone_source") if zone else "")
        if connu.get("actifs") and not p.get("actifs"):
            self.ligne(self.champ("actifs"), self.plage(dict(zip(("bas", "haut"), connu["actifs"]))), "defaut", self.mot("taille_source"))
        elif connu.get("erreur"):
            self.ligne(self.champ("modele"), self.brut(connu["erreur"]), "non renseignée", "EcoLogits")
        if p["type"] == "api" and p.get("jetons_entree") is None and ":" not in titre:
            self.ligne(self.champ("jetons_entree"), self.mot("entree_absente"), "non renseignée")

    def levier(self, l: dict) -> None:
        e, connu = l["effet"], self.catalogue.get(l.get("catalogue", l["id"]), {})
        cibles = l["poste"] if isinstance(l["poste"], list) else [l["poste"]]
        nom = f"{l['scenario']} · {self.brut(l.get('titre') or connu.get('titre') or l['id'])} ({', '.join(self.libelles.get(c, c) for c in cibles)})"
        if e["type"] == "facteur":
            effet = f"{self.champ(e['champ'])} : {self.mot('reste')} {self.plage({'bas': e['bas'], 'haut': e['haut']}, pourcent=True)}"
        elif e["type"] == "fixer":
            effet = f"{self.champ(e['champ'])} : {self.mot('devient')} {self.valeur(e['valeur'])}"
        elif e["type"] == "retirer":
            effet = self.mot("supprime")
        else:
            effet = f"{e['type']} {self.mot('vers')} " + "; ".join(
                self.brut(list(v.values())) if k == "vers" else self.valeur(v, k) if k in ("modele", "fournisseur", "zone", "id") else f"{self.champ(k)} : {self.valeur(v, k)}"
                for k, v in sorted(e.items(), key=lambda x: x[0] not in ("vers", "modele", "zone", "id")) if k != "type")
        if l.get("effort"):
            effet += f" ({self.mot('effort')} {self.mot(l['effort']) if l['effort'] in MOTS else l['effort']})"
        self.ligne(nom, effet, l.get("nature", "non renseignée"), l.get("source", ""))

    def remplir(self) -> "Tableau":
        sc, uf = self.sc, self.sc["unite_fonctionnelle"]
        self.sections.append((self.mot("service"), []))
        app = sc["application"]
        self.ligne(self.mot("application"), " : ".join(self.brut(app[k]) for k in ("nom", "description") if app.get(k)) if isinstance(app, dict) else self.brut(app))
        if sc.get("besoin"):
            self.ligne(self.mot("besoin"), self.brut(sc["besoin"]))
        self.objet(uf, sauf=("libelle",))
        if sc.get("volumes"):
            self.ligne(self.champ("volumes"), self.brut(sc["volumes"]))
        for p in sc["postes"]:
            self.poste(p, self.libelles[p["id"]], f"{p['id']}.")
        for h in sc.get("hebergements", []):
            self.sections.append((f"{self.mot('hebergement')} {h['id']} : {self.brut(h.get('libelle', ''))}", []))
            self.objet(h, sauf=("id", "libelle", "postes"))
            for p in h.get("postes", []):
                self.poste(p, f"{h['id']} : {self.brut(p.get('libelle', p['id']))}", f"{h['id']}:{p['id']}.")
        if sc.get("leviers"):
            self.sections.append((self.mot("leviers"), []))
            for l in sc["leviers"]:
                self.levier(l)
        if (sc.get("perimetre") or {}).get("exclus"):
            self.sections.append((self.mot("exclus"), []))
            for x in sc["perimetre"]["exclus"]:
                self.ligne(self.brut(x.get("element", "")) if isinstance(x, dict) else self.brut(x), self.brut(x.get("raison", "")) if isinstance(x, dict) else "", "choix")
        return self

    def markdown(self, influentes=()) -> str:
        """Le tableau entier, précédé des cinq données les plus lourdes, sous le même numéro."""
        toutes = [x for _, ls in self.sections for x in ls]
        propre = lambda t: re.sub(r"[ \t\r\n]+", " ", str(t)).strip().replace("|", "\\|")
        out, n = [f"## {self.mot('titre')}", "", self.mot("compte").format(n=len(toutes), v=sum(x[4] for x in toutes))], 0
        ou = [titre for titre, ls in self.sections for _ in ls]
        # Un volume sans plage n'a pas de poids calculé, mais tout le total en dépend.
        noms = list(influentes) if not influentes or "volume_annuel" in influentes else ["volume_annuel", *influentes]
        tete = [i for nom in noms for i in self.reperes.get(nom, [])][:5]
        if len(tete) > 1:
            out += ["", self.mot("influentes").format(n=len(tete)), "", "| N° | " + " | ".join(self.mot(k) for k in ("ou", "donnee", "valeur", "origine")) + " |", "|---:|---|---|---|---|"]
            out += [f"| {i} | " + " | ".join(propre(c) for c in (ou[i - 1], *toutes[i - 1][:3])) + " |" for i in tete]
            out += ["", f"### {self.mot('toutes')}"]
        for titre, ls in self.sections:
            if not ls:
                continue
            out += ["", f"**{propre(titre)}**", "", "| N° | " + " | ".join(self.mot(k) for k in ("donnee", "valeur", "origine", "source")) + " |", "|---:|---|---|---|---|"]
            for x in ls:
                n += 1
                out.append(f"| {n} | " + " | ".join(propre(c) for c in x[:4]) + " |")
        return sans_image("\n".join(out)) + "\n"


def est_hypothese(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) or isinstance(v, dict) and ("valeur" in v or "bas" in v)


def tableau(sc: dict, langue: str | None = None, eco: dict | None = None, influentes=()) -> str:
    valider(sc)
    return Tableau(sc, langue or ("en" if sc.get("langue") == "en" else "fr"), eco).remplir().markdown(influentes)


def classer(sc: dict, eco: dict) -> list[str]:
    """Les données les plus influentes, pour l'ordre de lecture seulement : aucun chiffre d'impact ne sort d'ici avant l'accord."""
    try:
        src = mettre_a_jour(hors_ligne=True)
    except ErreurSource:
        src = mettre_a_jour()
    e = Etude(sc, src, eco)
    return e.influentes(e.etat_initial())


def main() -> int:
    sorties_utf8()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("scenario", type=Path, help="scénario JSON")
    p.add_argument("--langue", choices=("fr", "en"), help="par défaut, celle du scénario")
    p.add_argument("--valide-par", metavar="NOM", help="inscrit l'accord de cette personne ; à lancer après sa réponse, jamais avant")
    a = p.parse_args()
    try:
        sc = lire_json(a.scenario)
        valider(sc)
        eco, influentes = None, []
        if not a.valide_par:
            try:
                eco = interroger(demande_ecologits(sc), json.loads(REFERENCES.read_text(encoding="utf-8"))["ecologits"])
            except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired, ErreurScenario) as x:
                print(f"EcoLogits injoignable ({x}) : pays et taille par défaut des modèles non affichés.", file=sys.stderr)
            if eco:
                try:
                    influentes = classer(sc, eco)
                except (ErreurSource, RuntimeError, OSError, ValueError, ErreurScenario) as x:
                    print(f"Données les plus lourdes non repérées ({x}) : tout le tableau reste à relire.", file=sys.stderr)
        texte = tableau(sc, a.langue, eco, influentes)
        if a.valide_par:
            sc["validation"] = {"par": a.valide_par, "le": date.today().isoformat(), "signature": signature(sc)}
            a.scenario.write_text(json.dumps(sc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            texte = json.dumps({"validation": sc["validation"]}, ensure_ascii=False) + "\n"
    except (ErreurScenario, OSError, json.JSONDecodeError, UnicodeDecodeError) as x:
        print(f"Erreur : {dire(x)}", file=sys.stderr)
        return 1
    sys.stdout.write(texte)
    return 0


if __name__ == "__main__":
    sys.exit(main())
