# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
# SPDX-License-Identifier: EUPL-1.2
# Auteur : Pascal Hoguet
"""Met en page le résultat d'estimer.py : rapport en Markdown et en page HTML autonome, et plan d'action pour l'assistant de code.

Exemples :
  uv run scripts/rapport.py empreinte/resultat.json                    rapport.md, rapport.html et actions.md, dans empreinte/
  uv run scripts/rapport.py empreinte/resultat.json --dossier autre/   dans un autre dossier
  uv run scripts/rapport.py empreinte/resultat.json --resume           affiche en plus ce qu'il faut pour répondre
  uv run scripts/rapport.py empreinte/resultat.json --langue en        en anglais (par défaut, la langue du scénario)
  uv run scripts/rapport.py empreinte/resultat.json --decision         ajoute une note courte pour décideurs et acheteurs

L'essentiel et le plan d'action viennent d'abord ; tout le détail du calcul est en annexes, repliées dans la page HTML.
La page HTML ne charge rien : ni police, ni image, ni script externe. Son seul script, dans la page, copie une action et déplie
les annexes à l'impression. Elle suit le thème du système.
Les attributions des sources figurent toujours dans le rapport : les licences l'exigent.
"""
from __future__ import annotations

import argparse
import html
import json
import math
import re
import sys
from datetime import datetime
from pathlib import Path

import plan
from sources import dire, lire_json, sans_image, signature, sorties_utf8

ASSETS = Path(__file__).resolve().parent.parent / "assets"
ECHELLES = {
    "energie": ((1e3, "MWh"), (1, "kWh"), (1e-3, "Wh"), (1e-6, "mWh")),
    "co2e": ((1e3, "tCO2e"), (1, "kgCO2e"), (1e-3, "gCO2e"), (1e-6, "mgCO2e")),
    "eau": ((1e3, "m³"), (1, "L"), (1e-3, "mL")),
    "metaux": ((1, "kgSbe"), (1e-3, "gSbe"), (1e-6, "mgSbe"), (1e-9, "µgSbe")),
}
FAMILLE = {"energie": "energie", "co2e_usage": "co2e", "co2e_fab": "co2e", "eau": "eau", "metaux_usage": "metaux", "metaux_fab": "metaux"}
COLONNES = ("energie", "co2e_usage", "co2e_fab", "eau", "metaux_usage", "metaux_fab")
AVERTISSEMENTS = {"model-arch-not-released": "arch_non_publiee", "model-arch-multimodal": "arch_multimodale"}


class Langue:
    def __init__(self, code: str):
        self.code = code
        self.textes = json.loads((ASSETS / "textes.json").read_text(encoding="utf-8"))[code]
        self.point_virgule = " ; " if code == "fr" else "; "

    def __call__(self, cle: str, **k) -> str:
        return self.textes[cle].format(**{n: self.brut(v) for n, v in k.items()})

    def brut(self, v) -> str:
        """Texte simple, ou message bilingue des scripts."""
        return str(v.get(self.code) or v.get("fr") or "") if isinstance(v, dict) else "" if v is None else str(v)

    def attribut(self, d: dict, champ: str) -> str:
        return d.get(f"{champ}_{self.code}") or d.get(champ) or ""

    def typo(self, t: str) -> str:
        t = t.replace("CO2e", "CO₂e")
        if self.code == "fr":
            t = re.sub(r"(?<=\w)'(?=\w)", "’", t)
            t = re.sub(r" (?=[:;!?%»])", "\u00a0", t).replace("« ", "«\u00a0")
        return t

    # --- Nombres

    def nombre(self, x: float, chiffres: int = 2) -> str:
        if x == 0:
            return "0"
        decimales = max(0, chiffres - 1 - math.floor(math.log10(abs(x))))
        arrondi = round(x, chiffres - 1 - math.floor(math.log10(abs(x))))
        t = f"{abs(arrondi):,.{decimales}f}"
        if "." in t:
            t = t.rstrip("0").rstrip(".")
        if self.code == "fr":
            t = t.replace(",", "\u202f").replace(".", ",")
        return ("−" if arrondi < 0 else "") + t

    def plage(self, v, famille: str, chiffres: int = 2) -> str:
        if v is None:
            return self("non_estime")
        haut = max(abs(v[0]), abs(v[1]))
        echelle, unite = next(((e, u) for e, u in ECHELLES[famille] if haut >= (e / 10 if u in ("Wh", "gCO2e") else e)), ECHELLES[famille][-1]) if haut else ECHELLES[famille][1]
        dessous = [x for x in ECHELLES[famille] if x[0] < echelle]
        if dessous and 0 < abs(v[0]) < echelle / 10 and haut < 1e4 * dessous[0][0]:
            echelle, unite = dessous[0]
        a, b = (self.nombre(x / echelle, chiffres) for x in v)
        return f"{a} {unite}" if a == b else f"{a} {self('a')} {b} {unite}"

    def bornes(self, v, chiffres: int = 2) -> str:
        a, b = (self.nombre(x, chiffres) for x in v)
        return a if a == b else f"{a} {self('a')} {b}"

    def jetons(self, v) -> str:
        """Nombre de jetons, en millions ou en milliards quand il est grand."""
        def ecrire(x):
            for seuil, nom in ((1e9, "milliards"), (1e6, "millions")):
                if x >= seuil:
                    return self.nombre(x / seuil), self(nom)[:-1 if self.code == "fr" and x < 2 * seuil else None]
            return self.nombre(x), ""
        (a, ua), (b, ub) = map(ecrire, v)
        if (a, ua) == (b, ub):
            return f"{a} {ua}".strip()
        return f"{a}{'' if ua == ub or not ua else ' ' + ua} {self('a')} {b} {ub}".strip()

    def pourcent(self, v) -> str:
        """Gain en %, borne basse arrondie vers le bas et borne haute vers le haut ; à 5 points près au-delà de 100 %."""
        if v is None:
            return "–"

        def arrondir(x, sens):
            p = round(100 * x, 6)
            pas = 5 if abs(p) > 100 else 1
            p = pas * {-1: math.floor, 0: round, 1: math.ceil}[sens](p / pas)
            return f"−{abs(p)}" if p < 0 else str(p)
        unique = abs(v[1] - v[0]) < 0.005
        a, b = (arrondir(x, 0 if unique else s) for x, s in zip(v, (-1, 1)))
        signe = " %" if self.code == "fr" else "%"
        return f"{a}{signe}" if a == b else f"{a} {self('a')} {b}{signe}"


