"""Fichiers derives des articles reecrits : index, cartes des autres pages, resumes Medium.

Usage (depuis la racine du site) :
  python scripts/rewrite_derived.py --slugs FICHIER            simulation : resume des changements, rien n'est ecrit
  python scripts/rewrite_derived.py --slugs FICHIER --apply    ecrit les fichiers derives
  python scripts/rewrite_derived.py --slugs FICHIER --check    code 1 si un fichier derive n'est pas a jour
  python scripts/rewrite_derived.py --slugs FICHIER --roundtrip
        preuve : la page Medium et l'entree du flux reconstruites depuis le resume d'origine redonnent les octets suivis

FICHIER : un slug par ligne (lignes vides et # ignorees). Articles deja injectes par rewrite_inject.py.
Index (articles.json, search_index.json) : word_count et reading_time repris du JSON source (data/archive_posts, deja
recalcules a l'injection) ; generated_at a l'heure UTC si une valeur change ; serialisation verifiee par aller-retour
(json.dump indent=2, ensure_ascii=False, fins de ligne d'origine), sinon rien n'est ecrit.
Cartes : dans chaque page HTML suivie et extraite, carte <article class="rounded-2xl ..."> dont le lien mene a
/articles/<slug>.html : le nombre de « 📖 N min » prend la valeur du JSON source. Une duree affichee pres d'un lien vers
un slug hors d'une carte reconnue est signalee (NON RECONNU), jamais modifiee.
Medium (outputs/medium/<slug>.md, medium/<slug>.html, entree de medium-feed.xml) : resume regenere depuis le nouveau
corps, extrait sans ajout (introduction, puis pour chaque H2 hors FAQ la ou les premieres phrases de la section) ;
signature « Little Smart Genius » (les auteurs du site sont fictifs) ; pied sans titre professionnel ni « expert » ;
page et entree construites par les fonctions de build_medium_pages.py ; date de l'entree gardee (pas de nouvelle
diffusion), lastBuildDate du flux a l'heure UTC. Un slug sans resume Medium (ni sur le disque ni suivi) est signale et
saute. Fichiers hors de l'extraction partielle (skip-worktree) : ecrits dans l'index git (objet + update-index, bit
skip-worktree remis), en LF comme les objets suivis.
"""

from __future__ import annotations

import argparse
import email.utils
import html as htmllib
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
POSTS = ROOT / "data" / "archive_posts"
INDEXES = ("articles.json", "search_index.json")
FEED = "medium-feed.xml"
SITE = "https://littlesmartgenius.com"

CARD = re.compile(r'<article class="rounded-2xl[^"]*"[^>]*>.*?</article>', re.S)
CARD_LINK = re.compile(r'href="/?articles/([A-Za-z0-9_-]+)\.html"')
CARD_TIME = re.compile(r'((?:&#128214;|\U0001F4D6) )(\d+)( min</span>)')
ANY_TIME = re.compile(r'(?:&#128214;|\U0001F4D6) \d+ min')
BLOCKS = ("p", "h1", "h2", "h3", "h4", "h5", "h6", "div", "ul", "ol", "table", "figure", "blockquote")
PARA = re.compile(r"<p\b[^>]*>((?:(?!<(?:%s)\b).)*?)</p>" % "|".join(BLOCKS), re.S | re.I)
H2 = re.compile(r"<h2\b[^>]*>(.*?)</h2>", re.S | re.I)
SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"“‘'(])")
FAQ = re.compile(r"\bFAQs?\b|frequently asked|questions", re.I)
TRAILER = "\n\n---\n\n## \U0001F4D6 Read the Full Article"
IMAGE_LINE = re.compile(r"^!\[[^\]]*\]\([^)]*\)[ \t]*$", re.M)
BYLINE = re.compile(r"^\*By .+\*$", re.M)
NEUTRAL = ((" All resources are crafted by experienced educators and child development specialists.", ""),
           ("100+ expert articles on child development", "articles on learning activities for kids"),
           ("printable resources, step-by-step activities, and expert tips?", "printable resources and step-by-step activities?"))
CLAIM = re.compile(r"\bexperts?\b|specialists?|experienced educators|certified|Dr\.", re.I)
ITEM = re.compile(r"\n        <item>.*?</item>", re.S)
PUB = re.compile(r"<pubDate>[^<]*</pubDate>")
LAST = re.compile(r"<lastBuildDate>[^<]*</lastBuildDate>")
INTRO_MAX, SECTIONS_MAX, LEAD_WORDS = 3, 8, 25


# ─── git et fichiers suivis ──────────────────────────────────────────

def git(*args: str, data: bytes | None = None) -> bytes:
    r = subprocess.run(["git", *args], cwd=ROOT, input=data, capture_output=True)
    if r.returncode:
        raise RuntimeError(f"git {' '.join(args[:3])} : {r.stderr.decode('utf-8', 'replace').strip()[:200]}")
    return r.stdout


