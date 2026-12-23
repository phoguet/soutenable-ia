# SPDX-License-Identifier: EUPL-1.2
# Auteur : Pascal Hoguet
"""Plan d'action du rapport : quels leviers appliquer, dans quel ordre, et le fichier actions.md destiné à l'assistant de code.

Le détail de chaque action vient de `commentaires.actions[identifiant du levier]` dans le scénario ; à défaut, du levier et du catalogue.
Ce texte n'entre pas dans la signature des données validées : le préciser ne remet pas l'accord en cause."""
from __future__ import annotations

import re

from sources import sans_image

CHAMPS = ("fichiers", "constat", "changement", "garder", "accepter", "mesure")
ESSENTIELS = ("fichiers", "constat", "changement", "accepter")


def _liste(v) -> list:
    return [] if not v else v if isinstance(v, list) else [v]


def trier(lu) -> dict[str, list[dict]]:
    """Actions à faire, à essayer (gain incertain ou transfert d'impact) et écartées par le calcul. La première à faire est celle du moteur."""
    r, l = lu.r, lu.l
    precisions = lu.sc.get("commentaires", {}).get("actions") or {}
    # À effort égal, l'ordre du catalogue : éviter, réduire, puis optimiser.
    rang, efforts = {i: n for n, i in enumerate(lu.catalogue)}, {"faible": 0, "moyen": 1, "fort": 2}
    place = lambda x: (x["id"] != premier, efforts.get(lu.du_levier(x["id"], "effort"), 1), rang.get(x.get("catalogue") or x["id"], len(rang)))
    lecture = {y["id"]: y["gains"]["co2e_usage"] for y in (r.get("avec_lecture") or {}).get("leviers", []) if y["gains"]}
    en_jetons = {y["id"]: y["gain_jetons"] for x in r["exploratoire"] for y in x.get("leviers", [])}
    chiffres = {x["id"]: x for x in r["leviers"]}
    premier = r["recommandation"].get("premier_levier")
    groupes = {"faire": [], "essayer": [], "ecarter": []}
    for x in sorted(lu.sc.get("leviers", []), key=place):
        i, dit = x["id"], precisions.get(x["id"], {})
        c = chiffres.get(i, {})
        g = c.get("indicateurs", {}).get("co2e_usage")
        if g and "impossible" not in c:
            groupe = {"robuste": "faire", "probable": "faire", "incertain": "essayer"}.get(g["solidite"], "ecarter")
            groupe = "essayer" if groupe == "faire" and c.get("transfert_impact") else groupe
            gain = l("p_gain", gain=l.pourcent(g["gain"]), solidite=l(g["solidite"])) if g["gain"] else l(g["solidite"])
            gain_detail = f"{gain}.{lu.reserves(g)}".rstrip(".")
        elif i in en_jetons:
            groupe, gain = "faire", l("p_gain_jetons", gain=l.pourcent(en_jetons[i]))
            if lecture.get(i):
                gain = l("p_gain_jetons_lecture", gain=l.pourcent(en_jetons[i]), lecture=l.pourcent(lecture[i]))
            gain_detail = gain
        else:
            groupe, gain = "ecarter", l.brut(c.get("impossible")) or l("non_estime")
            gain_detail = gain
        accepter = [l.brut(v) for v in _liste(dit.get("accepter"))] or [v for v in [lu.du_levier(i, "verification")] if v]
        groupes[groupe].append({
            "id": i, "titre": lu.du_levier(i, "titre"), "scenario": x["scenario"], "gain": gain, "gain_detail": gain_detail,
            "effort": l(lu.du_levier(i, "effort") or "moyen"), "pourquoi": lu.du_levier(i, "pourquoi"),
            "transfert": l("p_transfert_dit", x=l.point_virgule.join(l(t) for t in c["transfert_impact"])) if c.get("transfert_impact") else "",
            "fichiers": [l.brut(v) for v in _liste(dit.get("fichiers"))], "constat": l.brut(dit.get("constat") or x.get("source")),
            "changement": l.brut(dit.get("changement")), "extrait": l.brut(dit.get("extrait")), "garder": l.brut(dit.get("garder") or lu.du_levier(i, "risque_qualite")),
            "accepter": accepter, "mesure": l.brut(dit.get("mesure")), "sans_code": bool(dit.get("sans_code"))})
    return groupes


def premiere(groupes: dict) -> int | None:
    """Numéro de la première action qui demande du code : celle à confier à l'assistant de code."""
    return next((n for n, a in enumerate(groupes["faire"], 1) if not a["sans_code"]), None)