class Document:
    """Suite de blocs rendue à l'identique en Markdown et en HTML."""

    def __init__(self, langue: Langue):
        self.l, self.blocs, self.replie = langue, [], False
        self.hors_resume: set[str] = set()

    def titre(self, niveau: int, texte: str):
        self.blocs.append(("titre", niveau + self.replie, texte))

    def annexe(self, texte: str):
        """Ouvre une section repliée en HTML, un titre de niveau 3 en Markdown ; elle court jusqu'à la suivante."""
        self.blocs.append(("annexe", texte, self.replie))
        self.replie = True

    def cles(self, chiffres: list[tuple[str, str]]):
        self.blocs.append(("cles", chiffres))

    def action(self, numero: str, titre: str, resume: str, lignes: list[tuple[str, str]], fiche: str):
        self.blocs.append(("action", numero, titre, resume, [x for x in lignes if x[1]], fiche))

    def copier(self, texte: str, libelle: str):
        """Bouton de la page HTML, sans équivalent en Markdown, où le fichier actions.md suffit."""
        self.blocs.append(("copier", texte, libelle))

    def para(self, texte: str, classe: str = ""):
        if texte:
            self.blocs.append(("para", texte, classe))

    def prose(self, texte: str):
        """Texte libre du scénario : une ligne par paragraphe, « - » ou « 1. » pour une liste."""
        puces = []
        for ligne in (texte or "").splitlines() + [""]:
            m = re.match(r"\s*(?:[-*•]|\d+[.)])\s+(.+)", ligne)
            if m:
                puces.append(m[1])
            elif ligne.strip() or puces:
                self.liste(puces)
                puces = []
                self.para(ligne.strip())

    def liste(self, items: list[str]):
        if items:
            self.blocs.append(("liste", items))

    def table(self, entete: list[str], lignes: list[list[str]], nombres=()):
        if lignes:
            self.blocs.append(("table", entete, lignes, set(nombres)))

    def graphique(self, titre: str, corps: str, source: str):
        """Page HTML seulement. La source est obligatoire : un graphique se copie souvent sans le reste du rapport."""
        self.blocs.append(("graphique", titre, corps, source))

    # --- Rendus

    def markdown(self, resume: bool = False) -> str:
        """`resume` : ce qu'il faut pour répondre, sans les sections de `hors_resume` ni les notes de lecture."""
        t = self.l.typo
        sortie, garde = [], True

        def cellule(x):
            return t(str(x)).replace("\\", "\\\\").replace("|", "\\|").replace("<", "&lt;").replace("\n", " ")
        for b in self.blocs:
            if b[0] == "annexe" or b[0] == "titre" and b[1] == 2:
                garde = b[1 if b[0] == "annexe" else 2] not in self.hors_resume
            if resume and (not garde or b[0] == "para" and b[2] == "note"):
                continue
            if b[0] == "titre":
                sortie.append("#" * b[1] + " " + cellule(b[2]))
            elif b[0] == "annexe":
                sortie.append("### " + cellule(b[1]))
            elif b[0] == "cles":
                sortie.append("\n".join(f"- **{cellule(v)}** {cellule(x)}" for v, x in b[1]))
            elif b[0] == "action":
                deux = t(" : ") if self.l.code == "fr" else ": "
                sortie.append(f"### {cellule(b[1])}. {cellule(b[2])}\n\n{cellule(b[3])}")
                if b[4]:
                    sortie.append("\n".join(f"- **{cellule(k)}**{deux}{cellule(x)}" for k, x in b[4]))
            elif b[0] == "para":
                sortie.append(("> " if b[2] == "encart" else "") + t(b[1]).replace("<", "&lt;").replace("\n", " "))
            elif b[0] == "liste":
                sortie.append("\n".join("- " + t(x).replace("<", "&lt;").replace("\n", " ") for x in b[1]))
            elif b[0] == "table":
                trait = ["---:" if i in b[3] else "---" for i in range(len(b[1]))]
                sortie.append("\n".join("| " + " | ".join(map(cellule, l)) + " |" for l in [b[1], None, *b[2]] if l)
                              .replace("\n", "\n| " + " | ".join(trait) + " |\n", 1))
        return sans_image("\n\n".join(sortie)) + "\n"

    def texte_html(self, x) -> str:
        s = html.escape(self.l.typo(str(x)))
        s = re.sub(r"\b((?:IA|COM|CLD)-[QE]-\d\d)\b", r'<span class="ref">\1</span>', s)
        return re.sub(r"(https?://[^\s<>\"]*[^\s<>\".,;:)])", r'<a href="\1">\1</a>', s)

    def bouton(self, texte: str, libelle: str, n: int) -> str:
        """Le texte copié reste dans la page, masqué ; il s'affiche si le navigateur refuse la copie."""
        l, a = self.l, lambda x: html.escape(self.l.typo(x))
        return (f'<p class="copie"><button type="button" data-copie="fiche{n}" data-fait="{a(l("plan_copie"))}" data-rate="{a(l("plan_rate"))}">{a(libelle)}</button>'
                f'<span role="status"></span></p><pre id="fiche{n}" tabindex="0" hidden>{html.escape(texte)}</pre>')

    def html(self, titre: str) -> str:
        e, corps = self.texte_html, []
        for n, b in enumerate(self.blocs):
            if b[0] == "titre":
                corps.append(f"<h{b[1]}>{e(b[2])}</h{b[1]}>")
            elif b[0] == "annexe":
                corps.append(("</details>\n" if b[2] else "") + f"<details><summary><h3>{e(b[1])}</h3></summary>")
            elif b[0] == "cles":
                corps.append('<ul class="cles">' + "".join(f"<li><strong>{e(v)}</strong> {e(x)}</li>" for v, x in b[1]) + "</ul>")
            elif b[0] == "action":
                lignes = "".join(f"<dt>{e(k)}</dt><dd>{e(x)}</dd>" for k, x in b[4])
                corps.append(f'<section class="action"><h3><span class="num">{e(b[1])}</span> {e(b[2])}</h3><p class="gain">{e(b[3])}</p>'
                             + (f"<dl>{lignes}</dl>" if lignes else "") + self.bouton(b[5], self.l("plan_copier"), n) + "</section>")
            elif b[0] == "copier":
                corps.append(self.bouton(b[1], b[2], n))
            elif b[0] == "para":
                corps.append(f'<p{f" class={b[2]}" if b[2] else ""}>{e(b[1])}</p>')
            elif b[0] == "liste":
                corps.append("<ul>" + "".join(f"<li>{e(x)}</li>" for x in b[1]) + "</ul>")
            elif b[0] == "table":
                cls = [' class="n"' if i in b[3] else "" for i in range(len(b[1]))]
                tete = "".join(f'<th scope="col"{c}>{e(x)}</th>' for x, c in zip(b[1], cls))
                lignes = "".join("<tr>" + "".join(f'<th scope="row">{e(x)}</th>' if i == 0 else f"<td{cls[i]}>{e(x)}</td>"
                                                  for i, x in enumerate(l)) + "</tr>" for l in b[2])
                corps.append(f'<div class="cadre" tabindex="0"><table><thead><tr>{tete}</tr></thead><tbody>{lignes}</tbody></table></div>')
            else:
                corps.append(f'<figure><figcaption>{e(b[1])}</figcaption>{b[2]}<p class="note source">{e(b[3])}</p></figure>')
        if self.replie:
            corps.append("</details>")
        script = f"<script>{SCRIPT}</script>\n" if any(b[0] in ("annexe", "action", "copier") for b in self.blocs) else ""
        return (f'<!DOCTYPE html>\n<html lang="{self.l.code}">\n<head>\n<meta charset="utf-8">\n'
                f'<meta name="viewport" content="width=device-width, initial-scale=1">\n<title>{html.escape(self.l.typo(titre))}</title>\n'
                f"<style>{STYLE}</style>\n</head>\n<body>\n<main>\n" + "\n".join(corps) + f"\n</main>\n{script}</body>\n</html>\n")


STYLE = """
:root{color-scheme:light dark;--fond:#fff;--texte:#191919;--second:#5c5c5c;--trait:#e3e3e3;--serie1:#257de0;--serie2:#f47230;--encart:#f5f7fa}
@media (prefers-color-scheme:dark){:root{--fond:#191919;--texte:#efefef;--second:#a8a8a8;--trait:#383838;--serie1:#338ced;--serie2:#e76624;--encart:#222427}}
*{box-sizing:border-box}
body{margin:0;background:var(--fond);color:var(--texte);font:16px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:1000px;margin:0 auto;padding:32px 20px 64px}
h1{font-size:1.7rem;line-height:1.25;margin:0 0 8px;text-wrap:balance}h2{font-size:1.25rem;margin:44px 0 12px;padding-top:14px;border-top:1px solid var(--trait)}
h3{font-size:1.02rem;margin:26px 0 8px}p,ul{max-width:74ch;margin:0 0 12px}ul{padding-left:20px}li{margin:4px 0}
a{color:inherit;overflow-wrap:anywhere}.encart{background:var(--encart);padding:14px 16px;border-radius:6px}.fort{font-size:1.1rem}.note{color:var(--second);font-size:.9rem}
.cadre{overflow-x:auto;margin:0 0 16px}.cadre:focus-visible{outline:2px solid var(--serie1)}
table{border-collapse:collapse;width:100%;font-size:.88rem;line-height:1.4}
th,td{text-align:left;vertical-align:top;padding:7px 14px 7px 0;border-bottom:1px solid var(--trait);min-width:92px}
thead th{color:var(--second);font-weight:600;vertical-align:bottom}tbody th{font-weight:500}.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.ref{white-space:nowrap}figure{margin:18px 0 22px}figcaption{font-weight:600;margin-bottom:10px;max-width:74ch}
.barres{display:grid;grid-template-columns:minmax(110px,30%) 1fr;gap:0 14px;font-size:.86rem;align-items:center}
.piste{position:relative;height:42px;border-left:1px solid var(--trait)}
.piste i{position:absolute;top:0;bottom:0;width:1px;background:var(--trait)}
.piste b{position:absolute;top:22px;height:12px;min-width:4px;border-radius:4px;background:var(--serie1);print-color-adjust:exact;-webkit-print-color-adjust:exact}
.piste b.clair{opacity:.28}.piste b:hover{filter:brightness(1.12)}
.piste span{position:absolute;top:1px;line-height:18px;white-space:nowrap;color:var(--texte);background:var(--fond);padding-right:6px;font-variant-numeric:tabular-nums}
.axe{position:relative;height:20px;color:var(--second);font-size:.76rem}.axe span{position:absolute;transform:translateX(-50%);white-space:nowrap}
.axe span:first-child{transform:none}.axe span:last-child{transform:translateX(-100%)}
.legende{display:flex;flex-wrap:wrap;gap:4px 18px;font-size:.84rem;color:var(--second);margin:8px 0 0}
.legende i{display:inline-block;width:14px;height:10px;border-radius:3px;margin-right:6px;background:var(--serie1);print-color-adjust:exact;-webkit-print-color-adjust:exact}
.legende .s2{background:var(--serie2)}.legende .clair{opacity:.28}
.source{margin:10px 0 0;font-size:.8rem}
.courbe{overflow-x:auto}.courbe svg{display:block;width:100%;min-width:520px;height:auto}
.courbe text{fill:var(--second);font-size:12px}
.cles{list-style:none;padding:0;max-width:none;display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:22px 28px;margin:20px 0 24px}
.cles li{margin:0;color:var(--second);font-size:.92rem;line-height:1.4}.cles strong{display:block;color:var(--texte);font-size:1.55rem;font-weight:600;line-height:1.25;letter-spacing:-.01em}
.action{margin:28px 0 34px;max-width:78ch}.action h3{font-size:1.1rem;margin:0 0 4px}.num{color:var(--second);font-variant-numeric:tabular-nums;margin-right:4px}.gain{color:var(--second);margin-bottom:10px}
dl{display:grid;grid-template-columns:minmax(110px,max-content) 1fr;gap:6px 18px;margin:0 0 12px}dt{color:var(--second)}dd{margin:0;overflow-wrap:anywhere}
.copie{display:flex;flex-wrap:wrap;align-items:center;gap:8px 14px;color:var(--second);font-size:.88rem}
button{font:inherit;font-size:.88rem;color:var(--texte);background:var(--encart);border:1px solid var(--trait);border-radius:6px;padding:7px 12px;cursor:pointer}button:hover{border-color:var(--second)}
button:focus-visible,summary:focus-visible,pre:focus-visible{outline:2px solid var(--serie1);outline-offset:2px}
pre{white-space:pre-wrap;overflow-wrap:anywhere;background:var(--encart);padding:14px 16px;border-radius:6px;font-size:.82rem}
details{border-top:1px solid var(--trait)}details:last-of-type{border-bottom:1px solid var(--trait)}summary{cursor:pointer;padding:13px 0}summary h3{display:inline;margin:0 0 0 4px;font-weight:600}
details[open]{padding-bottom:18px}h4{font-size:.96rem;margin:24px 0 8px}
@media (max-width:600px){main{padding:20px 14px 48px}dl{grid-template-columns:1fr;gap:0}dd{margin-bottom:8px}.cles{grid-template-columns:1fr 1fr;gap:18px}.cles strong{font-size:1.25rem}.barres{grid-template-columns:1fr;gap:0}.barres .nom{margin-top:10px;font-weight:500}.barres .vide{display:none}}
@media print{:root{--fond:#fff;--texte:#000;--second:#444;--trait:#ccc;--serie1:#257de0;--serie2:#f47230;--encart:#f5f7fa}html{font-size:10pt}body{font-size:1rem}main{max-width:none;padding:0}h2{margin:20px 0 6px;padding-top:8px}p,ul{max-width:none;margin-bottom:8px}
.copie{display:none}h2,h3,h4,summary,figcaption{break-after:avoid}figure,tr{break-inside:avoid}.cadre{overflow:visible}table{font-size:7.5pt}th,td{min-width:0;padding-right:6px}.n{white-space:normal}.courbe svg{min-width:0}}
"""