def tracked(pathspec: str) -> dict[str, str]:
    """{chemin: etat ls-files -t} (H suivi, S skip-worktree)."""
    out = git("-c", "core.quotepath=off", "ls-files", "-t", "--", pathspec).decode("utf-8")
    return {line[2:]: line[0] for line in out.splitlines() if len(line) > 2}


def read_tracked(rel: str) -> bytes:
    p = ROOT / rel
    return p.read_bytes() if p.exists() else git("show", f":{rel}")


def has_medium_abstract(slug: str) -> bool:
    """Vrai si outputs/medium/<slug>.md existe sur le disque ou est suivi (meme hors extraction)."""
    rel = f"outputs/medium/{slug}.md"
    return (ROOT / rel).exists() or rel in tracked(rel)


def write_tracked(rel: str, data: bytes) -> str:
    """Ecrit un fichier suivi ; s'il est hors extraction (skip-worktree), ecrit seulement l'objet dans l'index."""
    p = ROOT / rel
    if p.exists() or tracked(rel).get(rel) != "S":
        p.write_bytes(data)
        return "fichier"
    mode = git("ls-files", "-s", "--", rel).decode().split()[0]
    sha = git("hash-object", "-w", "--stdin", data=data).decode().strip()
    git("update-index", "--cacheinfo", f"{mode},{sha},{rel}")
    git("update-index", "--skip-worktree", "--", rel)
    return "index"


def eol(raw: bytes) -> str:
    return "\r\n" if b"\r\n" in raw else "\n"


def lf(text: str) -> str:
    return text.replace("\r\n", "\n")


# ─── JSON sources ────────────────────────────────────────────────────

def post_path(slug: str) -> Path:
    for f in sorted(POSTS.glob(f"{slug}-*.json")) + sorted(POSTS.glob(f"{slug}.json")):
        if json.loads(f.read_text(encoding="utf-8")).get("slug") == slug:
            return f
    for f in sorted(POSTS.glob("*.json")):
        if json.loads(f.read_text(encoding="utf-8")).get("slug") == slug:
            return f
    raise FileNotFoundError(f"JSON source introuvable : {slug}")


def load_posts(slugs: list[str]) -> dict[str, dict]:
    return {s: json.loads(post_path(s).read_text(encoding="utf-8")) for s in slugs}


# ─── index ───────────────────────────────────────────────────────────

def plan_index(rel: str, posts: dict[str, dict], stamp: str) -> tuple[list[str], list[str], bytes | None]:
    raw = (ROOT / rel).read_bytes()
    text = lf(raw.decode("utf-8"))
    data = json.loads(text)
    if json.dumps(data, indent=2, ensure_ascii=False) != text:
        raise RuntimeError(f"{rel} : serialisation d'origine non reproduite, rien n'est ecrit")
    changes, seen = [], set()
    for a in data["articles"]:
        post = posts.get(a.get("slug"))
        if post is None:
            continue
        seen.add(a["slug"])
        for k in ("word_count", "reading_time"):
            if k in a and k in post and a[k] != type(a[k])(post[k]):
                changes.append(f"{a['slug']} {k} {a[k]} -> {post[k]}")
                a[k] = type(a[k])(post[k])
    missing = sorted(set(posts) - seen)
    if not changes:
        return changes, missing, None
    data["generated_at"] = stamp
    out = json.dumps(data, indent=2, ensure_ascii=False).replace("\n", eol(raw))
    return changes, missing, out.encode("utf-8")


# ─── cartes ──────────────────────────────────────────────────────────

def plan_cards(text: str, minutes: dict[str, int]) -> tuple[str, list[str], list[str]]:
    """Met a jour les durees des cartes ; renvoie (texte, changements, non reconnus)."""
    changes: list[str] = []

    def card(m: re.Match) -> str:
        block = m.group(0)
        links = set(CARD_LINK.findall(block)) & set(minutes)
        times = CARD_TIME.findall(block)
        if len(links) != 1 or len(times) != 1:
            return block
        slug = links.pop()
        if int(times[0][1]) == minutes[slug]:
            return block
        changes.append(f"{slug} {times[0][1]} -> {minutes[slug]}")
        return CARD_TIME.sub(lambda t: f"{t.group(1)}{minutes[slug]}{t.group(3)}", block, count=1)

    new = CARD.sub(card, text)
    spans = [(c.start(), c.end()) for c in CARD.finditer(new)]
    odd = []
    for slug in minutes:
        for m in re.finditer(rf'articles/{re.escape(slug)}\.html"', new):
            if any(a <= m.start() < b for a, b in spans):
                continue
            near = ANY_TIME.search(new, m.end(), m.end() + 600)
            if near:
                odd.append(f"{slug} pres de la position {m.start()}")
    return new, changes, odd


