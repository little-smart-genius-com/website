"""Outils communs de l'essai de reecriture du corps des articles (extraction, portail, fiche SEO, injection).

Rien ici n'ecrit dans le site. Contenu :
  - chemins du site et recherche du JSON source d'un article (data/archive_posts/<slug>-<horodatage>.json) ;
  - format exact de serialisation d'un JSON (indentation, ensure_ascii, fins de ligne, fin de fichier, BOM)
    pour le reecrire octet pour octet ;
  - squelette fige du corps HTML : titres h1-h6, liens <a>, images, blocs speciaux (figure, div, table,
    iframe, script, style, svg...), chacun rattache a sa section H2 ; le reste (p, ul/ol/li, strong/em/b/i,
    br, blockquote, mise en forme en ligne, pseudo-balises) est libre ;
  - caracteres interdits (controle, bidirectionnels, U+FFFD) ;
  - formule du generateur (auto_blog_v6_ultimate.py) pour word_count et reading_time.
"""

from __future__ import annotations

import hashlib
import html as htmllib
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPTS_DIR.parent
SITE_HOSTS = ("littlesmartgenius.com", "www.littlesmartgenius.com")


def archive_dir(root=PROJECT_ROOT) -> Path:
    return Path(root) / "data" / "archive_posts"


def articles_dir(root=PROJECT_ROOT) -> Path:
    return Path(root) / "articles"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ── Source d'un article ──────────────────────────────────────────────────────────────────────────

def find_json(slug: str, root=PROJECT_ROOT) -> Path:
    """Fichier JSON dont le champ slug vaut `slug` (nom attendu : <slug>-<chiffres>.json, sinon recherche complete)."""
    folder = archive_dir(root)
    pattern = re.compile(re.escape(slug) + r"-\d+\.json")
    named = [p for p in folder.glob(f"{slug}-*.json") if pattern.fullmatch(p.name)]
    for p in sorted(named):
        if load_json(p)[1].get("slug") == slug:
            return p
    for p in sorted(folder.glob("*.json")):
        if load_json(p)[1].get("slug") == slug:
            return p
    raise FileNotFoundError(f"aucun JSON de {folder} n'a le slug {slug!r}")


def load_json(path: Path) -> tuple[bytes, dict]:
    raw = Path(path).read_bytes()
    text = raw[3:].decode("utf-8") if raw.startswith(b"\xef\xbb\xbf") else raw.decode("utf-8")
    return raw, json.loads(text)


def slug_index(root=PROJECT_ROOT) -> dict[str, Path]:
    """{slug: chemin du JSON} pour tout data/archive_posts (lit chaque fichier)."""
    out: dict[str, Path] = {}
    for p in sorted(archive_dir(root).glob("*.json")):
        slug = load_json(p)[1].get("slug")
        if slug and slug not in out:
            out[slug] = p
    return out


# ── Serialisation exacte du JSON ────────────────────────────────────────────────────────────────

def dump_json(data: dict, fmt: dict) -> bytes:
    text = json.dumps(data, indent=fmt["indent"], ensure_ascii=fmt["ensure_ascii"]) + fmt["final"]
    if fmt["newline"] != "\n":
        text = text.replace("\n", fmt["newline"])  # les \n des valeurs sont echappes : seuls les sauts de structure changent
    body = text.encode("utf-8")
    return b"\xef\xbb\xbf" + body if fmt["bom"] else body


def detect_json_format(raw: bytes, data: dict | None = None) -> dict | None:
    """Format qui redonne `raw` octet pour octet a partir de json.loads(raw), ou None si aucun ne convient."""
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw[3:].decode("utf-8") if bom else raw.decode("utf-8")
    if data is None:
        data = json.loads(text)
    newline = "\r\n" if "\r\n" in text else "\n"
    for indent in (2, 4, None, 1, 3, "\t"):
        for ensure_ascii in (False, True):
            for final in ("", "\n"):
                fmt = {"indent": indent, "ensure_ascii": ensure_ascii, "final": final, "newline": newline, "bom": bom}
                if dump_json(data, fmt) == raw:
                    return fmt
    return None