SCRIPT = """
document.addEventListener('click',async e=>{const b=e.target.closest('[data-copie]');if(!b)return;
const p=document.getElementById(b.dataset.copie),s=b.parentNode.querySelector('[role=status]');let ok=true;
try{await navigator.clipboard.writeText(p.textContent)}catch{p.hidden=false;getSelection().selectAllChildren(p);ok=document.execCommand('copy');p.hidden=ok}
s.textContent=ok?b.dataset.fait:b.dataset.rate;if(ok)setTimeout(()=>s.textContent='',3000)});
addEventListener('beforeprint',()=>document.querySelectorAll('details').forEach(d=>d.open=true));
"""


def graduations(maxi: float) -> list[float]:
    brut = maxi / 4
    base = 10 ** math.floor(math.log10(brut))
    pas = next(m * base for m in (1, 2, 2.5, 5, 10) if m * base >= brut)
    return [i * pas for i in range(int(math.ceil(maxi / pas - 1e-9)) + 1)]


def barres(l: Langue, lignes: list[tuple], famille: str) -> str:
    """Barres d'intervalle, du bas au haut. Ligne : (nom, [bas, haut], prolongement éventuel)."""
    haut = max(max(v[1], ext or 0) for _, v, ext in lignes)
    if not haut:
        return ""
    echelle, unite = next(((e, u) for e, u in ECHELLES[famille] if haut >= e), ECHELLES[famille][-1])
    pas = graduations(haut / echelle)
    fin = pas[-1] * echelle
    pc = lambda x: f"{100 * x / fin:.2f}%"
    grille = "".join(f'<i style="left:{pc(g * echelle)}"></i>' for g in pas[1:])
    s = ['<div class="barres">']
    for nom, v, ext in lignes:
        texte = html.escape(l.typo(l.plage(v, famille)))
        s.append(f'<div class="nom">{html.escape(l.typo(nom))}</div><div class="piste">{grille}')
        if ext and ext > v[1]:
            s.append(f'<b class="clair" style="left:{pc(v[0])};width:{pc(ext - v[0])}" title="{html.escape(l.typo(l("actuel_entree")))} : {html.escape(l.typo(l.plage([ext, ext], famille)))}"></b>')
        place = f"left:{pc(v[0])}" if v[0] / fin < 0.6 else f"right:{pc(fin - v[1])}"
        s.append(f'<b style="left:{pc(v[0])};width:{pc(v[1] - v[0])}" title="{texte}"></b><span style="{place}">{texte}</span></div>')
    axe = "".join(f'<span style="left:{pc(g * echelle)}">{l.nombre(g, 3)}{" " + l.typo(unite) if g == pas[-1] else ""}</span>' for g in pas)
    s.append(f'<div class="vide"></div><div class="axe">{axe}</div></div>')
    if any(ext and ext > v[1] for _, v, ext in lignes):
        s.append(f'<div class="legende"><span><i class="clair"></i>{html.escape(l.typo(l("actuel_entree")))}</span></div>')
    return "".join(s)


def courbe(l: Langue, b: dict, volume: list[float], unite: str) -> str:
    """Émissions annuelles selon le volume : une bande par solution, et le volume actuel en repère."""
    a, m, f = b["actuel_par_unite"], b["marginal_par_unite"], b["fixe_annuel"]
    seuils = [x for x in b.get("seuil") or [] if x]
    xm = graduations(max(1.5 * volume[1], *(1.15 * x for x in seuils)))[-1]
    ym = max(a[1] * xm, f[1] + m[1] * xm)
    echelle, u = next(((e, n) for e, n in ECHELLES["co2e"] if ym >= e), ECHELLES["co2e"][-1])
    gy, gx = graduations(ym / echelle), graduations(xm)
    ym = gy[-1] * echelle
    L, H, g, d, h, bas = 680, 330, 58, 14, 24, 44
    X = lambda x: g + (L - g - d) * x / xm
    Y = lambda y: h + (H - h - bas) * (1 - y / ym)
    s = [f'<div class="courbe"><svg viewBox="0 0 {L} {H}" role="img" aria-label="{html.escape(l.typo(l("g_bascule", alt=l("alternative"))))}">']
    for y in gy:
        s.append(f'<line x1="{g}" x2="{L - d}" y1="{Y(y * echelle):.1f}" y2="{Y(y * echelle):.1f}" stroke="var(--trait)"/>'
                 f'<text x="{g - 6}" y="{Y(y * echelle) + 4:.1f}" text-anchor="end">{l.nombre(y, 3)}</text>')
    s.append(f'<text x="{g}" y="13">{l.typo(u)}</text>')
    for x in [x for x in gx if x <= xm * 1.0001]:
        s.append(f'<text x="{X(x):.1f}" y="{H - bas + 18}" text-anchor="{"end" if x == gx[-1] else "middle"}">{l.nombre(x, 3)}</text>')
    s.append(f'<text x="{(L + g) / 2:.0f}" y="{H - 6}" text-anchor="middle">{html.escape(l.typo(l("volume_an", unite=unite)))}</text>')
    for couleur, bande in (("--serie1", lambda x, i: a[i] * x), ("--serie2", lambda x, i: f[i] + m[i] * x)):
        p = [(X(0), Y(bande(0, 0))), (X(xm), Y(bande(xm, 0))), (X(xm), Y(bande(xm, 1))), (X(0), Y(bande(0, 1)))]
        s.append(f'<polygon points="{" ".join(f"{x:.1f},{y:.1f}" for x, y in p)}" fill="var({couleur})" opacity=".14"/>')
        for i in (0, 1):
            s.append(f'<line x1="{X(0):.1f}" y1="{Y(bande(0, i)):.1f}" x2="{X(xm):.1f}" y2="{Y(bande(xm, i)):.1f}" stroke="var({couleur})" stroke-width="2"/>')
    v = sum(volume) / 2
    s.append(f'<line x1="{X(v):.1f}" x2="{X(v):.1f}" y1="{h}" y2="{H - bas}" stroke="var(--second)" stroke-width="1.5" stroke-dasharray="6 4"/>'
             f'<text x="{X(v) + 6:.1f}" y="{h + 10}">{html.escape(l.typo(l("volume_actuel", v=l.bornes(volume, 3))))}</text></svg></div>')
    s.append(f'<div class="legende"><span><i></i>{html.escape(l.typo(l("actuel") + ", " + l("actuel_entree")))}</span><span><i class="s2"></i>{html.escape(l("alternative"))}</span></div>')
    return "".join(s)


