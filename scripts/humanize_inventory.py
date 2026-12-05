"""Inventaire en LECTURE SEULE du style humain des articles publies (aucun appel d'API, aucun fichier modifie).

Compte, pour chaque article, les criteres C1 a C9 de humanize_check.py, puis les classe :
  conforme    : tous les criteres passent
  retouche    : seuls des criteres « quelques phrases a changer » echouent (C4 formules, C5 structure, C6 fausse experience,
                C7 affirmations, C8 caracteres abimes)
  reecriture  : au moins un critere de fond echoue (C0 trop court, C1 voix, C2 rythme, C3 concret, C9 texte incoherent)

Usage : python scripts/humanize_inventory.py [--json chemin.json] [dossier ...]
        (par defaut : data/archive_posts et posts/ s'il existe)
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

from humanize_check import check_article, check_corpus, load_content, text_of

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DIRS = [PROJECT_ROOT / "data" / "archive_posts", PROJECT_ROOT / "posts"]
LIGHT = {"C4", "C5", "C6", "C7", "C8"}


def tier(codes: set[str]) -> str:
    if not codes:
        return "conforme"
    return "retouche" if codes <= LIGHT else "reecriture"


def inventory(dirs: list[Path]) -> list[dict]:
    files = sorted(f for d in dirs if d.is_dir() for f in d.glob("*.json"))
    contents = {f.name: load_content(f) for f in files}
    corpus = check_corpus(contents)
    rows = []
    for name, html in contents.items():
        rep = check_article(html)
        codes = set(rep.failures) | ({"C5"} if name in corpus else set())
        text = text_of(html)
        rows.append({
            "file": name,
            "html_chars": len(html),
            "text_chars": len(text),
            "words": len(text.split()),
            "tier": tier(codes),
            "codes": sorted(codes),
            "salad_words": rep.metrics.get("salad_words", 0),
        })
    return rows


def summary(rows: list[dict]) -> str:
    n = len(rows)
    by_tier = Counter(r["tier"] for r in rows)
    by_code = Counter(c for r in rows for c in r["codes"])
    words = sum(r["words"] for r in rows)
    salad = sum(r["salad_words"] for r in rows)
    lines = [
        f"ARTICLES {n} | CONFORMES {by_tier['conforme']} | RETOUCHE {by_tier['retouche']} | REECRITURE {by_tier['reecriture']}",
        "ECHECS PAR CRITERE (articles) : " + " ".join(f"{c}={by_code[c]}" for c in sorted(by_code)),
        f"MOTS {words} (moyenne {words // max(1, n)}) dont {salad} en passages incoherents ({100 * salad / max(1, words):.1f} %)",
    ]
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    out = None
    if "--json" in argv:
        i = argv.index("--json")
        out = Path(argv[i + 1])
        argv = argv[:i] + argv[i + 2:]
    dirs = [Path(a) for a in argv] or DEFAULT_DIRS
    rows = inventory(dirs)
    print(summary(rows))
    if out:
        out.write_text(json.dumps(rows, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