# ─── Medium ──────────────────────────────────────────────────────────

def builder():
    spec = importlib.util.spec_from_file_location("build_medium_pages", ROOT / "scripts" / "build_medium_pages.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def plain(fragment: str) -> str:
    text = htmllib.unescape(re.sub(r"<[^>]+>", " ", fragment))
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r" ([.,;:!?])", r"\1", text)
    return htmllib.escape(text, quote=False)


def lead(paragraph: str) -> str:
    out: list[str] = []
    for s in SENT.split(paragraph):
        out.append(s)
        if len(" ".join(out).split()) >= LEAD_WORDS or len(out) == 2:
            break
    return " ".join(out)


def abstract_body(content: str) -> str:
    """Resume extrait du corps : introduction (paragraphes avant le premier H2), puis pour chaque H2 hors FAQ
    « **H2.** » suivi des premieres phrases du premier paragraphe de la section."""
    heads = [(m.start(), plain(m.group(1))) for m in H2.finditer(content)]
    first_h2 = heads[0][0] if heads else len(content)
    intro = [plain(m.group(1)) for m in PARA.finditer(content, 0, first_h2)]
    parts = [p for p in intro if p][:INTRO_MAX]
    sections = 0
    for i, (pos, title) in enumerate(heads):
        if not title or FAQ.search(title):
            continue
        end = heads[i + 1][0] if i + 1 < len(heads) else len(content)
        para = next((plain(m.group(1)) for m in PARA.finditer(content, pos, end) if plain(m.group(1))), "")
        if not para:
            continue
        head = title.rstrip(" :")
        head = head if head[-1:] in ".?!" else head + "."
        parts.append(f"**{head}** {lead(para)}")
        sections += 1
        if sections >= SECTIONS_MAX:
            break
    return "\n\n".join(parts)


def new_abstract(old_md: str, content: str) -> str:
    old_md = lf(old_md)
    img = IMAGE_LINE.search(old_md)
    cut = old_md.find(TRAILER)
    if not img or cut < 0 or cut < img.end():
        raise RuntimeError("resume Medium : image ou bloc « Read the Full Article » introuvable")
    head = BYLINE.sub("*By Little Smart Genius*", old_md[:img.end()], count=1)
    tail = old_md[cut:]
    for a, b in NEUTRAL:
        tail = tail.replace(a, b)
    body = abstract_body(content)
    if not body:
        raise RuntimeError("resume Medium : corps sans paragraphe")
    md = f"{head}\n\n{body}{tail}"
    bad = CLAIM.findall("\n".join(BYLINE.findall(head)) + tail)
    if bad:
        raise RuntimeError(f"resume Medium : titre ou caution restant ({', '.join(sorted(set(bad)))})")
    return md


def render(mod, slug: str, md: str) -> tuple[str, str]:
    """(page HTML, entree du flux) construites par build_medium_pages.py depuis le resume md (textes en LF)."""
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        (t / f"{slug}.md").write_bytes(md.encode("utf-8"))
        saved = mod.MEDIUM_MD_DIR, mod.MEDIUM_HTML_DIR, mod.RSS_FEED_PATH
        mod.MEDIUM_MD_DIR, mod.MEDIUM_HTML_DIR, mod.RSS_FEED_PATH = str(t), str(t / "html"), str(t / "feed.xml")
        try:
            data = mod.build_page(str(t / f"{slug}.md"))
            mod.build_rss_feed([data])
        finally:
            mod.MEDIUM_MD_DIR, mod.MEDIUM_HTML_DIR, mod.RSS_FEED_PATH = saved
        page = lf((t / "html" / f"{slug}.html").read_bytes().decode("utf-8"))
        items = ITEM.findall(lf((t / "feed.xml").read_bytes().decode("utf-8")))
    if len(items) != 1:
        raise RuntimeError(f"{slug} : flux temporaire sans entree unique")
    return page, items[0]


def feed_item(feed: str, slug: str) -> re.Match:
    guid = f"<guid isPermaLink=\"true\">{SITE}/medium/{slug}.html</guid>"
    found = [m for m in ITEM.finditer(feed) if guid in m.group(0)]
    if len(found) != 1:
        raise RuntimeError(f"{slug} : {len(found)} entree(s) dans {FEED}")
    return found[0]


def with_pubdate(item: str, old_item: str) -> str:
    old = PUB.search(old_item)
    return PUB.sub(lambda _m: old.group(0), item, count=1) if old else item


# ─── programme ───────────────────────────────────────────────────────

def read_slugs(path: str) -> list[str]:
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    return [s.strip() for s in lines if s.strip() and not s.strip().startswith("#")]