class Lu:
    """Ce que le rapport et la note de décision lisent tous deux dans un résultat."""

    def __init__(self, r: dict, code: str):
        self.r, self.l, self.sc = r, Langue(code), r["scenario"]
        uf = self.sc["unite_fonctionnelle"]
        self.unite = uf.get("demande", "demande" if code == "fr" else "request")
        v = uf["volume_annuel"]
        self.volume = [v, v] if isinstance(v, (int, float)) else [v.get("bas", v.get("valeur")), v.get("haut", v.get("valeur"))]
        self.catalogue = {x["id"]: x for x in json.loads((ASSETS / "leviers.json").read_text(encoding="utf-8"))["leviers"]}
        self.leviers = {x["id"]: x for x in self.sc.get("leviers", [])}
        self.libelles = {p["id"]: self.l.brut(p.get("libelle", p["id"])) for p in self.sc["postes"]}

    def du_levier(self, id_, champ):
        x = self.leviers.get(id_, {})
        return self.l.brut(x.get(champ) or self.catalogue.get(x.get("catalogue", id_), {}).get(champ) or (id_ if champ == "titre" else ""))

    def date(self, iso: str) -> str:
        jour = datetime.fromisoformat(iso).date()
        return f"{jour:%d/%m/%Y}" if self.l.code == "fr" else jour.isoformat()

    def total(self) -> str:
        l, b = self.l, self.r["existant"]
        e, c = (b["hors_manquants"].get(i) for i in ("energie", "co2e_usage"))
        manquants = ", ".join(l.brut(x) for x in b["manquants"])
        if b["total"]:
            return l("total_usage", energie=l.plage(e, "energie"), co2e=l.plage(c, "co2e"), unite=self.unite,
                     energie_u=l.plage(b["par_unite"]["energie"], "energie"), co2e_u=l.plage(b["par_unite"]["co2e_usage"], "co2e"))
        return l("total_partiel", manquants=manquants, energie=l.plage(e, "energie"), co2e=l.plage(c, "co2e")) if e else l("total_nul", manquants=manquants)

    def reserves_dites(self) -> list[str]:
        """Doutes écrits par l'assistant dans le scénario, quand ils peuvent changer le total ou le premier conseil."""
        v = self.sc.get("commentaires", {}).get("reserves") or []
        return [self.l.brut(x) for x in (v if isinstance(v, list) else [v])]

    def chiffres_cles(self, voiture: dict | None) -> list[tuple[str, str]]:
        """Les chiffres de tête. L'eau n'y est que si un seul outil l'estime : d'un outil à l'autre, elle ne s'additionne pas."""
        l, b = self.l, self.r["existant"]
        e, c = (b["hors_manquants"].get(i) for i in ("energie", "co2e_usage"))
        if not e or not c:
            return []
        eaux = [v["eau"] for v in b["sous_totaux"].values() if v.get("eau")]
        if b["manquants"]:          # un total partiel ne se lit pas comme un total : ni équivalence, ni libellé qui le laisse croire
            return [(l.plage(c, "co2e"), l("c_co2e_partiel")), (l.plage(e, "energie"), l("c_energie_partiel"))]
        return ([(l.plage(c, "co2e"), l("c_co2e")), (l.plage(e, "energie"), l("c_energie"))]
                + ([(l.plage(eaux[0], "eau"), l("c_eau"))] if len(b["sous_totaux"]) == 1 and eaux and eaux[0][1] else [])
                + ([(f"{l.bornes([x / voiture['valeur'] for x in c])} km", l("c_voiture"))] if voiture else []))

    def lecture(self) -> list[str]:
        """Seconde estimation, ou la raison de son absence. Vide si aucun appel d'API, ou pour un résultat plus ancien que ce calcul."""
        x, l = self.r.get("avec_lecture"), self.l
        if not x:
            return []

        def motifs(raisons):
            return l.point_virgule.join(f"{', '.join(self.libelles.get(i, i) for i in raisons if raisons[i] == m)} ({l(m)})" for m in dict.fromkeys(raisons.values()))
        if x["statut"] != "st_borne":
            return [l("lecture_sans", motifs=motifs(x.get("raisons") or dict.fromkeys(x["postes"], x["statut"])))]
        t = x["scenarios"][0]["total"]
        return [l("lecture_total", energie=l.plage(t["energie"], "energie"), co2e=l.plage(t["co2e_usage"], "co2e")) + (" " + l("lecture_partiel") if x["partiel"] else "")
                + (" " + l("lecture_ecartes", motifs=motifs(x["ecartes"])) if x.get("ecartes") else "")]

    def lecture_domine(self) -> bool:
        """La seconde estimation double au moins le haut du total : le lecteur doit la voir avec les chiffres clés."""
        x, b = self.r.get("avec_lecture"), self.r["existant"]["hors_manquants"]
        t = x and x["scenarios"][0]["total"]
        return bool(t and b and t["co2e_usage"][1] >= 2 * b["co2e_usage"][1])

    def effet(self, x: dict | None) -> str:
        if not x:
            return "–"
        return self.l("sens_stable") if x["sens"] == "stable" else f"{self.l.pourcent(x['ecart'])} ({self.l('sens_' + x['sens'])})"

    def reserves(self, g: dict, cle: str = "reco_lecture") -> str:
        """Le même gain, lecture comprise."""
        x = g.get("gain_avec_lecture")
        return " " + self.l(cle, gain=self.l.pourcent(x)) if x else ""

    def pays(self, zone: str) -> str:
        return self.l("pays_" + zone) if "pays_" + zone in self.l.textes else zone

    def source(self, groupes: list[tuple[list[dict], str]], pourcentages: bool = False) -> str:
        """Ce qui a servi à calculer un graphique. Un groupe : des postes (`outil`, `zone`) et la table de facteurs d'électricité
        employée, « ademe » (France : ADEME, ailleurs : EcoLogits) ou « ecologits » (la même source pour tous les pays)."""
        l, v = self.l, {k: x["utilisee"].split(" (")[0] for k, x in self.r["versions"].items()}
        postes = [p for ps, _ in groupes for p in ps]
        outils = [l(cle, v=v[k]) for cle, k, nom in (("src_api", "ecologits", "EcoLogits"), ("src_machine", "green_algorithms", "Green Algorithms"))
                  if any(p["outil"] == nom for p in postes)]
        zones = {p.get("zone") for ps, table in groupes if table == "ademe" for p in ps if p["outil"]}
        commune = any(table == "ecologits" for _, table in groupes)
        if "FRA" in zones:
            annee = self.r["archive"]["sources"]["base_carbone"]["mix_france"]["annee"]
            autres = "src_owid_mixte" if commune else "src_owid_autres" if zones - {"FRA", None} else None
            elec = [l("src_ademe", annee=annee)] + ([l(autres)] if autres else [])
        else:
            elec = [l("src_owid_tous" if commune else "src_owid")]
        return (l("src_graphique", outils=f" {l('et')} ".join(outils), elec=l.point_virgule.join(elec), annexe=l("s_hypotheses"))
                + (" " + l("src_pourcentages") if pourcentages else ""))

    def compares(self, h: dict) -> tuple[list[dict], str]:
        """Les postes que compare une ligne d'hébergement, actuels et alternatifs, et sa table de facteurs, pour `source`."""
        bilan = next((s["bilan"] for s in self.r["scenarios"] if s["id"] == h["etat"]), self.r["existant"])
        dit = next(x for x in self.sc["hebergements"] if x["id"] == h["id"])
        actuels = [p for p in bilan["postes"] if any(p["id"] == i or p["id"].startswith(i + ":") for i in dit["remplace"])]
        nouveaux = [{"outil": {"api": "EcoLogits", "calcul": "Green Algorithms"}.get(p["type"]), "zone": p.get("zone")} for p in dit["postes"]]
        return actuels + nouveaux, h.get("facteurs", "ademe")

    def pays_supposes(self) -> list[str]:
        """Le pays pèse souvent plus que tout le reste sur le CO2e ; quand personne ne l'a donné, le lecteur doit le savoir d'emblée."""
        l, zones = self.l, {}
        api = {p["id"] for p in self.sc["postes"] if p["type"] == "api" and not p.get("zone")}
        for p in self.r["existant"]["postes"]:
            if p["id"] in api and p.get("zone"):
                zones.setdefault(p["zone"], []).append(l.brut(p["libelle"]))
        monde = next((x["co2e_usage"] for x in self.r.get("pays") or [] if x["zone"] == "WOR"), None)
        return [l("e_pays", pays=self.pays(z), postes=", ".join(ps)) + (" " + l("e_pays_monde", x=l.plage(monde, "co2e")) if monde and z != "WOR" else "")
                for z, ps in zones.items()]

    def recommandation(self, contexte: str = "reco_jetons", decision: bool = False, plan_suit: bool = False) -> list[str]:
        l, r, reco = self.l, self.r, self.r["recommandation"]
        if reco["statut"] == "tranchée":
            g = next(x for x in r["leviers"] if x["id"] == reco["premier_levier"])["indicateurs"]["co2e_usage"]
            points = [l("reco_tranchee", levier=self.du_levier(reco["premier_levier"], "titre"), gain=l.pourcent(g["gain"]), solidite=l(g["solidite"])) + self.reserves(g)
                      + (" " + l("d_verifier", x=self.du_levier(reco["premier_levier"], "verification")) if decision and self.du_levier(reco["premier_levier"], "verification") else "")]
            if reco["scenario"]:
                gains = next(s for s in r["scenarios"] if s["id"] == reco["scenario"])["gains"]
                g = gains["indicateurs"]["co2e_usage"]
                points.append(l("reco_scenario", scenario=l(reco["scenario"]), gain=l.pourcent(g["gain"]), solidite=l(g["solidite"]))
                              + self.reserves(g, "reco_lecture_scenario" if reco.get("leviers_en_jetons") else "reco_lecture"))
                alourdis = list(dict.fromkeys(gains.get("transfert_impact", []) + [i for x in r["leviers"] if x["id"] in reco.get("leviers_avec_transfert", []) for i in x["transfert_impact"]]))
                if decision and alourdis:
                    points.append(l("d_transfert", x=l.point_virgule.join(l(i).lower() if i != "co2e_fab" else l(i) for i in alourdis)))
        else:
            points = [l("reco_non", motif=reco["motif"], mesure=reco["mesure"])]
        if reco.get("leviers_en_jetons") and not (plan_suit and reco["statut"] == "tranchée"):     # sinon, le plan d'action les détaille
            gains = {y["id"]: y["gain_jetons"] for x in r["exploratoire"] for y in x.get("leviers", [])}
            points += [l(contexte, levier=self.du_levier(i, "titre"), gain=l.pourcent(gains[i])) for i in reco["leviers_en_jetons"] if i in gains]
        return points

    def etat(self, h: dict) -> str:
        return self.l("etat_S") if h["etat"] == "S0" else self.l("etat_apres", s=h["etat"])

    def hebergements(self, tous: bool = True) -> list[tuple[str, str]]:
        """(libellé, verdict) de chaque hébergement ; un verdict par état quand il change. Sans `tous`, les options écartées sont omises."""
        sortie = []
        for i in dict.fromkeys(h["id"] for h in self.r["hebergements"]):
            ceux = [h for h in self.r["hebergements"] if h["id"] == i]
            if not tous and ceux[0]["verdict"] == "infaisable":
                continue
            unique = len({h["verdict"] for h in ceux}) == 1
            dit = self.l("v_" + ceux[0]["verdict"]) if unique else self.l.point_virgule.join(f"{self.l('v_' + h['verdict'])} ({self.etat(h)})" for h in ceux)
            sortie.append((self.l.brut(ceux[0]["libelle"]), dit))
        return sortie