# ── Texte ───────────────────────────────────────────────────────────────────────────────────────

def generator_counts(content: str) -> tuple[int, int]:
    """word_count et reading_time selon auto_blog_v6_ultimate.py (mots \\w+ hors balises ; max(1, mots // 200)).
    Verifie le 2026-12-05 sur les 847 JSON : reading_time = max(1, word_count // 200) pour 847/847,
    word_count = cette formule sur le content pour 839/847 (8 contenus retouches apres generation)."""
    words = len(re.findall(r"\w+", re.sub(r"<[^>]+>", "", content)))
    return words, max(1, words // 200)


def plain_text(html: str) -> str:
    """Texte visible (balises retirees, entites decodees, espaces reduits) : meme regle que humanize_check.text_of."""
    plain = htmllib.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=re.S | re.I)))
    plain = plain.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", plain).strip()


def readable_text(html: str) -> str:
    """Texte brut lisible d'un corps HTML : titres marques (##), puces (-), images et blocs signales, un bloc par paragraphe."""
    s = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", "", html, flags=re.S | re.I)
    s = re.sub(r"<img\b[^>]*?\balt\s*=\s*([\"'])(.*?)\1[^>]*>", lambda m: f"\n[IMAGE : {m.group(2)}]\n", s, flags=re.S | re.I)
    s = re.sub(r"<img\b[^>]*>", "\n[IMAGE]\n", s, flags=re.I)
    s = re.sub(r"<h([1-6])\b[^>]*>", lambda m: "\n\n" + "#" * int(m.group(1)) + " ", s, flags=re.I)
    s = re.sub(r"<li\b[^>]*>", "\n- ", s, flags=re.I)
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"</(p|h[1-6]|ul|ol|div|figure|blockquote|table|tr|section|article|aside)>", "\n\n", s, flags=re.I)
    s = re.sub(r"<(p|div|figure|blockquote|table|tr|section|article|aside)\b[^>]*>", "\n\n", s, flags=re.I)
    s = htmllib.unescape(re.sub(r"<[^>]+>", "", s))
    lines = [re.sub(r"[ \t\r\f\v]+", " ", ln).strip() for ln in s.split("\n")]
    out, blank = [], True
    for ln in lines:
        if ln:
            out.append(ln)
            blank = False
        elif not blank:
            out.append("")
            blank = True
    return "\n".join(out).strip() + "\n"


# ── Caracteres interdits ────────────────────────────────────────────────────────────────────────

BIDI = frozenset(list(range(0x202A, 0x202F)) + list(range(0x2066, 0x206A)) + [0x200E, 0x200F])


def bad_chars(text: str, limit: int = 8) -> list[dict]:
    """Caracteres de controle (hors \\n et \\t ; \\r compte : ecrire en LF), bidirectionnels et U+FFFD."""
    out = []
    for i, ch in enumerate(text):
        o = ord(ch)
        if o == 0xFFFD:
            kind = "U+FFFD"
        elif o in BIDI:
            kind = f"bidi U+{o:04X}"
        elif (o < 0x20 and ch not in "\n\t") or 0x7F <= o <= 0x9F:
            kind = f"controle U+{o:04X}"
        else:
            continue
        out.append({"pos": i, "car": kind, "extrait": text[max(0, i - 30):i + 30].encode("unicode_escape").decode("ascii")})
        if len(out) >= limit:
            break
    return out


# ── Squelette fige ──────────────────────────────────────────────────────────────────────────────

