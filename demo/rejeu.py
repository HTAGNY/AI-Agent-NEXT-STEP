"""Démo hors ligne de NEXT STEP : rejoue les réponses enregistrées du modèle, sans Ollama.

    python demo/rejeu.py                  # rejoue tous les scénarios
    python demo/rejeu.py 1_reussite       # rejoue un seul scénario
    python demo/rejeu.py --traces         # affiche aussi la trace complète
    python demo/rejeu.py --enregistrer    # refait l'enregistrement (Ollama requis)

Seules les réponses du modèle sont enregistrées. Garde-fous, routage, outils, contrôles et accord
humain sont exécutés pour de vrai par le code du projet. Rien n'est écrit dans les données de l'utilisateur.
"""
import argparse
import json
import sys
import tempfile
import types
from datetime import datetime
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE / "src"))

from orientation.llm import client  # noqa: E402
from orientation.services import memoire, preferences, profil  # noqa: E402
from orientation.workflow import graphe  # noqa: E402

DOSSIER = Path(__file__).parent
ENREGISTREMENT = DOSSIER / "enregistrement.json"


def isoler() -> None:
    """Sessions, mémoire et préférences vont dans un dossier temporaire."""
    tmp = Path(tempfile.mkdtemp(prefix="next_step_demo_"))
    profil.DOSSIER = tmp / "sessions"
    memoire.DB = tmp / "memoire.sqlite3"
    preferences.DB = tmp / "preferences.sqlite3"
    graphe.TRACES = tmp / "traces"


def charger_scenarios() -> list[dict]:
    return json.loads((DOSSIER / "scenarios_demo.json").read_text(encoding="utf-8"))


def jouer(scenario: dict) -> list[dict]:
    """Joue les tours d'un scénario et renvoie message, résultat, skill et trace de chacun."""
    tours = []
    for message in scenario["tours"]:
        final = graphe.traiter(f"demo-{scenario['id']}", message)
        tours.append({"message": message, "skill": final.get("skill"),
                      "resultat": final["resultat"], "trace": final["trace"]})
    return tours


def rejouer(scenario: dict) -> list[dict]:
    """Rejoue un scénario avec les réponses enregistrées, dans leur ordre d'origine."""
    reponses = iter(json.loads(ENREGISTREMENT.read_text(encoding="utf-8"))["reponses"][scenario["id"]])

    def chat_rejoue(**_):
        try:
            contenu = next(reponses)
        except StopIteration:
            raise RuntimeError("Le code demande un appel au modèle qui n'a pas été enregistré : "
                               "relancer python demo/rejeu.py --enregistrer") from None
        return types.SimpleNamespace(message=types.SimpleNamespace(content=contenu))

    ancien, client.chat = client.chat, chat_rejoue
    try:
        isoler()
        return jouer(scenario)
    finally:
        client.chat = ancien


def enregistrer() -> None:
    client.chat = None
    vrai_chat = client._get_chat()
    reponses, dossier_traces = {}, DOSSIER / "traces"
    dossier_traces.mkdir(exist_ok=True)
    for scenario in charger_scenarios():
        recues = []

        def chat_enregistre(**kwargs):
            rep = vrai_chat(**kwargs)
            recues.append(rep.message.content)
            return rep

        client.chat = chat_enregistre
        isoler()
        tours = jouer(scenario)
        reponses[scenario["id"]] = recues
        for tour in tours:   # comme dans traces/, un message refusé n'est pas conservé
            if tour["trace"][0].get("refus"):
                tour["message"] = "[message refusé : donnée sensible non enregistrée]"
        (dossier_traces / f"{scenario['id']}.json").write_text(
            json.dumps({"titre": scenario["titre"], "modele": client.MODELE, "tours": tours},
                       ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        print(f"{scenario['id']} : {len(recues)} appel(s) enregistré(s)", flush=True)
    ENREGISTREMENT.write_text(json.dumps(
        {"modele": client.MODELE, "date": datetime.now().strftime("%Y-%m-%d"), "reponses": reponses},
        ensure_ascii=False, indent=2), encoding="utf-8")


def afficher(scenario: dict, tours: list[dict], traces: bool) -> None:
    print(f"\n{'=' * 78}\n{scenario['titre']}\n{'=' * 78}")
    for t in tours:
        r = t["resultat"]
        print(f"\nÉtudiant : {t['message']}\n\nNEXT STEP [{t['skill'] or '-'} / {r['statut']}] :\n{r['texte']}")
        for source in r["sources"]:
            print(f"  source : {source}")
        print("  chemin :", " → ".join(e["nom"] for e in t["trace"] if e["type"] in ("noeud", "decision")))
        if traces:
            for e in t["trace"]:
                print("   ", json.dumps(e, ensure_ascii=False, default=str))


def main() -> None:
    parser = argparse.ArgumentParser(description="Démo hors ligne de NEXT STEP")
    parser.add_argument("scenarios", nargs="*", help="identifiants à rejouer (tous par défaut)")
    parser.add_argument("--traces", action="store_true")
    parser.add_argument("--enregistrer", action="store_true")
    args = parser.parse_args()
    if args.enregistrer:
        return enregistrer()
    connus = charger_scenarios()
    inconnus = set(args.scenarios) - {s["id"] for s in connus}
    if inconnus:
        parser.error(f"scénarios inconnus : {', '.join(sorted(inconnus))}")
    for s in connus:
        if not args.scenarios or s["id"] in args.scenarios:
            afficher(s, rejouer(s), args.traces)


if __name__ == "__main__":
    main()
