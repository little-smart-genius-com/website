"""Portail d'une reecriture du corps : rend « PORTAIL OK » ou « PORTAIL ECHEC: <codes> » (code de sortie 0/1)
et ecrit WORK/<slug>/portail.json (details et extraits courts). Rien n'est ecrit dans le site.

Usage (depuis la racine du site) : python scripts/rewrite_gate.py WORK/<slug> [--sans-injection]

Controles de WORK/<slug>/apres.html (reference : avant.html, cree par rewrite_extract.py) :
  C0-C9    humanize_check.style_gate a 0 echec ; C5 contre data/archive_posts sans l'article lui-meme
           (corpus reduit en cache dans WORK/_cache_corpus.json, invalide fichier par fichier sur taille et date)
  S_TITRES S_LIENS S_IMAGES S_BLOCS
           squelette fige identique (rewrite_common.skeleton : titres h1-h6 dans l'ordre ; liens <a> entiers, images et blocs
           speciaux par section H2)
  S_LIGNES un bloc par ligne comme avant.html (build redistribue les images ligne a ligne : un corps colle sur une ligne
           les renverrait toutes en fin d'article)
  SEO      fiche SEO verte (seo_sheet.verdict)
  CARS     UTF-8 valide, aucun caractere de controle (\\r compris), bidirectionnel ni U+FFFD
  SOURCE   le content du JSON n'est plus celui de avant.html (article modifie depuis l'extraction)
  INJ      simulation de rewrite_inject (page servie : JSON-LD, <head>, hors zone, squelette servi) ; --sans-injection l'omet
"""

from __future__ import annotations

import contextlib
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import humanize_check as hc  # noqa: E402
import seo_sheet  # noqa: E402
from rewrite_common import (  # noqa: E402
    PROJECT_ROOT, archive_dir, bad_chars, compare_skeletons, find_json, load_json, sha256, skeleton,
)

CACHE_NAME = "_cache_corpus.json"
CACHE_VERSION = 1
BLOCK_OPEN = re.compile(r"<(?:p|h[1-6]|ul|ol|figure|div|table|blockquote|section)\b", re.I)


def multi_block_lines(html: str) -> int:
    """Blocs qui partagent leur ligne avec un bloc precedent."""
    return sum(max(0, len(BLOCK_OPEN.findall(line)) - 1) for line in html.split("\n"))


def reduce_for_c5(content: str) -> str:
    """Corps reduit qui donne a humanize_check.check_against_existing exactement les memes reponses : premier paragraphe
    non vide (ouverture) puis paragraphes sans lien d'au moins dup_paragraph_words mots (doublons)."""
    keep = []
    first_done = False
    for m in re.finditer(r"<p[^>]*>(.*?)</p>", content, flags=re.S | re.I):
        inner = m.group(1)
        text = hc.text_of(inner)
        if not text:
            continue
        if not first_done:
            keep.append(m.group(0))
            first_done = True
            continue
        if not re.search(r"<a\s", inner, re.I) and len(text.split()) >= hc.THRESHOLDS["dup_paragraph_words"]:
            keep.append(m.group(0))
    return "".join(keep)


def corpus_cache(work: Path, root=PROJECT_ROOT, preloaded: dict[str, str] | None = None) -> dict[str, str]:
    """{nom de fichier: corps reduit} pour data/archive_posts, avec cache disque WORK/_cache_corpus.json.
    preloaded : {nom: content} deja lus (evite une seconde lecture des 847 fichiers pendant l'inventaire)."""
    path = work / CACHE_NAME
    cache = {"version": CACHE_VERSION, "fichiers": {}}
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if loaded.get("version") == CACHE_VERSION:
                cache = loaded
        except ValueError:
            pass
    files = cache["fichiers"]
    seen, changed = set(), False
    for f in sorted(archive_dir(root).glob("*.json")):
        st = f.stat()
        key = [st.st_size, st.st_mtime_ns]
        seen.add(f.name)
        entry = files.get(f.name)
        if entry is None or entry["cle"] != key:
            content = preloaded[f.name] if preloaded and f.name in preloaded else hc.load_content(f)
            files[f.name] = {"cle": key, "reduit": reduce_for_c5(content)}
            changed = True
    for name in set(files) - seen:
        del files[name]
        changed = True
    if changed:
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    return {name: e["reduit"] for name, e in files.items()}


@contextlib.contextmanager
def cached_loader(reduced: dict[str, str]):
    """humanize_check.load_content lit le cache au lieu des 847 fichiers (meme logique de style_gate, autres entrees/sorties)."""
    original = hc.load_content
    hc.load_content = lambda p: reduced[Path(p).name] if Path(p).name in reduced else original(Path(p))
    try:
        yield
    finally:
        hc.load_content = original