def raconter_suivi(d: Document, lu: Lu) -> None:
    """Ce qui a changé depuis l'étude précédente : les sources d'un côté, l'usage de l'autre."""
    l, s = lu.l, lu.r["suivi"]
    date = lu.date(s["origine"]["genere_le"])
    d.annexe(l("s_suivi", date=date))
    lignes = [[l("suivi_" + k, date=date)] + [l.plage(s["totaux"][k].get(i), FAMILLE[i]) for i in ("energie", "co2e_usage")] for k in ("publie", "recalcule", "actuel")]
    effets = lambda cle: [lu.effet((s[cle] or {}).get(i)) for i in ("energie", "co2e_usage")]
    lignes += [[l("suivi_sources")] + effets("effet_sources"), [l("suivi_usage")] + effets("effet_usage")]
    if s["effet_volume"]:
        lignes += [[l("suivi_volume")] + [lu.effet(s["effet_volume"])] * 2, [l("suivi_par_unite", unite=lu.unite)] + effets("effet_par_unite")]
    d.table([l("evolution"), l("energie"), l("co2e_usage")], lignes, (1, 2))
    d.para(l("suivi_note"), "note")
    d.liste([l("suivi_" + k, x=", ".join(l.brut(x) for x in s["postes_" + k])) for k in ("ajoutes", "retires") if s["postes_" + k]] + [l.brut(x) for x in s["alertes"]])


def resumer_suivi(lu: Lu, alertes: bool = False) -> list[str]:
    """L'évolution en une phrase, et les réserves si `alertes` : la note de décision se lit sans le rapport."""
    s = lu.r.get("suivi")
    if not s:
        return []
    reserves = [lu.l.brut(x) for x in s["alertes"]] if alertes else []
    if not s["effet_usage"] or not s["effet_sources"]:
        return [lu.l("suivi_impossible", date=lu.date(s["origine"]["genere_le"]))] + reserves
    return reserves + [lu.l("suivi_synthese", date=lu.date(s["origine"]["genere_le"]), usage=lu.effet(s["effet_usage"]["co2e_usage"]), sources=lu.effet(s["effet_sources"]["co2e_usage"]))]


