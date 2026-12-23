# /// script
# requires-python = ">=3.11"
# dependencies = ["ecologits>=0.12.0"]
# ///
# SPDX-License-Identifier: EUPL-1.2
# Auteur : Pascal Hoguet
"""Interroge EcoLogits (MPL-2.0, Samuel Rincé et Adrien Banse), installé depuis PyPI et appelé sans modification.

Lit une demande JSON sur l'entrée standard, rend du JSON. `estimer.py` lance ce script dans la version voulue ; à la main :
  echo '{"chercher": "mistral"}' | uv run scripts/appels_ecologits.py       modèles connus dont le nom contient « mistral »
  echo '{"appels": [{"cle": "a", "fournisseur": "mistralai", "modele": "mistral-medium-3.5"}]}' | uv run scripts/appels_ecologits.py

Un appel : cle, fournisseur, modele ; en option zone (code ISO à trois lettres), pue, eau_centre (L/kWh). Modèle ouvert :
fournisseur « ouvert », avec un nom Hugging Face connu d'EcoLogits, ou actifs et total en milliards de paramètres.
EcoLogits est affine en jetons de sortie : chaque appel rend `pente` (par jeton) et `fixe` (par requête), en [bas, haut].
"""
import difflib
import json
import sys
from importlib.metadata import version

INDICATEURS = ("energie", "co2e_usage", "eau", "metaux_usage", "co2e_fab", "metaux_fab")
PUE_OUVERT, EAU_OUVERT = [1.09, 1.56], [0.09, 0.999]
INTERNES = {"google": "google_genai", "ouvert": "huggingface_hub"}
PUBLICS = {v: k for k, v in INTERNES.items()}        # noms du scénario ; ceux d'EcoLogits sont acceptés aussi


def bornes(v) -> list:
    v = getattr(v, "value", v)
    return [float(v.min), float(v.max)] if hasattr(v, "min") else [float(v), float(v)]


class Refus(Exception):
    """Appel impossible à estimer : message en français et en anglais."""