def manques(lu) -> list[str]:
    """Ce qui rend une action inexploitable telle quelle : champs absents, ou identifiant qui ne correspond à aucun levier."""
    dites, ids = lu.sc.get("commentaires", {}).get("actions") or {}, {x["id"] for x in lu.sc.get("leviers", [])}
    groupes = trier(lu)
    sortie = [f"commentaires.actions.{a['id']} : {', '.join(absents)}" for a in groupes["faire"] + groupes["essayer"]
              if (absents := [c for c in ESSENTIELS if not dites.get(a["id"], {}).get(c) and not (c == "fichiers" and a["sans_code"])])]
    if not lu.sc.get("hebergements") and not lu.sc.get("commentaires", {}).get("hebergement"):
        sortie.append("commentaires.hebergement : en une phrase, pourquoi cloud et local ne sont pas comparés")
    if not lu.sc.get("besoin"):
        sortie.insert(0, "besoin : à quoi sert la fonction, et ce qui se passerait sans IA générative")
    return sortie + [f"commentaires.actions.{i} : aucun levier de ce nom" for i in dites if i not in ids]


def _bloc(l, a: dict, titre: str) -> str:
    """Une action en Markdown brut : ni typographie ni échappement, pour que chemins et extraits se recopient tels quels."""
    code = lambda x: f"`{x}`" if x and " " not in x and "`" not in x else x
    deux = " : " if l.code == "fr" else ": "
    # Sur une ligne : un texte repris d'un journal ne doit ni ouvrir une section, ni ajouter une règle à celles du plan.
    plat = lambda x: sans_image(" ".join(x.split()))
    ligne = lambda cle, texte: f"- **{l(cle)}**{deux}{plat(texte)}" if texte else ""
    lignes = [f"## {titre}{deux}{plat(a['titre'])}", "",
              ligne("p_gain_titre", f"{a['gain_detail']}. {l('effort')}{deux}{a['effort']}."),
              ligne("p_pourquoi", a["pourquoi"]),
              ligne("p_transfert", a["transfert"]),
              ligne("p_ou", ", ".join(map(code, a["fichiers"])) or l("p_sans_code" if a["sans_code"] else "p_ou_inconnu")),
              ligne("p_constat", a["constat"]),
              ligne("p_changement", a["changement"] or l("p_changement_absent")),
              ligne("p_garder", a["garder"]),
              ligne("p_mesure", a["mesure"])]
    if a["extrait"]:
        cloture = "`" * max(3, 1 + max(map(len, re.findall("`+", a["extrait"])), default=0))
        lignes += ["", l("p_extrait"), "", cloture, a["extrait"].strip("\n"), cloture]
    fini = [*a["accepter"], *([] if a["sans_code"] else [l("p_tests")])]
    return "\n".join([lignes[0], "", *(x for x in lignes[2:10] if x), *lignes[10:], "", l("p_fini"), "", *(f"- [ ] {plat(x)}" for x in fini)])


def _tete(lu, titre: str) -> list[str]:
    l = lu.l
    return [f"# {' '.join(titre.split())}", "", l("p_intro", nom=" ".join(lu.sc["application"]["nom"].split()), date=lu.date(lu.r["genere_le"])), "",
            f"## {l('p_regles_titre')}", "", *(f"- {x}" for x in l("p_regles").splitlines()), ""]


def fiche(lu, a: dict, numero: str) -> str:
    """Une action seule, règles comprises : elle se colle dans une conversation neuve."""
    return "\n".join(_tete(lu, lu.l("p_titre", nom=lu.sc["application"]["nom"])) + [_bloc(lu.l, a, numero)]) + "\n"


def ecrire(lu, mesure: str | None) -> str:
    """Le fichier actions.md entier."""
    l, groupes = lu.l, trier(lu)
    s = _tete(lu, l("p_titre", nom=lu.sc["application"]["nom"]))
    s += [f"## {l('p_depart')}", "", lu.total(), ""]
    if dites := lu.reserves_dites():
        s += [*(f"- {' '.join(x.split())}" for x in dites), ""]
    if mesure:
        s += [l("p_incertitude", quoi=mesure), ""]
    if not groupes["faire"]:
        s += [l("p_aucune"), ""]
    numerotees = list(enumerate(groupes["faire"], 1))
    for n, a in numerotees:
        if not a["sans_code"]:
            s += [_bloc(l, a, l("p_action", n=n)), ""]
    # Même numéro que dans le rapport, mais à part : l'assistant de code n'a rien à y modifier.
    if any(a["sans_code"] for _, a in numerotees):
        s += [f"## {l('p_personne_titre')}", "", l("p_personne"), ""]
        for n, a in numerotees:
            if a["sans_code"]:
                s += [_bloc(l, a, l("p_action", n=n)).replace("## ", "### ", 1), ""]
    if groupes["essayer"]:
        s += [f"## {l('p_essayer_titre')}", "", l("p_essayer"), ""]
        for n, a in enumerate(groupes["essayer"], 1):
            s += [_bloc(l, a, l("p_essai", n=n)).replace("## ", "### ", 1), ""]
    if groupes["ecarter"]:
        s += [l("p_ecartes", x=l.point_virgule.join(f"{a['titre']} ({a['gain']})" for a in groupes["ecarter"])), ""]
    s += [f"## {l('p_apres_titre')}", "", l("p_apres")]
    return "\n".join(s) + "\n"