def rediger(r: dict, code: str) -> Document:
    lu = Lu(r, code)
    l, sc, unite, volume, du_levier, libelles, etat = lu.l, lu.sc, lu.unite, lu.volume, lu.du_levier, lu.libelles, lu.etat
    d, uf = Document(l), sc["unite_fonctionnelle"]
    d.hors_resume = {l(x) for x in ("s_plan", "s_annexes", "s_comprendre", "s_hypotheses", "s_methode", "s_licences")}
    noms = lambda ids: ", ".join(f"« {du_levier(i, 'titre')} »" if code == "fr" else f"“{du_levier(i, 'titre')}”" for i in ids)
    b0, reco = r["existant"], r["recommandation"]
    commentaires = sc.get("commentaires", {})

    groupes, avec_api = plan.trier(lu), any(p["outil"] == "EcoLogits" for p in b0["postes"])
    titre = lambda x: l(x) + (l("hors_lecture") if avec_api and x.startswith("gain_") else "")
    d.titre(1, l("titre", nom=sc["application"]["nom"]))
    d.para(l("rejeu" if r.get("rejeu") else "genere", date=lu.date(r["genere_le"])), "note")
    if (sc.get("validation") or {}).get("signature") != signature(sc):
        d.para(l("non_validees"), "fort")

    # L'essentiel : tient sur un écran ou deux, sans renvoyer aux annexes
    d.titre(2, l("s_essentiel"))
    voiture = r["archive"]["sources"]["base_carbone"].get("voiture")
    d.cles(lu.chiffres_cles(voiture))
    if not b0["hors_manquants"]:
        d.para(lu.total())
    if en_tete := lu.lecture_domine():
        d.para(lu.lecture()[0], "encart")
    d.prose(l.brut(commentaires.get("synthese")))
    d.titre(3, l("e_faire"))
    besoin = " ".join(l.brut(sc.get("besoin")).split())
    d.liste(([l("e_besoin", x=besoin)] if besoin else []) + lu.recommandation(plan_suit=True) + [l("heb_synthese", libelle=x, verdict=v) for x, v in lu.hebergements(tous=False)] + resumer_suivi(lu))
    pesants = sorted((p for p in b0["postes"] if p["co2e_usage"] and p["co2e_usage"][1]), key=lambda p: -p["co2e_usage"][1])
    if len(pesants) > 1:
        d.graphique(l("e_postes"), barres(l, [(p["libelle"], p["co2e_usage"], None) for p in pesants], "co2e"), lu.source([(pesants, "ademe")]))
    ok = [s for s in r["scenarios"] if s["bilan"]["hors_manquants"]]
    if len(ok) > 1:
        gain = lambda s: s.get("gains", {}).get("indicateurs", {}).get("co2e_usage", {}).get("gain")
        nom = lambda s: l("e_gain", scenario=l(s["id"]), gain=l.pourcent(gain(s))) if gain(s) else l(s["id"])
        d.graphique(l("e_scenarios"), barres(l, [(nom(s), s["bilan"]["hors_manquants"]["co2e_usage"], None) for s in ok], "co2e"),
                    lu.source([([p for s in ok for p in s["bilan"]["postes"]], "ademe")], any(gain(s) and s["gains"]["facteurs"] == "ecologits" for s in ok)))
    d.titre(3, l("e_hors"))
    points = [l("poste_non_estime", poste=p["libelle"], raison=p["raison"]) for p in b0["postes"] if p["outil"] is None]
    points += lu.reserves_dites()
    if avec_api:
        points += [l("e_incomplet"), *([] if en_tete else lu.lecture()), *lu.pays_supposes()]
        # Un poste marginal n'a pas sa place ici, même s'il lit beaucoup plus qu'il n'écrit.
        seuil = 0.05 * max((p["co2e_usage"][1] for p in pesants), default=0)
        comptent = {p["id"] for p in pesants if p["co2e_usage"][1] >= seuil}
        ratios = [(x["ratio_entree_sortie"][0], x) for x in r["exploratoire"] if x.get("ratio_entree_sortie") and x["poste"] in comptent]
        if ratios and max(ratios, key=lambda x: x[0])[0] >= 10:
            x = max(ratios, key=lambda x: x[0])[1]
            points.append(l("entree_domine", poste=libelles[x["poste"]], ratio=l.bornes(x["ratio_entree_sortie"])))
    if any(p["co2e_fab"] for p in b0["postes"]):
        points.append(l("e_fabrication"))
    d.liste(points)
    d.para(f"{l('encart_titre')} : {l('encart')}" if code == "fr" else f"{l('encart_titre')}: {l('encart')}", "encart")
    if voiture and b0["hors_manquants"] and not b0["manquants"]:
        d.para(l("c_voiture_note", annee=voiture["annee"], valeur=l.nombre(voiture["valeur"], 3)) + (" " + l("c_sans_lecture") if avec_api else ""), "note")
    if commentaires.get("allegation"):
        d.titre(2, l("s_allegation"))
        d.prose(l.brut(commentaires["allegation"]))

    # Plan d'action
    if groupes["faire"] or groupes["essayer"]:
        d.titre(2, l("s_plan"))
        n = plan.premiere(groupes)
        d.para(l("plan_note") + (" " + l("plan_commande", n=n) if n else ""))
        d.copier(plan.ecrire(lu, premiere_mesure(lu, relevable=True)), l("plan_copier_tout"))
        for groupe, modele in (("faire", "p_action"), ("essayer", "p_essai")):
            if groupe == "essayer" and groupes[groupe]:
                d.titre(3, l("p_essayer_titre"))
                d.para(l("p_essayer"))
            for n, a in enumerate(groupes[groupe], 1):
                resume = "{}{deux}{}. {}{deux}{}.".format(l("p_gain_titre"), a["gain"], l("effort"), a["effort"], deux=" : " if code == "fr" else ": ")
                d.action(str(n) if groupe == "faire" else l(modele, n=n), a["titre"], resume,
                         [(l("p_pourquoi"), a["pourquoi"]), (l("p_ou"), ", ".join(a["fichiers"]) or (l("p_sans_code") if a["sans_code"] else "")), (l("p_changement" if a["changement"] else "p_constat"), a["changement"] or a["constat"]),
                          (l("p_transfert"), a["transfert"]), (l("plan_verifier"), a["accepter"][0] if a["accepter"] else "")],
                         plan.fiche(lu, a, l(modele, n=n)))

    # Annexes
    d.titre(2, l("s_annexes"))
    d.para(l("annexes_note"))
    d.annexe(l("s_comprendre"))
    d.liste(l("lexique").splitlines())
    d.titre(3, l("reflexes_titre"))
    d.liste(l("reflexes").splitlines())
    d.para(l("reflexes_lire"), "note")
    alertes = list(dict.fromkeys(l.brut(a) for a in r["avertissements_sources"] + r["alertes"]))
    if alertes:
        d.annexe(f"{l('avertissements')} ({len(alertes)})")
        d.liste(alertes)
    if r.get("suivi"):
        raconter_suivi(d, lu)

    # Besoin et périmètre
    d.annexe(l("s_perimetre"))
    d.para(l.brut(sc["application"].get("description")))
    if sc.get("besoin"):
        d.titre(3, l("besoin"))
        d.prose(l.brut(sc["besoin"]))
        d.titre(3, l("perimetre"))
    d.para(l.brut(uf.get("libelle")) + f" ({l.bornes(volume, 3)} {l('volume_an', unite=unite)}).")
    per = sc.get("perimetre", {})
    lignes = [l("inclus", x=x) for x in per.get("inclus", [])]
    lignes += [l("exclus", x=f"{l.brut(x.get('element'))}. {l.brut(x.get('raison'))}" if isinstance(x, dict) else l.brut(x)) for x in per.get("exclus", [])]
    if avec_api:
        lignes.append(l("incomplet"))
    # Une ligne par zone et par avertissement, avec tous les postes ou modèles concernés.
    api, zones, avertis = {p["id"] for p in sc["postes"] if p["type"] == "api" and not p.get("zone")}, {}, {}
    for p in b0["postes"]:
        if p["id"] in api and p.get("zone"):
            zones.setdefault(p["zone"], []).append(p["libelle"])
    for cle, a in r["archive"]["ecologits"]["appels"].items():
        for w in a.get("avertissements", []):
            avertis.setdefault(w, {})[cle.split("|")[1]] = True
    lignes += [l("zones_supposees", zone=z, postes=", ".join(l.brut(x) for x in ps)) for z, ps in zones.items()]
    lignes += [l("avert_modele", poste=", ".join(ms), quoi=l(AVERTISSEMENTS[w]) if w in AVERTISSEMENTS else w) for w, ms in avertis.items()]
    d.liste(lignes)

    # Existant
    d.annexe(l("s_resultats"))
    lignes = [[p["libelle"], p["outil"] or "–"] + [l.plage(p[i], FAMILLE[i]) for i in COLONNES] for p in b0["postes"]]
    lignes += [[l("sous_total", outil=o), ""] + ["" if i not in v else l.plage(v[i], FAMILLE[i]) for i in COLONNES] for o, v in b0["sous_totaux"].items()]
    lignes.append([l("total"), ""] + [(l.plage(b0["total"][i], FAMILLE[i]) if b0["total"] else l("non_estime")) if i in ("energie", "co2e_usage") else "–" for i in COLONNES])
    d.table([l("poste"), l("outil")] + [l(i) for i in COLONNES], lignes, range(2, 8))
    d.para(l("regle_total"), "note")
    pays = r.get("pays") or []
    if len(pays) > 2:
        connu = lu.pays
        d.graphique(l("g_pays"), barres(l, [(l("pays_actuel", pays=connu(x["zone"])) if x["actuelle"] else connu(x["zone"]), x["co2e_usage"], None) for x in pays], "co2e"),
                    lu.source([(b0["postes"], "ecologits")]))
        d.table([l("zone"), l("co2e_usage")], [[connu(x["zone"]), l.plage(x["co2e_usage"], "co2e")] for x in pays], (1,))
        d.para(l("pays_note"), "note")

    # Scénarios
    if len(r["scenarios"]) > 1:
        d.annexe(l("s_scenarios"))
        lignes = []
        for s in r["scenarios"]:
            h, g = s["bilan"]["hors_manquants"], s.get("gains", {})
            i = g.get("indicateurs", {})
            lignes.append([l(s["id"]), l.plage(h.get("energie"), "energie"), l.plage(h.get("co2e_usage"), "co2e")] +
                          (["–"] * 4 if not i else [l.pourcent(i["energie"]["gain"]), l.pourcent(i["co2e_usage"]["gain"]), l(i["co2e_usage"]["solidite"]),
                                                    ", ".join(l(x) for x in g["transfert_impact"]) or "–"]))
        # Un scénario dont les seuls leviers portent sur l'entrée n'a pas de gain en énergie : le dire plutôt que l'omettre.
        connus = {s["id"] for s in r["scenarios"]}
        lignes += [[l(s["id"])] + ["–"] * 4 + [l("en_jetons"), "–"] for s in r["jetons_scenarios"] if s["id"] not in connus]
        lignes.sort(key=lambda x: x[0])
        d.table([titre(x) for x in ("scenario", "energie", "co2e_usage", "gain_energie", "gain_co2e", "solidite", "transfert")], lignes, (1, 2, 3, 4))
        d.para(l("cumul_note"), "note")
        if avec_api:
            d.para(l("cumul_lecture"), "note")
        if len(r["cascade"]) > 1 and b0["hors_manquants"]:
            base = b0["hors_manquants"]
            d.graphique(l("g_cascade"), barres(l, [(l("S0"), base["co2e_usage"], None)] + [(f"{x['scenario']} · {du_levier(x['levier'], 'titre')}", x["co2e_usage"], None)
                                                                                   for x in r["cascade"] if x.get("co2e_usage")], "co2e"),
                        lu.source([([p for s in r["scenarios"] for p in s["bilan"]["postes"]], "ademe")]))
            d.table([l("cascade_apres"), l("energie"), l("co2e_usage")], [[du_levier(x["levier"], "titre"), l.plage(x.get("energie"), "energie"), l.plage(x.get("co2e_usage"), "co2e")]
                                                                  for x in r["cascade"]], (1, 2))
            d.para(l("cascade_note"), "note")
        d.titre(3, l("volumes_titre"))
        cles = list(r["scenarios"][0]["volumes"])
        d.table([l("scenario")] + ["× " + l.nombre(float(v)) for v in cles],
                [[l(s["id"])] + [l.plage(s["volumes"][v].get("co2e_usage"), "co2e") for v in cles] for s in r["scenarios"]], range(1, len(cles) + 1))
        d.para(l("volumes_note"), "note")
        lignes = []
        for s in r["scenarios"][1:]:
            x = s.get("seuil_annulation", {}).get("co2e_usage", [None, None])
            if x[0] is None or x[0] > 5:
                continue
            lignes.append(l("rebond", scenario=l(s["id"]), seuil=l.pourcent(x)) if x[1] and x[1] <= 5
                          else l("rebond_min", scenario=l(s["id"]), seuil=l.pourcent([x[0]] * 2)))
        d.liste(lignes)

    # Recommandations
    if r["leviers"]:
        d.annexe(l("s_reco"))
        d.prose(l.brut(commentaires.get("recommandations")))
        d.liste(([l("reco_verifier", leviers=noms(reco["leviers_a_verifier"]))] if reco.get("leviers_a_verifier") else []) +
                ([l("reco_transfert", leviers=noms(reco["leviers_avec_transfert"]))] if reco.get("leviers_avec_transfert") else []))
        d.titre(3, l("feuille_route"))
        lignes = []
        for x in r["leviers"]:
            g = x.get("indicateurs", {}).get("co2e_usage", {})
            lignes.append([f"{x['scenario']} · {du_levier(x['id'], 'titre')}", l.pourcent(g.get("gain")), l(g["solidite"]) if g else l.brut(x["impossible"]),
                           ", ".join(l(i) for i in x.get("transfert_impact", [])) or "–", l(du_levier(x["id"], "effort") or "moyen"),
                           f"{l(x['nature'])}. {l.brut(x.get('source'))}", du_levier(x["id"], "risque_qualite") or "–", du_levier(x["id"], "verification") or "–",
                           du_levier(x["id"], "reference") or "–"])
        d.table([titre(x) for x in ("levier", "gain_co2e", "solidite", "transfert", "effort", "base", "risque", "verification", "reference")], lignes, (1,))
        d.titre(3, l("matrice"))
        niveaux = ("robuste", "probable", "incertain")
        d.table([l("effort")] + [l(n) for n in niveaux],
                [[l(f)] + [l.point_virgule.join(du_levier(x["id"], "titre") for x in r["leviers"] if (du_levier(x["id"], "effort") or "moyen") == f
                                     and x.get("indicateurs", {}).get("co2e_usage", {}).get("solidite") == n) or l("matrice_vide") for n in niveaux]
                 for f in ("faible", "moyen", "fort")])
        d.para(l("solidite_note"), "note")

    # Cloud ou local
    if not r["hebergements"]:
        d.annexe(l("s_hebergement"))
        d.para(l("heb_aucun") + (" " + l.brut(commentaires["hebergement"]) if commentaires.get("hebergement") else ""))
    if r["hebergements"]:
        d.annexe(l("s_hebergement"))
        lignes, entiers, notes = [], [], {}
        for h in r["hebergements"]:
            if h["verdict"] == "infaisable" and h["etat"] != "S0":
                continue
            i = h.get("indicateurs", {})
            detail = lambda k, f: "–" if k not in i else f"{l.plage(i[k]['alternatif'], f)} / {l.plage(i[k]['actuel'], f)}"
            nom = f"{h['id']} · {l.brut(h['libelle'])}"
            if h.get("raison") or h.get("ecart_qualite"):
                notes[nom] = l.brut(h.get("raison") or h["ecart_qualite"])
            if h.get("application"):
                entiers.append([nom, etat(h), l.plage(h["application"]["energie"], "energie"), l.plage(h["application"]["co2e_usage"], "co2e")])
            lignes.append([nom, etat(h), l("v_" + h["verdict"]), detail("energie", "energie"), detail("co2e", "co2e")])
        d.table([l("hebergement"), l("etat"), l("verdict"), f"{l('energie')} ({l('alternative').lower()} / {l('actuel').lower()})", l("co2e_tout")], lignes, (3, 4))
        d.liste([f"{n}{' : ' if code == 'fr' else ': '}{x}" for n, x in notes.items()])
        for n in dict.fromkeys(h["etat"] for h in r["hebergements"]):
            ceux = [h for h in r["hebergements"] if h["etat"] == n and (x := h.get("indicateurs", {}).get("co2e", {})).get("alternatif") and x.get("actuel")]
            if ceux:
                x = ceux[0]["indicateurs"]["co2e"]
                d.graphique(l("g_heb", etat=etat(ceux[0])), barres(l, [(l("actuel"), x["actuel"], x.get("actuel_avec_entree_haut"))] +
                                                                [(l.brut(h["libelle"]), h["indicateurs"]["co2e"]["alternatif"],
                                                                  h["indicateurs"]["co2e"].get("alternatif_avec_entree_haut")) for h in ceux], "co2e"),
                            lu.source([lu.compares(h) for h in ceux]))
        d.para(l("heb_note"), "note")
        if len(sc["postes"]) > 1 and entiers:
            d.titre(3, l("app_entiere"))
            d.table([l("hebergement"), l("etat"), l("energie"), l("co2e_usage")], entiers, (2, 3))
        emis = next((h["fabrication_deja_emise"] for h in r["hebergements"] if h.get("fabrication_deja_emise")), None)
        if emis:
            d.para(l("deja_emise", libelle=l("actuel"), fab=l.plage(emis, "co2e")))
        d.liste([l("deja_emise_alt", libelle=l.brut(h["libelle"]), fab=l.plage(h["fabrication_deja_emise_alternative"], "co2e"))
                 for h in {h["id"]: h for h in reversed(r["hebergements"]) if h.get("fabrication_deja_emise_alternative")}.values()])
        chiffres = [h for h in r["hebergements"] if h.get("indicateurs")]
        if chiffres:
            d.titre(3, l("heb_autres"))
            paire = lambda x, f: " / ".join(l.plage(v, f) if v else l("non_estime") for v in reversed(x))
            cotes = f" ({l('alternative').lower()} / {l('actuel').lower()})"
            d.table([l("hebergement"), l("etat"), l("heb_eau") + cotes, l("heb_metaux")],
                    [[l.brut(h["libelle"]), etat(h), paire(h["eau"], "eau"), paire(h["metaux"], "metaux")] for h in chiffres], (2, 3))
            d.para(l("heb_autres_note"), "note")
        if any(h["verdict"] == "non concluant" for h in r["hebergements"]):
            d.para(l("heb_non"))
        avec = [h for h in r["hebergements"] if h.get("bascule") and h["etat"] == r["hebergements"][-1]["etat"]]
        if avec:
            d.titre(3, l("b_titre"))
            lignes = []
            for h in avec:
                for k, b in h["bascule"].items():
                    n = {"alt": l.brut(h["libelle"]), "ind": l("ind_" + k), "unite": unite}
                    if b["cas"] in ("seuil", "pas de seuil garanti"):
                        n |= {x: l.nombre(y) if y else "" for x, y in zip(("bas", "haut"), b["seuil"])}
                    t = l({"seuil": "b_seuil", "pas de seuil garanti": "b_garanti", "jamais": "b_jamais", "pas avec une unité": "b_unite",
                           "volume sans effet": "b_volume"}.get(b["cas"], "b_fab"), **n)
                    if b.get("facteur_equilibre") and b["facteur_equilibre"][1] < 20 * b["facteur_equilibre"][0]:
                        t += " " + l("b_facteur", bas=l.nombre(1000 * b["facteur_equilibre"][0]), haut=l.nombre(1000 * b["facteur_equilibre"][1]))
                    lignes.append(t)
            d.liste(lignes)
            for h in avec:
                b = h["bascule"].get("co2e", {})
                if b.get("fixe_annuel", [0, 0])[1]:
                    d.graphique(l("g_bascule", alt=l.brut(h["libelle"])), courbe(l, b, volume, unite), lu.source([lu.compares(h)]))

    # Exploratoire
    if r["exploratoire"]:
        d.annexe(l("s_entree"))
        d.para(l("entree_note"))
        lignes = []
        for x in r["exploratoire"]:
            nom = libelles[x["poste"]]
            if x.get("energie"):
                t = l("entree_ligne", poste=nom, energie=l.plage(x["energie"], "energie"), sortie=l.plage(x["sortie"], "energie"),
                      ratio=l.bornes(x["ratio_entree_sortie"]) if x.get("ratio_entree_sortie") else "–")
            else:
                t = l("entree_absent", poste=nom, statut=l(x["statut"]))
            if x.get("jetons"):
                t += " " + l("entree_jetons", jetons=l.jetons(x["jetons"]))
            for y in x.get("leviers", []):
                t += " " + l("entree_levier", levier=du_levier(y["id"], "titre"), gain=l.pourcent(y["gain_jetons"]), jetons=l.jetons(y["jetons"]))
                t += " " + l("entree_levier_energie", energie=l.plage(y["energie"], "energie")) if y["energie"] else ""
            lignes.append(t)
        d.liste(lignes)
        if len(r["jetons_scenarios"]) > 1:
            d.table([l("scenario"), l("jetons_neufs"), l("jetons_gain")],
                    [[l(x["id"]), l.jetons(x["jetons"]), l.pourcent(x["gain"]) if x["gain"] else "–"] for x in r["jetons_scenarios"]], (1, 2))
            d.para(l("jetons_note"), "note")
        x = r.get("avec_lecture")
        if x and x["scenarios"][0]["total"]:
            d.titre(3, l("lecture_titre"))
            d.table([l("scenario"), l("energie"), l("co2e_usage"), l("gain_co2e")],
                    [[l(s["id"])] + ([l.plage(s["total"][i], FAMILLE[i]) for i in ("energie", "co2e_usage")] if s["total"] else [l("non_estime")] * 2)
                     + [l.pourcent(s["gains"]["co2e_usage"]) if s["gains"] else "–"] for s in x["scenarios"]], (1, 2, 3))
            seuls = {y["id"]: y.get("indicateurs", {}).get("co2e_usage", {}).get("gain") for y in r["leviers"]}
            d.table([l("levier"), l("gain_sans_lecture"), l("gain_avec_lecture")],
                    [[du_levier(y["id"], "titre"), l.pourcent(seuls.get(y["id"])), l.pourcent(y["gains"]["co2e_usage"]) if y["gains"] else "–"] for y in x["leviers"]], (1, 2))
            d.para(l("lecture_note"), "note")
        d.para(l("entree_mesure"), "note")

    # Hypothèses et sensibilité
    d.annexe(l("s_hypotheses"))
    if (accord := r["scenario"].get("validation")) and accord.get("signature") == signature(r["scenario"]):
        d.para(l("entrees_validees", par=accord.get("par", ""), le=accord.get("le", "")))
    n = lambda x: l.nombre(x, 4)
    d.table([l(x) for x in ("hypothese", "bas", "haut", "unite", "qualite_h", "source", "date")],
            [[h["nom"], n(h["bas"]), n(h["haut"]), h["unite"], l(h["qualite"]) if h["qualite"] in l.textes else h["qualite"], l.brut(h["source"]), h["date"]] for h in r["hypotheses"]], (1, 2))
    d.annexe(l("s_sensibilite"))
    if r["sensibilite"]:
        d.para(l("sens_note"))
        d.table([l(x) for x in ("hypothese", "bas", "haut", "effet_energie", "effet_co2e")],
                [[h["hypothese"].replace("modele:", ""), *(("–", "–") if h["hypothese"].startswith("modele:") else (n(h["bas"]), n(h["haut"]))),
                  l.pourcent([h["energie"]] * 2), l.pourcent([h["co2e_usage"]] * 2)] for h in r["sensibilite"]], (1, 2, 3, 4))
    else:
        d.para(l("sens_aucune"))

    # Méthode, versions, licences
    d.annexe(l("s_methode"))
    d.liste([l(x) for x in ("m_api", "m_ga", "m_fab", "m_gain", "m_train")])
    d.titre(3, l("f_titre"))
    g = lambda x: "–" if x is None else l.nombre(1000 * x, 3)
    d.table([l(x) for x in ("zone", "retenu", "ecologits", "ademe")], [[f["zone"], g(f["retenu"]), g(f["ecologits"]), g(f["ademe"])] for f in r["facteurs_electricite"]], (1, 2, 3))
    d.para(l("f_note"), "note")
    for f in r["facteurs_electricite"]:
        if x := f.get("estimation"):
            d.para(l("f_estimation", annee=x["annee"], base=f["annee"], valeur=g(x["valeur"]), sortante=x["sortante"], jusqu_a=x["jusqu_a"],
                     ecart=l.pourcent([x["valeur"] / f["ademe"] - 1] * 2)), "note")
    d.annexe(l("s_versions"))
    titres = {"ecologits": "EcoLogits", "green_algorithms": "Green Algorithms", "base_carbone": "Base Carbone (ADEME)"}
    d.table([l(x) for x in ("v_source", "v_utilisee", "v_validee", "v_ecart")],
            [[titres[k], v["utilisee"], v["validee"], (l("ecart_inconnu") if v["ecart"] is None else l.pourcent([v["ecart"]] * 2)) + (f" ({l('rupture')})" if v["rupture"] else "")]
             for k, v in r["versions"].items()])
    src = r["archive"]["sources"]
    bc = src["base_carbone"]
    api = bc.get("mix_api_ouverte", bc["mix_france"])
    origine = {"incubateur": "v_incubateur", "export officiel": "v_export"}.get(bc.get("origine"), "v_api")
    d.para(l("v_lu", date=src["lu_le"][:10], annee=bc["mix_france"]["annee"], ga_date=src["green_algorithms"].get("date") or "–",
             origine=l(origine, ademe=bc.get("version_api", bc["version"]), ademe_date=bc.get("date") or "–", annee_api=api["annee"],
                       valeur_api=g(api["valeur"]), date_incubateur=bc.get("date_incubateur") or "–")), "note")
    d.titre(3, l("registre"))
    d.liste([f"{x['titre']}, {x['date']}. {x['url']}" for x in r["registre"]])
    d.annexe(l("s_licences"))
    d.para(l("lic_note"))
    sep = " : " if code == "fr" else ": "
    d.liste([". ".join(x.rstrip(".") for x in (
        f"{l.attribut(a, 'titre')}, {a['auteurs']}", f"{l('lic_licence')}{sep}{l.attribut(a, 'licence')}" + (f" ({a['licence_url']})" if a["licence_url"] else ""), a["url"],
        f"{l('lic_citation')}{sep}{l.attribut(a, 'citation')}", f"{l('lic_usage')}{sep}{l.attribut(a, 'usage')}",
        f"{l('lic_modifs')}{sep}{l.attribut(a, 'modifications')}")) + "." for a in r["attributions"]])
    return d