VOID = frozenset("area base br col embed hr img input link meta param source track wbr keygen".split())
# Libres : prose et mise en forme en ligne (texte et nombre libres)
FREE = frozenset(
    "p ul ol li dl dt dd strong em b i br blockquote span u code small mark sub sup cite q s strike del ins big "
    "font abbr time kbd var samp dfn label bdi bdo wbr tt".split()
)
HEADINGS = {f"h{n}": n for n in range(1, 7)}
# Elements HTML reconnus ; une balise hors liste (« <text> », « <h> », « <block> »... ecrits par l'IA) est traitee comme du texte libre
KNOWN = FREE | frozenset(HEADINGS) | frozenset(
    "a img figure figcaption div section article aside nav header footer main details summary table caption thead tbody "
    "tfoot tr td th col colgroup iframe script noscript style svg canvas video audio source track picture form input "
    "button select option textarea fieldset legend hr center object embed param map area html head body title meta "
    "link base template dialog menu address pre output progress meter".split()
)
# Enveloppes toujours transparentes (build retire html/body ; article/main englobent l'article entier dans le corpus)
WRAPPERS = frozenset("html body main article".split())
WRAPPER_DIV = re.compile(r'<div style="margin: 2\.5rem 0;">', re.I)  # cadre d'image pose par build (redistribute_images)
# espaceurs de build : improve_text_spacing, et cadre d'image vide (image retiree par _dedup_inline_images)
SPACER_DIV = re.compile(r'<div style="(?:height: [\d.]+rem;|margin: 2\.5rem 0;)"></div>$', re.I)
INJECTED_LINK = re.compile(r'<a href="[^"]*" class="internal-link" style="color: #C2410C; text-decoration: underline; font-weight: 600;">')


class _Node:
    __slots__ = ("tag", "start", "raw_start", "end", "closed", "children", "stray", "h12")

    def __init__(self, tag, start, raw_start, stray=False):
        self.tag, self.start, self.raw_start = tag, start, raw_start
        self.end = None
        self.closed = False
        self.children = []
        self.stray = stray
        self.h12 = False


class _Tree(HTMLParser):
    """Arbre tolerant : une fin de balise ferme l'element ouvert le plus proche du meme nom ; les elements sautes
    sont « non fermes » ; une fin de balise sans ouverture est gardee comme fin orpheline."""

    def __init__(self, src: str):
        super().__init__(convert_charrefs=True)
        self.src = src
        self.line_starts = [0] + [m.end() for m in re.finditer("\n", src)]
        self.root = _Node("#root", 0, "")
        self.stack = [self.root]

    def _off(self) -> int:
        line, col = self.getpos()
        return self.line_starts[line - 1] + col

    def _start(self, tag, void):
        start = self._off()
        raw = self.get_starttag_text() or ""
        node = _Node(tag, start, raw)
        self.stack[-1].children.append(node)
        if tag in ("h1", "h2"):
            for anc in self.stack[1:]:
                anc.h12 = True
        if void:
            node.closed, node.end = True, start + len(raw)
        else:
            self.stack.append(node)

    def handle_starttag(self, tag, attrs):
        self._start(tag, tag in VOID)

    def handle_startendtag(self, tag, attrs):
        self._start(tag, True)

    def handle_endtag(self, tag):
        start = self._off()
        gt = self.src.find(">", start)
        end = gt + 1 if gt >= 0 else len(self.src)
        for k in range(len(self.stack) - 1, 0, -1):
            if self.stack[k].tag == tag:
                for skipped in self.stack[k + 1:]:
                    skipped.end = start
                node = self.stack[k]
                node.closed, node.end = True, end
                del self.stack[k:]
                return
        if tag not in VOID:
            orphan = _Node(tag, start, self.src[start:end], stray=True)
            orphan.end = end
            self.stack[-1].children.append(orphan)

    def finish(self):
        self.close()
        for node in self.stack[1:]:
            node.end = len(self.src)
        return self.root


@dataclass
class Unit:
    kind: str      # titre | lien | image | bloc
    html: str      # extrait exact du source (element entier, ou balise seule si l'element n'est pas ferme)
    section: int   # 0 = avant le premier H2 (ou H1, devenu H2 au build)
    tag: str
    injected: bool = False  # lien interne pose par build (page servie seulement)

    def label(self, width: int = 110) -> str:
        s = re.sub(r"\s+", " ", self.html)
        return s if len(s) <= width else s[:width - 3] + "..."


