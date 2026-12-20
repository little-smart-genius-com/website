"""Textes alternatifs des images d'articles : une description vraie, sans marque ni consigne d'image.

Constat du 19/12/2026 : l'ancien robot recopiait le debut de la consigne d'image (« ...in-the-modern-...-style-featuring... »)
dans l'attribut alt. Les descriptions, redigees en regardant chaque image, sont dans data/image_alts.json
({nom du fichier : texte}). build_articles.py applique la meme regle a chaque construction : une consigne ne revient pas.

Usage (depuis la racine du site) :
  python scripts/image_alts.py            controle : compte ce qui reste, code 1 s'il reste une marque ou une consigne
  python scripts/image_alts.py --apply    corrige articles/*.html et le champ content de data/posts et data/archive_posts
Rejouable sans effet : un texte deja propre n'est jamais touche.
"""

from __future__ import annotations

import html as htmllib
import json
import re
import sys
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAP_FILE = ROOT / "data" / "image_alts.json"

BRAND = re.compile(r"pix[ae]r|disney", re.I)
PROMPT = re.compile(r"pix[ae]r|disney|\bcgi\b|\b3d[- ](?:cgi|animated|render)|\brender[- ](?:in|displaying|featuring)\b|\b8k\b", re.I)
IMG = re.compile(r"<img\b[^>]*>", re.I)
ALT = re.compile(r"""(\balt\s*=\s*)(["'])(.*?)\2""", re.I | re.S)
SRC = re.compile(r"""\bsrc\s*=\s*(["'])(.*?)\1""", re.I | re.S)
# consigne restee dans une balise abimee (guillemet manquant, « <im g », alt jamais ferme)
STRAY = re.compile(r"\ba-(?:pristine|high|vibrant|highly|detailed)[\w'-]*(?:pix[ae]r|disney)[\w-]*", re.I)
NEAR_SRC = re.compile(r"images/([^/\"'<>\s]+?\.webp)", re.I)
COMMENT = re.compile(r"(?:\[\(IMAGE_\d+\)\]\s*)?<!--\s*IMAGE:.*?-->", re.I | re.S)


@lru_cache(maxsize=1)
def load_map() -> dict[str, str]:
    return json.loads(MAP_FILE.read_text(encoding="utf-8")) if MAP_FILE.exists() else {}


def image_name(tag: str) -> str:
    m = SRC.search(tag)
    return re.split(r"[?#\"' ]", m.group(2).strip())[0].rsplit("/", 1)[-1] if m else ""


def is_prompt(text: str) -> bool:
    return bool(PROMPT.search(text))


def clean_alts(content: str, title: str = "", alts: dict[str, str] | None = None) -> str:
    """Remplace les seuls alt qui contiennent une marque ou une consigne ; repli sans description : titre de l'article."""
    alts = load_map() if alts is None else alts

    def fix(m):
        tag = m.group(0)
        a = ALT.search(tag)
        if not a or not is_prompt(a.group(3)):
            return tag
        text = alts.get(image_name(tag)) or htmllib.unescape(title).strip()
        text = "" if is_prompt(text) else htmllib.escape(text, quote=True)
        return tag[:a.start()] + a.group(1) + a.group(2) + text + a.group(2) + tag[a.end():]

    def fix_stray(m):
        near = NEAR_SRC.findall(content[max(0, m.start() - 300):m.start()])
        text = (alts.get(near[-1]) if near else None) or htmllib.unescape(title).strip()
        return "" if is_prompt(text) else htmllib.escape(text, quote=True)

    content = COMMENT.sub(lambda m: "" if is_prompt(m.group(0)) else m.group(0), content)
    content = IMG.sub(fix, content)
    return STRAY.sub(fix_stray, content)


def _page_title(page: str) -> str:
    m = re.search(r"<h1\b[^>]*>(.*?)</h1>", page, re.S | re.I)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", m.group(1))).strip() if m else ""


def main(argv: list[str]) -> int:
    from rewrite_common import detect_json_format, dump_json, load_json

    apply = "--apply" in argv
    left = changed = 0
    unknown: set[str] = set()

    def count(text: str, where: str) -> None:
        nonlocal left
        n = len(BRAND.findall(text)) + sum(1 for t in IMG.findall(text) for a in [ALT.search(t)]
                                           if a and is_prompt(a.group(3)) and not BRAND.search(a.group(3)))
        left += n
        if n and left <= 40:
            print(f"RESTE {n} : {where}")

    def missing(text: str) -> None:
        for t in IMG.findall(text):
            a = ALT.search(t)
            if a and is_prompt(a.group(3)) and image_name(t) not in load_map():
                unknown.add(image_name(t))

    for p in sorted((ROOT / "articles").glob("*.html")):
        raw = p.read_bytes()
        page = raw.decode("utf-8")
        if not PROMPT.search(page):
            continue
        missing(page)
        new = clean_alts(page, _page_title(page))
        if apply and new != page:
            p.write_bytes(new.encode("utf-8"))
            changed += 1
        count(new if apply else page, p.name)
    for folder in ("posts", "archive_posts"):
        for p in sorted((ROOT / "data" / folder).glob("*.json")):
            raw, data = load_json(p)
            old = data.get("content") or ""
            if not PROMPT.search(old):
                continue
            missing(old)
            new = clean_alts(old, data.get("title", ""))
            if apply and new != old:
                fmt = detect_json_format(raw, data)
                if fmt is None:
                    print(f"FORMAT INCONNU, non modifie : {p.name}")
                else:
                    data["content"] = new
                    p.write_bytes(dump_json(data, fmt))
                    changed += 1
            count(new if apply else old, f"{folder}/{p.name}")
    print(f"IMAGES SANS DESCRIPTION : {len(unknown)}")
    for n in sorted(unknown)[:10]:
        print("  " + n)
    print(f"FICHIERS MODIFIES : {changed}\nRESTE : {left}")
    return 1 if left else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