def gate(slug_dir: Path, root=PROJECT_ROOT, with_injection: bool = True, renderer=None) -> dict:
    t0 = time.time()
    slug_dir = Path(slug_dir)
    slug = slug_dir.name
    work = slug_dir.parent
    codes: dict[str, list[str]] = {}
    raw = (slug_dir / "apres.html").read_bytes()
    try:
        apres = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        apres = raw.decode("utf-8", errors="replace")
        codes["CARS"] = [f"UTF-8 invalide : {exc}"[:150]]
    bads = bad_chars(apres)
    if bads:
        codes.setdefault("CARS", []).extend(f"{b['car']} a la position {b['pos']} : {b['extrait']}" for b in bads[:4])
    avant = (slug_dir / "avant.html").read_bytes().decode("utf-8")
    json_path = find_json(slug, root)
    _, post = load_json(json_path)
    current = post.get("content", "")
    if current not in (avant, apres):
        codes["SOURCE"] = [f"le content de {json_path.name} n'est plus avant.html : refaire l'extraction"]

    with cached_loader(corpus_cache(work, root)):
        rep = hc.style_gate(apres, [archive_dir(root)], exclude=frozenset({json_path.name}))
    for code, msg in sorted(rep.failures.items()):
        codes[code] = [msg[:300]]

    for code, msgs in compare_skeletons(skeleton(avant), skeleton(apres)).items():
        codes[code] = msgs
    glued_before, glued_after = multi_block_lines(avant), multi_block_lines(apres)
    if glued_after > glued_before + 2:
        codes["S_LIGNES"] = [f"{glued_after} blocs colles a un autre sur la meme ligne (avant.html : {glued_before}) : "
                             "ecrire un bloc par ligne comme avant.html"]

    h1 = seo_sheet.served_h1(slug, root)
    sheet_avant = seo_sheet.sheet(post, avant, h1)
    sheet_apres = seo_sheet.sheet(post, apres, h1)
    seo = seo_sheet.verdict(sheet_avant, sheet_apres)
    if not seo["vert"]:
        codes["SEO"] = seo["raisons"]
    (slug_dir / "fiche_seo_apres.json").write_text(json.dumps(sheet_apres, indent=1, ensure_ascii=False), encoding="utf-8")

    injection = None
    if with_injection and "SOURCE" not in codes and "CARS" not in codes:
        import rewrite_inject as ri
        try:
            plan = ri.make_plan(slug, apres, renderer or ri.Renderer(root), root, json_path=json_path)
            injection = {"ok": plan.ok, "strategie": plan.strategy, "info": plan.info, "echecs": plan.fails[:5]}
            if not plan.ok:
                codes["INJ"] = plan.fails[:5]
        except Exception as exc:  # une simulation impossible est un echec du portail
            codes["INJ"] = [f"{type(exc).__name__}: {exc}"[:200]]

    order = (["CARS", "SOURCE"] + [f"C{i}" for i in range(10)]
             + ["S_TITRES", "S_LIENS", "S_IMAGES", "S_BLOCS", "S_LIGNES", "SEO", "INJ"])
    ordered = [c for c in order if c in codes] + sorted(set(codes) - set(order))
    return {
        "slug": slug,
        "date": datetime.now().isoformat(timespec="seconds"),
        "verdict": "OK" if not codes else "ECHEC",
        "codes": ordered,
        "sha256_apres": sha256(raw),
        "details": {c: codes[c] for c in ordered},
        "metriques_style": rep.metrics,
        "seo": {"vert": seo["vert"], "a_corriger_seo_hors_perimetre": seo["a_corriger_seo"],
                "mots": f"{sheet_avant['mots']} -> {sheet_apres['mots']}",
                "liens_internes": f"{sheet_avant['liens_internes']['nombre']} -> {sheet_apres['liens_internes']['nombre']}"},
        "injection_simulee": injection,
        "duree_s": round(time.time() - t0, 1),
    }


def write_report(slug_dir: Path, report: dict) -> None:
    """Une cle par ligne (valeurs compactes) : une trentaine de lignes utiles."""
    lines = ["{"]
    items = list(report.items())
    for k, (key, value) in enumerate(items):
        comma = "," if k < len(items) - 1 else ""
        if key == "details" and value:
            lines.append(f' "details": {{')
            sub = list(value.items())
            for j, (code, msgs) in enumerate(sub):
                lines.append(f"  {json.dumps(code)}: {json.dumps(msgs, ensure_ascii=False)}{',' if j < len(sub) - 1 else ''}")
            lines.append(" }" + comma)
        else:
            lines.append(f" {json.dumps(key)}: {json.dumps(value, ensure_ascii=False)}{comma}")
    lines.append("}")
    (Path(slug_dir) / "portail.json").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str]) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    dirs = [a for a in argv if not a.startswith("--")]
    if len(dirs) != 1:
        print(__doc__)
        return 2
    slug_dir = Path(dirs[0]).resolve()
    report = gate(slug_dir, with_injection="--sans-injection" not in argv)
    write_report(slug_dir, report)
    if report["verdict"] == "OK":
        print("PORTAIL OK")
        return 0
    print("PORTAIL ECHEC: " + " ".join(report["codes"]))
    for code in report["codes"]:
        print(f"  {code}: {report['details'][code][0][:160]}")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