def roundtrip(slugs: list[str]) -> int:
    mod, feed, bad = builder(), lf(read_tracked(FEED).decode("utf-8")), 0
    for s in slugs:
        if not has_medium_abstract(s):
            print(f"ROUNDTRIP {s} : pas de resume Medium suivi ; saute")
            continue
        md = read_tracked(f"outputs/medium/{s}.md").decode("utf-8")
        page, item = render(mod, s, lf(md))
        old_item = feed_item(feed, s).group(0)
        ok_page = page == lf(read_tracked(f"medium/{s}.html").decode("utf-8"))
        ok_item = with_pubdate(item, old_item) == old_item
        bad += not (ok_page and ok_item)
        print(f"ROUNDTRIP {s} : page {'OK' if ok_page else 'DIFF'}, entree {'OK' if ok_item else 'DIFF'}")
    print(f"ROUNDTRIP total={len(slugs)} differences={bad}")
    return 1 if bad else 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--slugs", required=True)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--roundtrip", action="store_true")
    ap.add_argument("--sans-medium", action="store_true",
                    help="index et cartes seulement (corps repare sans reecriture : le resume Medium ne change pas)")
    args = ap.parse_args(argv)
    slugs = read_slugs(args.slugs)
    if args.roundtrip:
        return roundtrip(slugs)
    now = datetime.now(timezone.utc)
    stamp = now.replace(tzinfo=None).isoformat()
    posts = load_posts(slugs)
    minutes = {s: int(p["reading_time"]) for s, p in posts.items()}
    stale, writes = 0, []

    for rel in INDEXES:
        changes, missing, out = plan_index(rel, posts, stamp)
        print(f"INDEX {rel} : {len(changes)} valeur(s) a changer ; absents {len(missing)}")
        for c in changes[:40]:
            print(f"  {c}")
        stale += len(changes) + len(missing)
        if out is not None:
            writes.append((rel, out))

    n_pages = n_cards = 0
    odd_all: list[str] = []
    for rel, state in sorted(tracked("*.html").items()):
        if state != "H" or not (ROOT / rel).exists():
            continue
        raw = (ROOT / rel).read_bytes()
        text = raw.decode("utf-8")
        if not any(f"articles/{s}.html" in text for s in slugs):
            continue
        new, changes, odd = plan_cards(text, minutes)
        odd_all += [f"{rel} : {o}" for o in odd]
        if changes:
            n_pages += 1
            n_cards += len(changes)
            writes.append((rel, new.encode("utf-8")))
    print(f"CARTES : {n_cards} duree(s) a changer dans {n_pages} page(s) ; non reconnues {len(odd_all)}")
    for o in odd_all[:20]:
        print(f"  NON RECONNU {o}")
    stale += n_cards

    mod = builder()
    feed_raw = read_tracked(FEED)
    feed = lf(feed_raw.decode("utf-8"))
    n_md = 0
    for s in [] if args.sans_medium else slugs:
        if not has_medium_abstract(s):
            print(f"MEDIUM {s} : pas de resume Medium suivi ; rien a regenerer")
            continue
        old_md = lf(read_tracked(f"outputs/medium/{s}.md").decode("utf-8"))
        md = new_abstract(old_md, posts[s]["content"])
        page, item = render(mod, s, md)
        old = feed_item(feed, s)
        item = with_pubdate(item, old.group(0))
        if md != old_md or page != lf(read_tracked(f"medium/{s}.html").decode("utf-8")) or item != old.group(0):
            n_md += 1
            writes.append((f"outputs/medium/{s}.md", md.encode("utf-8")))
            writes.append((f"medium/{s}.html", page.encode("utf-8")))
            feed = feed[:old.start()] + item + feed[old.end():]
        print(f"MEDIUM {s} : resume {len(old_md.split())} -> {len(md.split())} mots ; "
              f"{'a regenerer' if md != old_md else 'a jour'}")
    if n_md:
        feed = LAST.sub(f"<lastBuildDate>{email.utils.format_datetime(now).replace('+0000', '-0000')}</lastBuildDate>",
                        feed, count=1)
        writes.append((FEED, feed.replace("\n", eol(feed_raw)).encode("utf-8")))
    stale += n_md

    if args.check:
        print(f"CHECK derives_pas_a_jour={stale} non_reconnus={len(odd_all)}")
        return 1 if stale or odd_all else 0
    if not args.apply:
        print(f"SIMULATION ecritures_prevues={len(writes)} (rien n'est ecrit ; --apply pour ecrire)")
        return 0
    where = {"fichier": 0, "index": 0}
    for rel, data in writes:
        where[write_tracked(rel, data)] += 1
    print(f"APPLIQUE fichiers={where['fichier']} objets_index={where['index']} non_reconnus={len(odd_all)}")
    return 1 if odd_all else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
