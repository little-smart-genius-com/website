"""Extraction pour l'essai de reecriture du corps des articles. Lecture seule sur le site ; n'ecrit que dans WORK.

Usage (depuis la racine du site ; WORK = dossier de travail hors depot) :
  python scripts/rewrite_extract.py --inventory --out WORK
        -> WORK/inventaire.json (slug, fichier, mots, palier conforme/retouche/reecriture, codes C0-C9, bloquants figes)
           et WORK/_cache_corpus.json (corpus reduit pour le C5 du portail) ; une ligne de resume
  python scripts/rewrite_extract.py --select-essai 10,10 [--exclude FICHIER] --out WORK
        -> WORK/selection.json : 10 « retouche » et 10 « reecriture » choisis sans hasard (tri par mots puis slug, prises a
           quantiles reguliers, au moins un article de plus de 3000 mots par palier s'il en existe) parmi les articles
           faisables (aucun echec C4/C6/C7/C8/C5 porte par le texte fige, texte fige <= 25 % des mots)
           --exclude : slugs a ecarter (un par ligne, ou liste JSON, ou selection.json d'un essai precedent)
  python scripts/rewrite_extract.py --slugs a,b,c --out WORK      (ou --from-selection)
        -> WORK/<slug>/ : avant.html (content exact, octet pour octet), avant.txt (texte lisible), source.json, figes.json,
           fiche_seo_avant.json, hors_perimetre.json (C6/C7 sur titre, excerpt, meta et reponses FAQ : information)
           Refus si avant.html existe deja et differe du content actuel (article deja injecte ?).
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import humanize_check as hc  # noqa: E402
import humanize_inventory as hinv  # noqa: E402
import rewrite_gate  # noqa: E402
import seo_sheet  # noqa: E402
from rewrite_common import (  # noqa: E402
    PROJECT_ROOT, archive_dir, articles_dir, find_json, load_json, readable_text, skeleton,
)

LONG_WORDS = 3000
FROZEN_SHARE_MAX = 0.25


# ── Faisabilite : ce que le texte fige impose deja au portail ─────────────────────────────────────

def frozen_blockers(content: str, dup_index: dict[str, set] | None = None, name: str = "") -> tuple[list[str], float]:
    """Criteres que la reecriture ne peut pas corriger (texte des titres, ancres et blocs figes) et part figee des mots."""
    sk = skeleton(content)
    frozen = " ".join(u.html for u in sk.units if u.kind in ("titre", "lien", "bloc"))
    text = hc.text_of(frozen)
    low = text.lower()
    out = []
    if hc._count_phrases(low, hc.BANNED_PHRASES):
        out.append("C4")
    if any(re.search(p, low) for p in hc.FAKE_EXPERIENCE) or hc.FAKE_TITLES.search(text):
        out.append("C6")
    if any(re.search(p, low) for p in hc.UNSUPPORTED):
        out.append("C7")
    if hc.REPLACEMENT_CHAR in frozen:
        out.append("C8")
    blocks = " ".join(u.html for u in sk.units if u.kind == "bloc")
    if dup_index is not None:
        for p in hc.paragraphs(blocks, with_links=False):
            if len(p.split()) >= hc.THRESHOLDS["dup_paragraph_words"] and dup_index.get(p.lower(), set()) - {name}:
                out.append("C5")
                break
    total = len(hc.text_of(content).split())
    share = len(hc.text_of(blocks).split()) / max(1, total)
    return out, round(share, 3)


# ── Inventaire ──────────────────────────────────────────────────────────────────────────────────

def run_inventory(work: Path, root=PROJECT_ROOT) -> list[dict]:
    seen: dict[str, dict] = {}
    original = hinv.load_content

    def recording_loader(path):  # meme lecture que humanize_check.load_content, en gardant le slug
        data = json.loads(Path(path).read_text(encoding="utf-8", errors="replace"))
        seen[Path(path).name] = data if isinstance(data, dict) else {}
        return data.get("content", "") if isinstance(data, dict) else str(data)

    hinv.load_content = recording_loader
    try:
        rows = hinv.inventory([archive_dir(root)])
    finally:
        hinv.load_content = original
    contents = {name: d.get("content", "") for name, d in seen.items()}
    dup_index: dict[str, set] = {}
    for name, html in contents.items():
        for p in hc.paragraphs(html, with_links=False):
            if len(p.split()) >= hc.THRESHOLDS["dup_paragraph_words"]:
                dup_index.setdefault(p.lower(), set()).add(name)
    out = []
    for r in rows:
        blockers, share = frozen_blockers(contents[r["file"]], dup_index, r["file"])
        if share > FROZEN_SHARE_MAX:
            blockers.append(f"texte fige {share:.0%}")
        out.append({"slug": seen[r["file"]].get("slug"), "fichier": r["file"], "mots": r["words"], "palier": r["tier"],
                    "codes": r["codes"], "bloquants_figes": blockers, "part_figee": share})
    work.mkdir(parents=True, exist_ok=True)
    (work / "inventaire.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    rewrite_gate.corpus_cache(work, root, preloaded=contents)
    by = Counter(r["palier"] for r in out)
    codes = Counter(c for r in out for c in r["codes"])
    blocked = Counter(r["palier"] for r in out if r["bloquants_figes"])
    print(f"INVENTAIRE {len(out)} articles | conforme {by['conforme']} | retouche {by['retouche']} | reecriture "
          f"{by['reecriture']} | echecs {' '.join(f'{c}={n}' for c, n in sorted(codes.items()))} | non faisables (texte fige) "
          f"retouche {blocked['retouche']}, reecriture {blocked['reecriture']}")
    return out


# ── Selection de l'essai ────────────────────────────────────────────────────────────────────────

def read_exclusions(path: Path | None) -> set[str]:
    if not path:
        return set()
    text = Path(path).read_text(encoding="utf-8")
    try:
        data = json.loads(text)
    except ValueError:
        return {ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")}
    if isinstance(data, dict):
        data = data.get("articles", data.get("selection", []))
    return {d["slug"] if isinstance(d, dict) else str(d) for d in data}


def pick(rows: list[dict], n: int) -> list[dict]:
    """n articles a quantiles reguliers du tri (mots, slug) ; au moins un > 3000 mots s'il en existe."""
    rows = sorted(rows, key=lambda r: (r["mots"], r["slug"]))
    if n <= 0:
        return []
    if len(rows) <= n:
        return rows
    chosen = [rows[int((i + 0.5) * len(rows) / n)] for i in range(n)]
    if not any(r["mots"] > LONG_WORDS for r in chosen):
        longs = [r for r in rows if r["mots"] > LONG_WORDS and r not in chosen]
        if longs:
            chosen[-1] = longs[0]  # le plus court des longs remplace la plus haute prise
    return sorted(chosen, key=lambda r: (r["mots"], r["slug"]))