def premiere_mesure(lu: Lu, relevable: bool = False) -> str | None:
    """L'hypothèse la plus influente, en mots ; None si aucune n'est une plage. `relevable` : seulement ce que l'application peut mesurer."""
    noms = [x["hypothese"] for x in lu.r["sensibilite"] if not (relevable and x["hypothese"].startswith("modele:"))]
    if not noms:
        return None
    nom = noms[0]
    if nom.startswith("modele:"):
        return lu.l("q_modele", poste=nom.rpartition("/")[2])
    poste, _, champ = nom.rpartition(".")
    return lu.l("q_" + champ, poste=lu.libelles.get(poste, poste)) if "q_" + champ in lu.l.textes else nom


def decider(r: dict, code: str) -> Document:
    """Note d'une à deux pages pour qui décide : élus, direction, achats. Les mêmes chiffres que le rapport, sans la méthode."""
    lu = Lu(r, code)
    l, sc, b = lu.l, lu.sc, r["existant"]
    d, uf, commentaires = Document(l), sc["unite_fonctionnelle"], sc.get("commentaires", {})
    types = {p["type"] for p in sc["postes"]} | ({"api"} if any(p["outil"] == "EcoLogits" for p in b["postes"]) else set())
    d.titre(1, l("d_titre", nom=sc["application"]["nom"]))
    d.para(l("d_intro", date=lu.date(r["genere_le"])), "note")
    d.titre(2, l("d_service"))
    d.para(f"{l.brut(uf.get('libelle'))} ({l.bornes(lu.volume, 3)} {l('volume_an', unite=lu.unite)}).")
    d.prose(l.brut(sc.get("besoin")))

    d.titre(2, l("d_decisions"))
    d.prose(l.brut(commentaires.get("decision")))
    heb = [l("d_heb", libelle=x, verdict=v) for x, v in lu.hebergements(tous=False)]
    d.liste(lu.recommandation("d_contexte", decision=True) + heb)
    if heb:
        d.para(l("d_heb_note"))
    d.para(l("d_mots"), "note")

    d.titre(2, l("d_sait"))
    d.para(lu.total(), "fort")
    d.liste([l("d_eau", x=l.plage(v["eau"], "eau"), outil=o) for o, v in b["sous_totaux"].items() if v.get("eau")]
            + ([l("d_zone", x=", ".join(zones))] if (zones := sorted({p["zone"] for p in b["postes"] if p["outil"] == "EcoLogits" and p.get("zone")})) else [])
            + resumer_suivi(lu, alertes=True))

    d.titre(2, l("d_sait_pas"))
    mesure = premiere_mesure(lu)
    d.liste(([l("d_incomplet"), *lu.lecture(), l("incomplet")] if "api" in types else [])
            + [l("poste_non_estime", poste=p["libelle"], raison=p["raison"]) for p in b["postes"] if p["outil"] is None]
            + ([l("d_mesure", quoi=mesure)] if mesure else []))

    d.titre(2, l("d_avant"))
    v, x = list(r["scenarios"][0]["volumes"].items())[-1]
    d.liste([l("d_besoin")] + ([l("d_volume", v=l.nombre(float(v)), co2e=l.plage(x["co2e_usage"], "co2e"))] if x and float(v) > 1 else []) + [l("d_qualite")])

    d.titre(2, l("d_questions"))
    q = json.loads((ASSETS / "questions.json").read_text(encoding="utf-8"))
    d.table([l("d_question"), l("d_change"), l("d_clause")],
            [[l.brut(x["question"]), l.brut(x["change"]), ", ".join(x["clauses"]) or l("d_hors")] for x in q["questions"] if x["si"] in types | {"toujours"}])
    d.para(l("d_attribution", **{k: q["source"][k] for k in ("titre", "auteurs", "licence", "licence_url", "url")}), "note")
    d.para(l("d_reen"), "note")
    d.para(f"{l('encart_titre')}{' : ' if code == 'fr' else ': '}{l('encart')}", "encart")
    return d