def main() -> int:
    for flux in (sys.stdin, sys.stdout, sys.stderr):
        flux.reconfigure(encoding="utf-8")
    if "--help" in sys.argv or "-h" in sys.argv:
        print(__doc__)
        return 0
    from ecologits.electricity_mix_repository import electricity_mixes
    from ecologits.estimations import text_impacts
    from ecologits.impacts import llm
    from ecologits.model_repository import models
    from ecologits.tracers.utils import PROVIDER_CONFIG_MAP
    from ecologits.utils.range_value import RangeValue

    def plage(v):
        if not isinstance(v, (list, tuple)):
            return v
        return v[0] if v[0] == v[1] else RangeValue(min=v[0], max=v[1])

    demande = json.load(sys.stdin)
    if "chercher" in demande:
        motif = demande["chercher"].lower()
        json.dump([{"fournisseur": PUBLICS.get(m.provider.value, m.provider.value), "modele": m.name} for m in models.list_models()
                   if motif in m.name.lower()], sys.stdout, ensure_ascii=False, indent=1)
        return 0

    sortie = {"version": version("ecologits"), "appels": {}, "mix": {},
              "h100": {"co2e": llm.GPU_EMBODIED_IMPACT_GWP, "metaux": llm.GPU_EMBODIED_IMPACT_ADPE}}

    def mix(zone):
        f = electricity_mixes.find_electricity_mix(zone)
        if f is not None:
            sortie["mix"][zone] = {"co2e": f.gwp, "metaux": f.adpe, "eau": f.wue,
                                   "avertissements": [str(getattr(w, "code", w)) for w in f.warnings]}
        return f

    def traiter(a: dict) -> dict:
        a = {**a, "fournisseur": PUBLICS.get(a["fournisseur"], a["fournisseur"])}
        ouvert = a["fournisseur"] == "ouvert"
        interne = INTERNES.get(a["fournisseur"], a["fournisseur"])
        modele = models.find_model(interne, a["modele"]) if a.get("modele") else None
        if modele is None and not (ouvert and a.get("actifs")):
            if ouvert:
                raise Refus(f"Modèle ouvert « {a.get('modele')} » inconnu d'EcoLogits : donner « actifs » et « total », en "
                            "milliards de paramètres.", f"Open model “{a.get('modele')}” unknown to EcoLogits: provide “actifs” "
                            "and “total”, in billions of parameters.")
            noms = {m.name: PUBLICS.get(m.provider.value, m.provider.value) for m in models.list_models()}
            chez = [n for n, f in noms.items() if f == a["fournisseur"]]
            proches = ", ".join(difflib.get_close_matches(a["modele"], chez, 4, 0.5) or [f"{n} ({noms[n]})" for n in difflib.get_close_matches(a["modele"], noms, 4, 0.5)])
            raise Refus(f"Modèle « {a['modele']} » inconnu d'EcoLogits chez « {a['fournisseur']} »." + (f" Noms proches : {proches}." if proches else ""),
                        f"Model “{a['modele']}” unknown to EcoLogits for “{a['fournisseur']}”." + (f" Close names: {proches}." if proches else ""))
        zone, pue, eau = a.get("zone"), a.get("pue"), a.get("eau_centre")
        if ouvert:
            if not zone:
                raise Refus("Indiquer la « zone » électrique d'un modèle ouvert.", "Provide the electricity “zone” of an open model.")
            pue, eau = pue or PUE_OUVERT, eau or EAU_OUVERT
        else:
            reglages = PROVIDER_CONFIG_MAP[interne]
            zone = zone or reglages.datacenter_location
            pue, eau = pue or bornes(reglages.datacenter_pue), eau or bornes(reglages.datacenter_wue)
        p = modele.architecture.parameters if modele else None
        paire = lambda v: v if v is None or isinstance(v, list) else [v, v]
        actifs = paire(a.get("actifs")) or bornes(getattr(p, "active", p))
        total = paire(a.get("total")) or (bornes(getattr(p, "total", p)) if modele else actifs)
        f = mix(zone)
        if f is None:
            raise Refus(f"Zone électrique « {zone} » inconnue : code ISO à trois lettres attendu.",
                        f"Unknown electricity zone “{zone}”: three-letter ISO code expected.")
        alertes = []

        def calculer(jetons: int) -> dict:
            if ouvert:
                i = llm.compute_llm_impacts(plage(actifs), plage(total), jetons, f.adpe, f.pe, f.gwp, f.wue,
                                            plage(pue), plage(eau))
            else:
                i = text_impacts(f"{a['fournisseur']}/{a['modele']}", 0, jetons, provider=a["fournisseur"],
                                 datacenter_location=zone, datacenter_pue=plage(pue), datacenter_wue=plage(eau))
                if i.errors:
                    raise Refus(*["; ".join(str(e) for e in i.errors)] * 2)
                alertes[:] = [str(getattr(w, "code", w)) for w in i.warnings or []]
            valeurs = (i.energy, i.usage.gwp, i.usage.wcf, i.usage.adpe, i.embodied.gwp, i.embodied.adpe)
            return dict(zip(INDICATEURS, map(bornes, valeurs)))

        p1, p2, p3 = calculer(1000), calculer(2000), calculer(10000)
        pente = {k: [(p2[k][j] - p1[k][j]) / 1000 for j in (0, 1)] for k in INDICATEURS}
        fixe = {k: [p1[k][j] - 1000 * pente[k][j] for j in (0, 1)] for k in INDICATEURS}
        for k in INDICATEURS:
            for j in (0, 1):
                if abs(fixe[k][j] + 10000 * pente[k][j] - p3[k][j]) > 1e-6 * abs(p3[k][j]):
                    raise SystemExit(f"EcoLogits {sortie['version']} n'est plus affine en jetons de sortie ({k}).")
        return {"zone": zone, "pue": pue, "actifs": actifs, "total": total, "pente": pente, "fixe": fixe,
                "avertissements": alertes, "sources": list(modele.sources) if modele else []}

    for zone in demande.get("zones", []):
        mix(zone)
    for a in demande.get("appels", []):
        a.setdefault("cle", f"{a.get('fournisseur')}|{a.get('modele')}")
        try:
            sortie["appels"][a["cle"]] = traiter(a)
        except Refus as e:
            sortie["appels"][a["cle"]] = {"erreur": dict(zip(("fr", "en"), e.args))}
    json.dump(sortie, sys.stdout, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
