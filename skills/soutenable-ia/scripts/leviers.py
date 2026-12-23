# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
# SPDX-License-Identifier: EUPL-1.2
# Auteur : Pascal Hoguet
"""Catalogue des leviers dans une seule langue, pour choisir. Lecture seule, sans réseau.

  uv run scripts/leviers.py                 en français
  uv run scripts/leviers.py --langue en     titres et explications en anglais

Le catalogue complet est assets/leviers.json. Titre, effort, risque pour la qualité et vérification se remplissent seuls dans
le rapport quand le levier du scénario garde l'identifiant du catalogue."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from sources import sorties_utf8

CATALOGUE = Path(__file__).resolve().parent.parent / "assets" / "leviers.json"


def fiche(x: dict, langue: str) -> str:
    lignes = [f"{x['id']} · {x['scenario']} · {x['titre'][langue]}",
              f"  condition : {x['condition']}",
              f"  pourquoi : {x['pourquoi'][langue]}",
              f"  effet : {json.dumps(x['effet'], ensure_ascii=False)} ; nature : {x['nature']} ; effort : {x['effort']}"]
    if x.get("ampleur"):
        lignes.append(f"  ampleur : {json.dumps(x['ampleur'], ensure_ascii=False)}")
    if x.get("note"):
        lignes.append(f"  note : {x['note'] if isinstance(x['note'], str) else x['note'][langue]}")
    return "\n".join(lignes)


def main() -> int:
    sorties_utf8()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--langue", choices=("fr", "en"), default="fr")
    a = p.parse_args()
    d = json.loads(CATALOGUE.read_text(encoding="utf-8"))
    print(d["lire_moi"], *(fiche(x, a.langue) for x in d["leviers"]), sep="\n\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