@dataclass
class Skeleton:
    units: list = field(default_factory=list)
    section_titles: list = field(default_factory=lambda: ["(debut)"])

    def of(self, kind):
        return [u for u in self.units if u.kind == kind]

    def by_section(self, kind, keep=lambda u: True) -> dict:
        out: dict[int, Counter] = {}
        for u in self.units:
            if u.kind == kind and keep(u):
                out.setdefault(u.section, Counter())[u.html] += 1
        return out

    def to_json(self) -> dict:
        sections = []
        for i, title in enumerate(self.section_titles):
            mine = [u for u in self.units if u.section == i]
            sections.append({
                "section": i,
                "titre_h2": title,
                "titres": [u.html for u in mine if u.kind == "titre"],
                "liens": [{"html": u.html, "href": attr(u.html, "href"), "ancre": plain_text(u.html)} for u in mine if u.kind == "lien"],
                "images": [u.html for u in mine if u.kind == "image"],
                "blocs": [{"balise": u.tag, "html": u.html} for u in mine if u.kind == "bloc"],
            })
        return {
            "regle": ("Figes : titres h1-h6 (niveau, texte, ordre), liens <a> entiers (href et ancre) par section H2, images "
                      "(balise entiere) par section, blocs speciaux entiers (figure, div, table, iframe, script, style, svg, "
                      "details, center, hr...) par section ; un conteneur qui englobe un H1/H2 ou qui n'est pas ferme n'est fige "
                      "que par ses balises d'ouverture et de fermeture. Libres : p, ul/ol/li, strong/em/b/i, br, blockquote, "
                      "mise en forme en ligne (span, u, code...), pseudo-balises inconnues."),
            "resume": {k: len(self.of(k)) for k in ("titre", "lien", "image", "bloc")} | {"sections": len(self.section_titles)},
            "sections": sections,
        }


def attr(tag_html: str, name: str) -> str | None:
    m = re.search(r"\b" + name + r"\s*=\s*(\"([^\"]*)\"|'([^']*)'|([^\s>]+))", tag_html, re.I)
    if not m:
        return None
    return htmllib.unescape(next(g for g in m.groups()[1:] if g is not None))


def skeleton(html: str, served: bool = False) -> Skeleton:
    """Squelette fige d'un corps HTML. served=True : zone d'une page servie (liens injectes par build marques,
    espaceurs de build ignores)."""
    tree = _Tree(html)
    tree.feed(html)
    root = tree.finish()
    sk = Skeleton()
    sec = [0]

    def outer(node):
        return html[node.start:node.end] if node.closed else node.raw_start

    def emit(kind, text, tag, injected=False):
        sk.units.append(Unit(kind, text, sec[0], tag, injected))

    def walk(node):
        for ch in node.children:
            tag = ch.tag
            if ch.stray:
                if tag in KNOWN and tag not in FREE and tag != "a":
                    emit("bloc", ch.raw_start, "/" + tag)
                continue
            if tag in HEADINGS:
                if HEADINGS[tag] <= 2:
                    sec[0] += 1
                    sk.section_titles.append(plain_text(outer(ch)))
                emit("titre", outer(ch), tag)
                continue
            if tag == "a":
                emit("lien", outer(ch), tag, injected=served and bool(INJECTED_LINK.match(ch.raw_start)))
                if not ch.closed:
                    walk(ch)
                continue
            if tag == "img":
                emit("image", ch.raw_start, tag)
                continue
            if tag in FREE or tag not in KNOWN:
                walk(ch)
                continue
            if ch.closed and not ch.h12 and tag not in WRAPPERS:
                text = outer(ch)
                if not (served and SPACER_DIV.match(text)):
                    emit("bloc", text, tag)
                continue
            emit("bloc", ch.raw_start, tag)  # conteneur : balise d'ouverture figee, interieur traite normalement
            walk(ch)
            if ch.closed:
                close = html[html.rfind("<", ch.start, ch.end):ch.end]
                emit("bloc", close, "/" + tag)

    walk(root)
    return sk