def run_select(work: Path, counts: str, exclude: Path | None) -> list[dict]:
    inv_path = work / "inventaire.json"
    if not inv_path.is_file():
        raise SystemExit("inventaire.json absent : lancer d'abord --inventory --out WORK")
    rows = json.loads(inv_path.read_text(encoding="utf-8"))
    n_ret, n_rew = (int(x) for x in counts.split(","))
    excluded = read_exclusions(exclude)
    selection, notes = [], []
    for tier, n in (("retouche", n_ret), ("reecriture", n_rew)):
        cands = [r for r in rows if r["palier"] == tier and r["slug"] not in excluded]
        feasible = [r for r in cands if not r["bloquants_figes"]]
        chosen = pick(feasible, n)
        selection += [{"slug": r["slug"], "palier": tier, "mots": r["mots"], "codes": r["codes"]} for r in chosen]
        notes.append(f"{tier} {len(chosen)} (mots {chosen[0]['mots']}-{chosen[-1]['mots']}, sur {len(feasible)} faisables, "
                     f"{len(cands) - len(feasible)} ecartes pour texte fige)" if chosen else f"{tier} 0")
    (work / "selection.json").write_text(json.dumps(selection, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"SELECTION {len(selection)} articles | {' | '.join(notes)} | exclus par liste {len(excluded)}")
    return selection


# ── Extraction d'un article ─────────────────────────────────────────────────────────────────────

def _hits(text: str) -> dict:
    t = hc.text_of(text or "")
    low = t.lower()
    c6 = [m for p in hc.FAKE_EXPERIENCE for m in re.finditer(p, low)] + list(hc.FAKE_TITLES.finditer(t))
    c7 = [m for p in hc.UNSUPPORTED for m in re.finditer(p, low)]
    pct = [] if hc.SOURCE_HINT.search(t) else list(hc.PERCENT.finditer(t))
    ext = lambda ms: [t[max(0, m.start() - 30):m.end() + 30] for m in ms[:3]]  # noqa: E731
    return {"C6": len(c6), "C7": len(c7) + len(pct), "extraits": ext(c6) + ext(c7 + pct)}


def out_of_scope(post: dict) -> dict:
    fields = {"titre": post.get("title", ""), "excerpt": post.get("excerpt", ""), "meta_description": post.get("meta_description", "")}
    out = {k: _hits(v) for k, v in fields.items()}
    faq = post.get("faq_schema") or []
    answers = [_hits(item.get("a", "")) for item in faq if isinstance(item, dict)]
    out["faq_reponses"] = {"reponses": len(answers), "C6": sum(a["C6"] for a in answers), "C7": sum(a["C7"] for a in answers),
                           "extraits": [e for a in answers for e in a["extraits"]][:6]}
    out["total"] = {"C6": sum(v["C6"] for v in out.values()), "C7": sum(v["C7"] for v in out.values())}
    out["note"] = "information seulement : ces champs sont figes (titre, excerpt, meta, FAQ et JSON-LD) et hors du perimetre de la reecriture"
    return out


def extract_one(slug: str, work: Path, inventory: dict[str, dict], root=PROJECT_ROOT) -> str:
    json_path = find_json(slug, root)
    _, post = load_json(json_path)
    content = post.get("content", "")
    folder = work / slug
    folder.mkdir(parents=True, exist_ok=True)
    avant = folder / "avant.html"
    if avant.exists() and avant.read_bytes() != content.encode("utf-8"):
        return f"REFUS {slug} : avant.html existe et differe du content actuel (article deja injecte ?)"
    avant.write_bytes(content.encode("utf-8"))
    (folder / "avant.txt").write_bytes(readable_text(content).encode("utf-8"))
    with rewrite_gate.cached_loader(rewrite_gate.corpus_cache(work, root)):
        rep = hc.style_gate(content, [archive_dir(root)], exclude=frozenset({json_path.name}))
    row = inventory.get(slug, {})
    sk = skeleton(content)
    source = {
        "slug": slug, "json": str(json_path), "html": str(articles_dir(root) / f"{slug}.html"),
        "title": post.get("title"), "primary_keyword": post.get("primary_keyword"), "keywords": post.get("keywords"),
        "meta_description": post.get("meta_description"), "excerpt": post.get("excerpt"),
        "mots": len(hc.text_of(content).split()), "palier": row.get("palier") or hinv.tier(set(rep.failures)),
        "codes": row.get("codes") or sorted(rep.failures),
        "humanize_check": {"echecs_portail_avant": rep.failures, "metriques": rep.metrics,
                           "note": "codes = inventaire (C5 dans le corpus) ; echecs_portail_avant = style_gate du portail sur le texte actuel"},
        "faisabilite": {"bloquants_figes": row.get("bloquants_figes"), "part_figee": row.get("part_figee")},
        "squelette": sk.to_json()["resume"],
    }
    (folder / "source.json").write_text(json.dumps(source, indent=1, ensure_ascii=False), encoding="utf-8")
    (folder / "figes.json").write_text(json.dumps(sk.to_json(), indent=1, ensure_ascii=False), encoding="utf-8")
    fiche = seo_sheet.sheet(post, None, seo_sheet.served_h1(slug, root))
    (folder / "fiche_seo_avant.json").write_text(json.dumps(fiche, indent=1, ensure_ascii=False), encoding="utf-8")
    (folder / "hors_perimetre.json").write_text(json.dumps(out_of_scope(post), indent=1, ensure_ascii=False), encoding="utf-8")
    return ""


def run_extract(slugs: list[str], work: Path, root=PROJECT_ROOT) -> int:
    inv_path = work / "inventaire.json"
    inventory = {r["slug"]: r for r in json.loads(inv_path.read_text(encoding="utf-8"))} if inv_path.is_file() else {}
    errors = []
    for slug in slugs:
        try:
            msg = extract_one(slug, work, inventory, root)
        except (OSError, ValueError) as exc:
            msg = f"ERREUR {slug} : {exc}"
        if msg:
            errors.append(msg)
    print(f"EXTRACTION {len(slugs) - len(errors)}/{len(slugs)} articles dans {work} (avant.html, avant.txt, source.json, "
          f"figes.json, fiche_seo_avant.json, hors_perimetre.json)")
    for e in errors:
        print("  " + e)
    return 1 if errors else 0


def main(argv: list[str]) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    args = list(argv)

    def value(name):
        if name in args:
            k = args.index(name)
            return args[k + 1] if k + 1 < len(args) else None
        return None

    out = value("--out")
    if not out:
        print(__doc__)
        return 2
    work = Path(out)
    if "--inventory" in args:
        run_inventory(work)
        return 0
    if "--select-essai" in args:
        exc = value("--exclude")
        run_select(work, value("--select-essai") or "10,10", Path(exc) if exc else None)
        return 0
    if "--from-selection" in args:
        slugs = [r["slug"] for r in json.loads((work / "selection.json").read_text(encoding="utf-8"))]
    elif value("--slugs"):
        slugs = [s.strip() for s in value("--slugs").split(",") if s.strip()]
    else:
        print(__doc__)
        return 2
    return run_extract(slugs, work)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