def main() -> int:
    sorties_utf8()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("resultat", type=Path, help="fichier produit par estimer.py")
    p.add_argument("--dossier", type=Path, default=Path("empreinte"), help="dossier des livrables, créé au besoin (par défaut : empreinte, dans le dossier courant)")
    p.add_argument("--langue", choices=("fr", "en"), help="par défaut, celle du scénario")
    p.add_argument("--decision", action="store_true", help="ajoute decision.md et decision.html, une note courte pour élus, direction et achats")
    p.add_argument("--resume", action="store_true", help="affiche aussi l'essentiel et les tableaux utiles à la réponse, sans ouvrir rapport.md")
    a = p.parse_args()
    try:
        r = lire_json(a.resultat)
        code = a.langue or r["scenario"].get("langue", "fr")
        code = code if code in ("fr", "en") else "en"
        d, nom_appli = rediger(r, code), r["scenario"]["application"]["nom"]
        a.dossier.mkdir(parents=True, exist_ok=True)
        lu = Lu(r, code)
        fichiers = {"rapport.md": d.markdown(), "rapport.html": d.html(d.l("titre", nom=nom_appli)),
                    "actions.md": plan.ecrire(lu, premiere_mesure(lu, relevable=True))}
        if a.decision:
            n = decider(r, code)
            fichiers |= {"decision.md": n.markdown(), "decision.html": n.html(n.l("d_titre", nom=nom_appli))}
        for nom, contenu in fichiers.items():
            (a.dossier / nom).write_text(contenu, encoding="utf-8")
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as x:
        print(f"Erreur : {dire(x)}", file=sys.stderr)
        return 1
    except KeyError as x:
        print(f"Erreur : champ {x} absent. Le fichier attendu est la sortie d'estimer.py (--sortie resultat.json).", file=sys.stderr)
        return 1
    print(json.dumps({"dossier": str(a.dossier.resolve()), "fichiers": list(fichiers), "a_completer": plan.manques(lu)}, ensure_ascii=False, indent=1))
    if a.resume:
        print("\n" + d.markdown(resume=True), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