def _diff_counters(before: Counter, after: Counter):
    missing = before - after
    extra = after - before
    return list(missing.elements()), list(extra.elements())


def compare_skeletons(avant: Skeleton, apres: Skeleton, served: bool = False, max_msgs: int = 6) -> dict:
    """{code: [messages]} des ecarts du squelette fige (vide si identique).
    served=True : liens injectes par build ignores, images comparees sur toute la zone (build les redistribue)."""
    out: dict[str, list[str]] = {}

    def add(code, msg):
        lst = out.setdefault(code, [])
        if len(lst) < max_msgs:
            lst.append(msg)

    def sec_name(sk, i):
        title = sk.section_titles[i] if i < len(sk.section_titles) else "?"
        return f"section {i} « {title[:50]} »"

    ta, tb = [u.html for u in avant.of("titre")], [u.html for u in apres.of("titre")]
    if ta != tb:
        for i, (x, y) in enumerate(zip(ta, tb)):
            if x != y:
                add("S_TITRES", f"titre {i + 1} change : {Unit('titre', x, 0, '').label(70)} -> {Unit('titre', y, 0, '').label(70)}")
                break
        if len(ta) != len(tb):
            add("S_TITRES", f"nombre de titres {len(ta)} -> {len(tb)}")

    def compare(kind, code, keep, per_section=True):
        ba, bb = avant.by_section(kind, keep), apres.by_section(kind, keep)
        if not per_section:
            ba = {0: sum(ba.values(), Counter())}
            bb = {0: sum(bb.values(), Counter())}
        missing_all, extra_all = [], []
        for s in sorted(set(ba) | set(bb)):
            missing, extra = _diff_counters(ba.get(s, Counter()), bb.get(s, Counter()))
            missing_all += [(s, h) for h in missing]
            extra_all += [(s, h) for h in extra]
        for s2, h in list(extra_all):
            for k, (s1, h1) in enumerate(missing_all):
                if h1 == h:
                    add(code, f"deplace de la section {s1} vers la {sec_name(apres, s2)} : {Unit(kind, h, 0, '').label()}")
                    del missing_all[k]
                    extra_all.remove((s2, h))
                    break
        for s, h in missing_all:
            where = sec_name(avant, s) if per_section else "zone"
            add(code, f"manquant ({where}) : {Unit(kind, h, 0, '').label()}")
        for s, h in extra_all:
            where = sec_name(apres, s) if per_section else "zone"
            add(code, f"en trop ({where}) : {Unit(kind, h, 0, '').label()}")

    compare("lien", "S_LIENS", lambda u: not u.injected)
    if served:
        compare("image", "S_IMAGES", lambda u: True, per_section=False)
        compare("bloc", "S_BLOCS", lambda u: bool(WRAPPER_DIV.match(u.html)), per_section=False)
        compare("bloc", "S_BLOCS", lambda u: not WRAPPER_DIV.match(u.html))
    else:
        compare("image", "S_IMAGES", lambda u: True)
        compare("bloc", "S_BLOCS", lambda u: True)
    return out


def image_sections(sk: Skeleton) -> dict[str, list[int]]:
    """{balise img: [sections]} (pour signaler les images que build a redistribuees dans une autre section)."""
    out: dict[str, list[int]] = {}
    for u in sk.units:
        if u.kind == "image":
            out.setdefault(u.html, []).append(u.section)
        elif u.kind == "bloc" and WRAPPER_DIV.match(u.html):
            for m in re.finditer(r"<img\b[^>]*>", u.html, re.I):
                out.setdefault(m.group(0), []).append(u.section)
    return out
