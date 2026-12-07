"""Reparation 2 : structure figee d'articles dont la page servie ne correspond plus au rendu du build.

Usage (depuis la racine du site) :
  python scripts/rewrite_repair2.py --slugs FICHIER [--root DIR] [--json SORTIE]         plan : une ligne par article
  python scripts/rewrite_repair2.py --slugs FICHIER --apply [--save DIR] [--root DIR]    ecriture, puis fichiers derives
                                                                                         (rewrite_derived.py --apply)

But : apres reparation, la zone du corps de la page servie (de <div class="article-content"> a <!-- CTA SECTION -->)
a le meme squelette fige (titres, liens, images, blocs : rewrite_common.compare_skeletons, encadre cta-box ignore
comme dans controle_rendu.py) que le rendu du build (rewrite_inject.Renderer) du JSON repare. L'article peut ensuite
passer par la chaine normale (redacteur, portail, rewrite_inject.py).

Regles (seul le balisage change ; aucun texte visible n'est ajoute) :
  JSON et page, dans cet ordre
    C1 commentaire <!-- jamais ferme (il cache la suite de la page) : retire ; ce qu'il cachait redevient visible ;
    C5 balise ouvrante de charabia (attributs sans valeur) qui avale l'ouverture d'un bloc (<div ...>, <figure ...>,
       <hN>, liste) : le charabia, cache par le navigateur, est retire jusqu'a cette ouverture, qui redevient une
       balise. Dans le JSON, seuls les mots que la meme balise cache dans la page servie sont retires (le build
       deplace les images : dans le JSON brut la balise court plus loin) ; la suite, visible dans la page, reste ;
  JSON seulement
    J1 ouverture de titre avalee : une fermeture </hN> orpheline dont le texte est, dans la page servie, un titre
       <hN ...>texte</hN> recoit son ouverture <hN> devant ce texte (la page fait foi) ;
    J2 bloc « You Might Also Like » sans son <div> d'ouverture (avale par une pseudo-balise) et page qui montre
       « Ready to Enhance Your Teaching? » : l'ouverture <div class="related-articles" ...> est remise ; sinon la
       regle du build qui retire ce bloc (<h3>You Might Also Like</h3>.* jusqu'a la fin) retire aussi l'encadre
       cta-box et son lien TPT ;
    J3 lien mort <a href='https'> (adresse sans hote) que la page servie n'a plus (correctif L5/LIENS-01 applique aux
       pages seulement) : la balise <a> est retiree, son texte garde ;
    J4 balise a laquelle il manque son > (le texte qui suit est cache) alors que la page montre ce texte : > remis ;
    J5 </figure> orpheline juste apres une image que la page sert dans <figure ...> : l'ouverture de la page est remise ;
  page seulement
    P1 encadre cta-box sans son ouverture alors que le JSON l'a : l'ouverture du JSON est remise devant
       « Ready to Enhance Your Teaching? » ; la fermeture </div> orpheline s'y rattache ;
    P2 cadre d'image du build (<div style="margin: 2.5rem 0;">) dont l'ouverture a ete avalee : remise devant la figure ;
  JSON et page, ensuite
    C2 titre vide (<hN> suivi seulement de blancs avant un bloc) : ouverture retiree ;
    C3 titre non ferme : </hN> pose a la fin de son texte (fin de ligne ou debut du bloc suivant) ; une fermeture
       </p> mal appariee en fin de titre devient </hN> ;
    C4 fermeture orpheline </div>, </section>, </figure> (aucune ouverture) : retiree (dans le JSON, sauf celles
       que les regles du build apparient).
Zone de la page : strategies essayees dans l'ordre, la premiere qui passe tous les controles est gardee :
  A regles appliquees a la zone servie ; B fusion a trois voies (rewrite_inject.merge3 : base = rendu du JSON d'avant,
  servie = zone apres A, neuve = rendu du JSON repare), puis C rendu du JSON repare, chacune avec reprise des lignes
  servies equivalentes (memes balises, meme texte visible : liens internes, correctif L5 #C2410C) puis sans.
  Page saine mais rendu CASSE a cause d'un cadre d'image place autrement par le build actuel : P3, zone recalee
  sur le rendu (strategies B et C seulement).
Controles avant toute ecriture (sinon l'article est REFUSE et rien n'est ecrit) : squelette de la zone = squelette du
rendu (ecarts d'images seuls toleres : RENDU IMAGES) ; liens TPT, liens internes, images, titres : aucune baisse ;
correctif L5 du bouton freebies garde ; defauts de structure : aucune hausse ; sommaire : aucune entree perdue ; texte
visible identique a celui de la zone apres A (seule exception : ce qu'un commentaire non ferme cachait) ; ecart de
texte entre la zone et le rendu du JSON repare : pas plus grand qu'avant, dans chaque sens (un ecart ancien est
garde et signale) ; hors zone identique (temps de lecture affiche excepte, s'il change) ; JSON : seuls content,
word_count et reading_time changent (rewrite_inject.plan_json).
Ecriture : sauvegarde octet pour octet dans SAVE/<slug>/ si --save (jamais ecrasee), puis JSON et page en tout ou rien.
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rewrite_common as rc  # noqa: E402
import rewrite_inject as ri  # noqa: E402
import rewrite_repair as rr  # noqa: E402

HEADING = re.compile(r"h[1-6]", re.I)
BLOCK_START = re.compile(r"<(?:p|div|h[1-6]|ul|ol|li|figure|table|blockquote|section|details|aside|nav|img)\b", re.I)
RELATED_H3 = re.compile(r"<h3[^>]*>You M(?:ight|ay) Also Like</h3>", re.I)
RELATED_OK = re.compile(r"<div[^>]*>\s*<h3[^>]*>You M(?:ight|ay) Also Like</h3>", re.I)
RELATED_OPEN = ('<div class="related-articles" style="background: var(--card-bg, #f8fafc); border: 1px solid '
                'var(--bord, #e2e8f0); border-radius: 12px; padding: 24px; margin: 30px 0;">')
CTA_OPEN = re.compile(r'<div class="cta-box"[^>]*>')
READY_H3 = re.compile(r'[ \t]*<h3 style="color: white; margin-bottom: 15px;">Ready to Enhance Your Teaching\?</h3>')
DEAD_LINK = re.compile(r"""<a\s+href=(["'])(?:https?|https?:|https?://)\1[^>]*>(.*?)</a>""", re.I | re.S)
TPT = "teacherspayteachers.com"
L5_MARK = 'style="background: #C2410C;'  # correctif de contraste L5/A11Y du bouton freebies, pose dans les pages seules
BOOLEAN = {"allowfullscreen", "async", "defer", "hidden", "disabled", "checked", "open", "controls", "autoplay",
           "muted", "loop", "playsinline", "itemscope", "novalidate", "required", "selected", "readonly", "multiple",
           "download", "reversed", "nomodule", "inert"}
INLINE = frozenset("a strong em b i u span br small mark sub sup code cite q s abbr time font".split())


# ── Lecture : elements, orphelins, balises de charabia ─────────────────────────────────────────

class _Scan(HTMLParser):
    """Arbre tolerant (meme lecture que rewrite_common._Tree) : titres non fermes, fermetures orphelines,
    balises ouvrantes a attributs de charabia, avec leurs positions."""

    TRACK = {"h1", "h2", "h3", "h4", "h5", "h6", "div", "section", "figure"}

    def __init__(self, src: str):
        super().__init__(convert_charrefs=True)
        self.src = src
        self.line_starts = [0] + [m.end() for m in re.finditer("\n", src)]
        self.stack: list[list] = []  # [tag, start, raw, closed]
        self.nodes: list[list] = []
        self.orphans: list[tuple[int, int, str]] = []
        self.junk: list[tuple[int, int, str, list]] = []
        self.swallow: list[tuple[int, int, str]] = []  # balises ouvrantes qui contiennent un « < » (balise avalee)

    def _off(self) -> int:
        line, col = self.getpos()
        return self.line_starts[line - 1] + col

    def handle_starttag(self, tag, attrs):
        start, raw = self._off(), self.get_starttag_text() or ""
        bad = [k for k, v in attrs if v is None and k not in BOOLEAN]
        if len(bad) >= 2:
            self.junk.append((start, start + len(raw), tag, bad))
        if "<" in raw[1:]:
            self.swallow.append((start, start + len(raw), tag))
        if tag in self.TRACK:
            node = [tag, start, raw, False]
            self.stack.append(node)
            self.nodes.append(node)

    def handle_endtag(self, tag):
        if tag not in self.TRACK:
            return
        start = self._off()
        for k in range(len(self.stack) - 1, -1, -1):
            if self.stack[k][0] == tag:
                self.stack[k][3] = True
                del self.stack[k:]
                return
        gt = self.src.find(">", start)
        self.orphans.append((start, gt + 1 if gt >= 0 else len(self.src), tag))


def scan(src: str) -> _Scan:
    p = _Scan(src)
    p.feed(src)
    p.close()
    return p


def _edit(s: str, edits: list[tuple[int, int, str]]) -> str:
    """Remplacements (debut, fin, texte) sans chevauchement, appliques de la fin vers le debut."""
    for a, b, rep in sorted(edits, reverse=True):
        s = s[:a] + rep + s[b:]
    return s


# ── Regles communes (JSON et page) ──────────────────────────────────────────────────────────────

def fix_comment(s: str) -> tuple[str, list[str]]:
    """C1 : un <!-- sans --> apres lui cache toute la suite : retire."""
    k = s.rfind("<!--")
    if k >= 0 and s.find("-->", k + 4) < 0:
        return s[:k] + s[k + 4:], ["C1 commentaire non ferme retire"]
    return s, []


def fix_headings(s: str) -> tuple[str, list[str]]:
    """C2 titre vide : ouverture retiree ; C3 titre non ferme : fermeture posee a la fin de son texte."""
    edits, notes = [], []
    for tag, start, raw, closed in scan(s).nodes:
        if closed or not HEADING.fullmatch(tag):
            continue
        body = start + len(raw)
        m = BLOCK_START.search(s, body)
        stop = m.start() if m else len(s)
        run = s[body:stop]
        if not rr.visible(run).strip():
            edits.append((start, body, ""))
            notes.append(f"C2 titre <{tag}> vide retire")
            continue
        lines = run.split("\n")
        k = next(i for i, line in enumerate(lines) if rr.visible(line).strip())
        text = "\n".join(lines[:k + 1]).rstrip()
        end = body + len(text)
        mis = re.search(r"</p\s*>$", text, re.I)
        if mis:
            edits.append((body + mis.start(), end, f"</{tag}>"))
        else:
            edits.append((end, end, f"</{tag}>"))
        notes.append(f"C3 titre <{tag}> ferme ({len(rr.visible(text).split())} mots)")
    return _edit(s, edits), notes


BUILD_PAIRS = (re.compile(r'<div[^>]*>\s*<h3[^>]*>You M(?:ight|ay) Also Like</h3>.*?</div>\s*(?:</div>)?', re.S | re.I),
               re.compile(r"<figure[^>]*>.*?</figure>", re.S))


def fix_orphans(s: str, source: bool = False) -> tuple[str, list[str]]:
    """C4 : fermeture orpheline d'un bloc (div, section, figure) retiree. Dans le JSON (source=True), une fermeture
    que les expressions du build apparient (bloc « You Might Also Like » retire, figure deplacee) est gardee."""
    kept = [m.span() for rx in BUILD_PAIRS for m in rx.finditer(s)] if source else []
    orph = [(a, b, t) for a, b, t in scan(s).orphans if t in ("div", "section", "figure")
            and not any(x <= a and b <= y for x, y in kept)]
    return _edit(s, [(a, b, "") for a, b, _ in orph]), [f"C4 fermeture orpheline </{t}> retiree" for *_, t in orph]


SWALLOWED = re.compile(r"<(div|figure|section|h[1-6]|table|details|blockquote|aside|nav|ul|ol)\b[^<>]*>", re.I)


def _served_hidden(hidden: str, served: str) -> int:
    """Nombre de mots du charabia du JSON caches aussi dans la page : la meme balise de la page servie cache un
    debut strict (mot a mot) du charabia du JSON. 0 si aucune balise de la page ne correspond."""
    words = hidden.split()
    for a, b, _ in scan(served).swallow:
        praw = served[a:b]
        k = praw.rfind("<")
        pw = praw[:k].split() if k > 0 else []
        if 4 <= len(pw) < len(words) and words[:len(pw)] == pw:
            return len(pw)
    return 0


def fix_swallowed(s: str, served: str | None = None) -> tuple[str, list[str]]:
    """C5 : balise ouvrante de charabia (attributs sans valeur) qui finit par l'ouverture d'un bloc (<div ...>,
    <figure ...>, <hN ...>) : le navigateur cache tout le charabia et n'ouvre pas le bloc. Le charabia cache est
    retire jusqu'a cette ouverture, qui redevient une balise (le texte visible ne change pas).
    Dans le JSON (served = zone servie), le build deplace les images et pose des liens : la meme balise cache
    moins de mots dans la page que dans le JSON brut. Seuls les mots caches dans la page sont alors retires ; la
    suite, visible dans la page, reste du texte (passes repetees : la suite peut contenir une autre balise)."""
    if served is not None:
        notes: list[str] = []
        for _ in range(6):
            s, n = _fix_swallowed_once(s, served)
            notes += n
            if not n:
                break
        return s, notes
    return _fix_swallowed_once(s, None)


def _fix_swallowed_once(s: str, served: str | None) -> tuple[str, list[str]]:
    edits, notes = [], []
    for a, b, tag in scan(s).swallow:
        raw = s[a:b]
        k = raw.rfind("<")
        if k <= 0 or not SWALLOWED.fullmatch(raw[k:]):
            continue
        cut = a
        while cut > 0 and s[cut - 1] in " \t":
            cut -= 1
        n = _served_hidden(raw[:k], served) if served is not None else 0
        if n:
            end = list(re.finditer(r"\S+", raw[:k]))[n - 1].end()
            edits.append((cut, a + end, ""))
            notes.append(f"C5 balise de charabia <{tag} ...> : {n} mots caches dans la page retires, "
                         f"{len(raw[end:k].split())} mots visibles dans la page gardes")
            continue
        ws = re.search(r"\s*$", raw[:k]).group(0)
        edits.append((cut, a + k, ws if "\n" in ws else (" " if cut < a or ws else "")))
        name = SWALLOWED.fullmatch(raw[k:]).group(1).lower()
        cls = re.search(r'class="([^"]*)"', raw[k:])
        notes.append(f"C5 balise de charabia <{tag} ...> ({len(raw[:k].split())} mots caches) retiree : "
                     f"<{name}{' ' + cls.group(1) if cls else ''}> redevient une balise")
    return _edit(s, edits), notes


def fix_common(s: str, source: bool = False) -> tuple[str, list[str]]:
    notes: list[str] = []
    for rule in (fix_comment, fix_swallowed, fix_headings, lambda x: fix_orphans(x, source)):
        s, n = rule(s)
        notes += n
    return s, notes


# ── Regles du JSON ──────────────────────────────────────────────────────────────────────────────

def _heading_texts(zone: str) -> dict[str, set[str]]:
    """{hN: textes visibles normalises} des titres fermes de la zone servie."""
    out: dict[str, set[str]] = {}
    for m in re.finditer(r"<(h[1-6])\b[^>]*>(.*?)</\1\s*>", zone, re.I | re.S):
        out.setdefault(m.group(1).lower(), set()).add(_norm(rr.visible(m.group(2))))
    return out


def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", t).strip()


def fix_json_openers(content: str, zone: str) -> tuple[str, list[str]]:
    """J1 : </hN> orpheline dont le texte est un titre de la page servie : ouverture <hN> remise devant ce texte."""
    served = _heading_texts(zone)
    edits, notes = [], []
    for a, _, tag in [o for o in scan(content).orphans if HEADING.fullmatch(o[2])]:
        gt = content.rfind(">", 0, a)
        start = gt + 1
        text = content[start:a]
        lead = len(text) - len(text.lstrip())
        level = tag.lower()
        # le build change h1 en h2 (SEO-09) : un </h1> du JSON est un h2 de la page
        candidates = served.get("h2" if level == "h1" else level, set())
        if text.strip() and _norm(rr.visible(text)) in candidates:
            edits.append((start + lead, start + lead, f"<{tag}>"))
            notes.append(f"J1 ouverture <{tag}> remise ({_norm(text)[:40]})")
    return _edit(content, edits), notes


def fix_json_related(content: str, zone: str) -> tuple[str, list[str]]:
    """J2 : ouverture du bloc « You Might Also Like » remise (le build retire alors ce bloc seul, pas la suite), si la
    page servie montre l'encadre cta-box ; sinon rien (un encadre absent de la page n'est pas ajoute)."""
    m = RELATED_H3.search(content)
    if not m or RELATED_OK.search(content) or "Ready to Enhance Your Teaching?" not in zone:
        return content, []
    line = content.rfind("\n", 0, m.start()) + 1
    indent = content[line:m.start()]
    if indent.strip():  # du texte avant le titre sur la meme ligne : ouverture posee juste devant le titre
        return content[:m.start()] + RELATED_OPEN + "\n    " + content[m.start():], ["J2 ouverture du bloc related-articles remise"]
    return content[:line] + RELATED_OPEN + "\n" + content[line:], ["J2 ouverture du bloc related-articles remise"]


def fix_json_dead_links(content: str, zone: str) -> tuple[str, list[str]]:
    """J3 : <a href='https'> (sans hote) absent de la page servie : balise retiree, texte garde."""
    notes = []

    def sub(m):
        if m.group(0).split(">", 1)[0] in zone:
            return m.group(0)
        notes.append(f"J3 lien mort retire ({_norm(m.group(2))[:40]})")
        return m.group(2)

    return DEAD_LINK.sub(sub, content), notes


def fix_json_figures(content: str, zone: str) -> tuple[str, list[str]]:
    """J5 : </figure> orpheline juste apres une image dont la page servie a le cadre <figure ...><img meme src> :
    l'ouverture de la page est remise devant l'image (la page fait foi)."""
    edits, notes = [], []
    for a, _, tag in [o for o in scan(content).orphans if o[2] == "figure"]:
        img = None
        for m in re.finditer(r"<img\b[^>]*>", content[:a]):
            img = m
        if img is None or content[img.end():a].strip() or content[:img.start()].rstrip().endswith(">"):
            continue
        src = re.search(r"""\bsrc=(["'])(.*?)\1""", img.group(0))
        if not src:
            continue
        served = re.search(r"(<figure\b[^>]*>)\s*<img\b[^>]*\bsrc=([\"'])" + re.escape(src.group(2)) + r"\2", zone)
        if served:
            edits.append((img.start(), img.start(), served.group(1)))
            notes.append(f"J5 ouverture {served.group(1)} remise devant l'image")
    return _edit(content, edits), notes


def fix_json_hidden(content: str, zone: str) -> tuple[str, list[str]]:
    """J4 : balise ouvrante sans « > » apres son nom (<p suivi de texte) : le texte, lu comme attributs, est cache
    dans le rendu du build alors que la page servie le montre : la balise est fermee juste apres son nom."""
    shown = " " + visible_text(zone) + " "
    edits, notes = [], []
    for a, b, tag, bad in scan(content).junk:
        raw = content[a:b]
        head = len(tag) + 1
        if raw[:head].lower() != f"<{tag}" or tag not in rc.KNOWN or tag in rc.VOID:
            continue
        words = visible_text(raw[head:-1].replace("<", " ")).split()[:8]
        if len(words) >= 4 and f" {' '.join(words)} " in shown:
            edits.append((a + head, a + head, ">"))
            notes.append(f"J4 balise <{tag}> fermee apres son nom (texte cache que la page montre)")
    return _edit(content, edits), notes


def _apply(s: str, rules) -> tuple[str, list[str]]:
    notes: list[str] = []
    for rule in rules:
        s, n = rule(s)
        notes += n
    return s, notes


def fix_json(content: str, zone: str) -> tuple[str, list[str]]:
    return _apply(content, (fix_comment, lambda c: fix_swallowed(c, zone), lambda c: fix_json_openers(c, zone),
                            lambda c: fix_json_related(c, zone), lambda c: fix_json_dead_links(c, zone),
                            lambda c: fix_json_hidden(c, zone), lambda c: fix_json_figures(c, zone),
                            fix_headings, lambda c: fix_orphans(c, source=True)))


# ── Regles de la page ───────────────────────────────────────────────────────────────────────────

def fix_page_cta(zone: str, content: str) -> tuple[str, list[str]]:
    """P1 : ouverture de l'encadre cta-box remise devant « Ready to Enhance » quand la page ne l'a plus."""
    cta = CTA_OPEN.search(content)
    if not cta or 'class="cta-box"' in zone:
        return zone, []
    m = READY_H3.search(zone)
    if not m:
        return zone, []
    return zone[:m.start()] + cta.group(0) + "\n" + zone[m.start():], ["P1 ouverture de l'encadre cta-box remise"]


WRAPPER_OPEN = '<div style="margin: 2.5rem 0;">'


def fix_page_wrappers(zone: str) -> tuple[str, list[str]]:
    """P2 : cadre d'image du build dont l'ouverture a ete avalee (texte, puis <figure ...>...</figure></div>
    orpheline) : l'ouverture <div style="margin: 2.5rem 0;"> est remise devant la figure, a la ligne."""
    edits, notes = [], []
    for a, _, tag in scan(zone).orphans:
        if tag != "div" or not zone[:a].rstrip().endswith("</figure>"):
            continue
        f = zone.rfind("<figure", 0, a)
        if f < 0 or zone[:f].endswith(WRAPPER_OPEN) or "</figure>" in zone[f:a].rstrip()[:-len("</figure>")]:
            continue
        cut = f
        while cut > 0 and zone[cut - 1] in " \t":
            cut -= 1
        edits.append((cut, f, ("" if zone[:cut].endswith("\n") else "\n") + WRAPPER_OPEN))
        notes.append("P2 ouverture du cadre d'image remise")
    return _edit(zone, edits), notes


def fix_page(zone: str, content: str) -> tuple[str, list[str]]:
    return _apply(zone, (fix_comment, fix_swallowed, lambda z: fix_page_cta(z, content), fix_page_wrappers,
                         fix_headings, fix_orphans))


# ── Mesures et controles ────────────────────────────────────────────────────────────────────────

TOC = re.compile(r'<div class="toc-container.*?</ul>\s*</div>', re.S)


def visible_text(zone: str) -> str:
    """Texte visible hors sommaire (le sommaire suit les titres : compare a part), espaces normalises."""
    t = rr.visible(TOC.sub(" ", zone, count=1))
    return re.sub(r" ([.,;:!?])", r"\1", re.sub(r"\s+", " ", t)).strip()


def toc_entries(zone: str) -> list[str]:
    m = TOC.search(zone)
    return [_norm(rr.visible(x)) for x in re.findall(r"<li[^>]*>(.*?)</li>", m.group(0), re.S)] if m else []


def counts(zone: str) -> dict:
    """Comptes lus par html.parser (commentaires exclus) : liens TPT, liens internes, images, titres, mots visibles."""
    ev = rr.events(zone)
    tpt = internal = images = 0
    titles: list[str] = []
    cur = None
    for e in ev:
        if e[0] == "S":
            tag, attrs = e[1], dict(e[2])
            if cur is not None and tag not in INLINE:
                titles.append(_norm(" ".join(cur)))
                cur = None
            if tag == "a":
                href = attrs.get("href") or ""
                if TPT in href:
                    tpt += 1
                elif href.startswith(("/", "../", "./")) or "littlesmartgenius.com" in href:
                    internal += 1
            elif tag == "img":
                images += 1
            elif HEADING.fullmatch(tag):
                cur = []
        elif e[0] == "E" and cur is not None and HEADING.fullmatch(e[1]):
            titles.append(_norm(" ".join(cur)))
            cur = None
        elif e[0] == "D" and cur is not None:
            cur.append(e[1])
    if cur is not None:
        titles.append(_norm(" ".join(cur)))
    return {"tpt": tpt, "internes": internal, "images": images, "titres": [t for t in titles if t],
            "mots": len(rr.visible(zone).split()), "defauts": defects(zone)}


def defects(s: str) -> int:
    """Defauts de structure : blocs et titres non fermes, fermetures orphelines, commentaire non ferme."""
    sc = scan(s)
    k = s.rfind("<!--")
    return (sum(not n[3] for n in sc.nodes) + sum(t in sc.TRACK for *_, t in sc.orphans)
            + (k >= 0 and s.find("-->", k + 4) < 0))


def render_gaps(zone: str, base: str) -> tuple[list[str], list[str]]:
    """(images, structure) : ecarts du squelette fige entre la zone et le rendu, classes comme controle_rendu.py."""
    msgs = rc.compare_skeletons(rc.skeleton(zone, served=True), rc.skeleton(base, served=True), served=True)
    images, structure = [], []
    for code, items in msgs.items():
        for m in items:
            if 'class="cta-box"' in m:
                continue
            (images if code in ("S_BLOCS", "S_IMAGES") and "<img" in m else structure).append(f"{code} {m}")
    return images, structure


def verdict(zone: str, base: str) -> str:
    images, structure = render_gaps(zone, base)
    return "CASSE" if structure else "IMAGES" if images else "OK"


def text_gap(zone: str, base: str) -> tuple[int, int]:
    """Mots visibles de la zone absents du rendu du build, et mots du rendu absents de la zone (sommaire exclu)."""
    a, b = visible_text(zone).split(), visible_text(base).split()
    ops = [o for o in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if o[0] != "equal"]
    return sum(i2 - i1 for _, i1, i2, _, _ in ops), sum(j2 - j1 for _, _, _, j1, j2 in ops)


def loss(before: dict, after: dict) -> list[str]:
    out = [f"{k} {before[k]} -> {after[k]}" for k in ("tpt", "internes", "images") if after[k] < before[k]]
    missing = list((Counter(before["titres"]) - Counter(after["titres"])).elements())
    if missing:
        out.append(f"titres perdus x{len(missing)} : {missing[0][:60]}")
    return out


# ── Plan par article ────────────────────────────────────────────────────────────────────────────

@dataclass
class Result:
    slug: str
    etat: str = "ERREUR"
    regles: list = field(default_factory=list)
    strategie: str = ""
    rendu: str = ""
    avant: dict = field(default_factory=dict)
    apres: dict = field(default_factory=dict)
    motifs: list = field(default_factory=list)
    info: dict = field(default_factory=dict)
    write: tuple | None = None

    def line(self) -> str:
        a, b = self.avant, self.apres
        s = f"{self.etat} {self.slug}"
        if a and b:
            s += (f" | rendu {self.rendu} | {self.strategie} | TPT {a['tpt']}->{b['tpt']} internes {a['internes']}->"
                  f"{b['internes']} images {a['images']}->{b['images']} titres {len(a['titres'])}->{len(b['titres'])} "
                  f"mots visibles {a['mots']}->{b['mots']} defauts {a['defauts']}->{b['defauts']}")
        if self.regles:
            s += " | " + " ; ".join(dict.fromkeys(self.regles))
        if self.motifs:
            s += " | REFUS : " + " ; ".join(self.motifs[:4])
        return s


def _key(line: str) -> tuple:
    """Cle d'equivalence d'une ligne : balises entieres (un lien <a> par son seul href) et texte visible, liens internes
    poses par le build deroules."""
    line = re.sub(r'<a href="[^"]*" class="internal-link"[^>]*>(.*?)</a>', r"\1", line)
    tags = tuple(f"a {rc.attr(t, 'href')}" if re.match(r"<a\b", t, re.I) else t
                 for t in re.findall(r"</?[A-Za-z][^>]*>", line))
    return tags, visible_text(line)


WELL_FORMED_TAG = re.compile(r"""</?[A-Za-z][A-Za-z0-9]*(?:\s+[A-Za-z_:][-A-Za-z0-9_:.]*(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s"'<>=`]+))?)*\s*/?>""")


def _clean(line: str) -> bool:
    """Ligne lisible seule : balises bien formees, aucun « < » ni « > » hors balise (pas de charabia a cheval)."""
    rest = WELL_FORMED_TAG.sub("", line)
    return "<" not in rest and ">" not in rest


def keep_served(lines: list[str], served: list[str]) -> list[str]:
    """Une ligne du rendu absente de la zone servie, equivalente (memes balises, meme texte visible) a une ligne servie
    unique, reprend les octets servis : liens internes poses par le build et correctifs L5 (couleur #C2410C)."""
    have = set(served)
    index: dict[tuple, list[str]] = {}
    for line in served:
        if line.strip() and _clean(line):
            index.setdefault(_key(line), []).append(line)
    out = []
    for line in lines:
        cand = index.get(_key(line), []) if line not in have and line.strip() and _clean(line) else []
        out.append(cand[0] if len(set(cand)) == 1 else line)
    return out


def _tags(line: str) -> list[str]:
    """Suite des balises d'une ligne, liens internes poses par le build exclus (une correction servie n'est reprise
    que si elle ne change aucune balise)."""
    line = re.sub(r'<a href="[^"]*" class="internal-link"[^>]*>(.*?)</a>', r"\1", line)
    return [m.lower() for m in re.findall(r"</?[A-Za-z][A-Za-z0-9]*", line)]


def plan(slug: str, root: Path, renderer: ri.Renderer) -> Result:
    res = Result(slug)
    json_path = rc.find_json(slug, root)
    html_path = rc.articles_dir(root) / f"{slug}.html"
    old_json, data = rc.load_json(json_path)
    old_html = html_path.read_bytes()
    page = ri.Page.parse(old_html)
    content = data.get("content", "")
    base_old = renderer.zone(data, slug, content)
    res.info["rendu_avant"] = verdict(page.zone, base_old)
    gap_old = text_gap(page.zone, base_old)

    new_content, notes_j = fix_json(content, page.zone)
    zone_a, notes_p = fix_page(page.zone, new_content)
    res.regles = [f"JSON {n}" for n in notes_j] + [f"page {n}" for n in notes_p]
    res.avant = counts(page.zone)
    expected_text = visible_text(zone_a)
    if new_content == content and zone_a == page.zone:
        if res.info["rendu_avant"] != "CASSE":
            res.etat, res.rendu, res.apres = "SAIN", res.info["rendu_avant"], res.avant
            return res
        res.regles = ["page P3 zone recalee sur le rendu du build (cadre d'image place autrement par le build actuel)"]

    base_new = base_old if new_content == content else renderer.zone(data, slug, new_content)
    b_lines, o_lines, t_lines = base_old.split("\n"), zone_a.split("\n"), base_new.split("\n")
    drift = {k: v for k, v in ri.drift_map(b_lines, page.zone.split("\n")).items() if _tags(k) == _tags(v)}
    merged = ri.merge3(b_lines, o_lines, t_lines)[0]
    rebuilt = [drift.get(x, x) for x in t_lines]
    candidates = [("A regles sur la zone servie", zone_a),
                  ("B fusion 3 voies + lignes servies", "\n".join(keep_served(merged, o_lines))),
                  ("C rendu du JSON repare + lignes servies", "\n".join(keep_served(rebuilt, o_lines))),
                  ("B fusion 3 voies", "\n".join(merged)),
                  ("C rendu du JSON repare", "\n".join(rebuilt))]
    best, refus = None, []
    for name, zone in candidates:
        v = verdict(zone, base_new)
        after = counts(zone)
        motifs = []
        if v == "CASSE":
            motifs.append("rendu CASSE : " + render_gaps(zone, base_new)[1][0][:140])
        motifs += [f"perte {x}" for x in loss(res.avant, after)]
        if zone.count(L5_MARK) < page.zone.count(L5_MARK):
            motifs.append(f"correctif L5 (bouton {L5_MARK}) perdu")
        if after["defauts"] > res.avant["defauts"]:
            motifs.append(f"defauts de structure {res.avant['defauts']} -> {after['defauts']} (le rendu du build en ajoute)")
        lost_toc = list((Counter(toc_entries(page.zone)) - Counter(toc_entries(zone))).elements())
        if lost_toc:
            motifs.append(f"sommaire : {len(lost_toc)} entree(s) perdue(s)")
        if visible_text(zone) != expected_text:
            got, exp = visible_text(zone).split(), expected_text.split()
            ops = difflib.SequenceMatcher(None, exp, got, autojunk=False).get_opcodes()
            add = sum(j2 - j1 for op, i1, i2, j1, j2 in ops if op in ("insert", "replace"))
            rem = sum(i2 - i1 for op, i1, i2, j1, j2 in ops if op in ("delete", "replace"))
            motifs.append(f"texte visible change (+{add} / -{rem} mots)")
        gap = text_gap(zone, base_new)
        if gap[0] > gap_old[0] or gap[1] > gap_old[1]:
            motifs.append(f"texte page/rendu du JSON plus divergent qu'avant (page seule {gap_old[0]}->{gap[0]}, "
                          f"rendu seul {gap_old[1]}->{gap[1]} mots)")
        refus.append(f"{name.split(" + ")[0][:16]} : " + " ; ".join(motifs) if motifs else f"{name.split(" + ")[0][:16]} : rendu {v}")
        if not motifs and (best is None or (best[2] == "IMAGES" and v == "OK")):
            best = (name, zone, v, after, gap)
        if best and best[2] == "OK":
            break
    if best is None:
        res.etat, res.motifs = "REFUS", refus
        res.apres = counts(candidates[0][1])
        res.rendu = f"{res.info['rendu_avant']}->CASSE"
        return res
    name, zone, v, after, gap = best
    res.strategie, res.apres, res.rendu = name, after, f"{res.info['rendu_avant']}->{v}"

    try:
        new_json, new_data = ri.plan_json(old_json, data, new_content)
    except ri.InjectError as exc:
        res.etat, res.motifs = "REFUS", [f"JSON : {exc}"]
        return res
    rt_old, rt_new = data.get("reading_time"), new_data.get("reading_time")
    prefix = page.prefix
    if rt_new != rt_old:
        if len(ri.RT_SPAN.findall(prefix)) != 1:
            res.etat, res.motifs = "REFUS", ["temps de lecture affiche introuvable ou multiple"]
            return res
        prefix = ri.RT_SPAN.sub(lambda m: m.group(0).replace(f"; {m.group(1)} min", f"; {rt_new} min"), prefix, count=1)
    new_html = page.assemble(prefix, zone)
    page_fails, _ = ri.check_page(page, new_html, rt_old, rt_new)
    page_fails = [f for f in page_fails if not f.startswith("S_")]  # le squelette change ici a dessein
    if page_fails:
        res.etat, res.motifs = "REFUS", [f"page : {f}" for f in page_fails]
        return res
    res.info.update(mots_json=f"{data.get('word_count')} -> {new_data.get('word_count')}", lecture=f"{rt_old} -> {rt_new}",
                    lignes_zone_changees=sum(op != "equal" for op, *_ in difflib.SequenceMatcher(
                        None, page.zone.split("\n"), zone.split("\n"), autojunk=False).get_opcodes()))
    if gap_old != (0, 0) or gap != (0, 0):
        res.info["texte_page_seule_rendu_seul"] = f"{gap_old[0]}/{gap_old[1]} -> {gap[0]}/{gap[1]}"
    res.etat = "OK"
    res.write = (json_path, old_json, new_json, html_path, old_html, new_html)
    return res


def save_and_write(res: Result, save: Path | None) -> None:
    json_path, old_json, new_json, html_path, old_html, new_html = res.write
    if save:
        d = save / res.slug
        d.mkdir(parents=True, exist_ok=True)
        for src, data in ((json_path, old_json), (html_path, old_html)):
            if not (d / src.name).exists():
                (d / src.name).write_bytes(data)
        manifest = {"slug": res.slug, "regles": res.regles, "strategie": res.strategie,
                    "sha256": {"json_avant": rc.sha256(old_json), "json_apres": rc.sha256(new_json),
                               "html_avant": rc.sha256(old_html), "html_apres": rc.sha256(new_html)}}
        (d / "reparation2.json").write_bytes(json.dumps(manifest, indent=1, ensure_ascii=False).encode("utf-8"))
    ri.write_pair(json_path, new_json, old_json, html_path, new_html)


def read_slugs(path: Path) -> list[str]:
    return [line.split("\t")[0].strip() for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.startswith("#")]


def main(argv: list[str]) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--slugs", required=True)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--save")
    ap.add_argument("--root", default=str(rc.PROJECT_ROOT))
    ap.add_argument("--json")
    ap.add_argument("--sans-derives", action="store_true", help="ne pas lancer rewrite_derived.py apres l'ecriture")
    args = ap.parse_args(argv)
    root = Path(args.root)
    renderer = ri.Renderer(root)
    results, n = [], {"OK": 0, "REFUS": 0, "SAIN": 0, "ERREUR": 0}
    for slug in read_slugs(Path(args.slugs)):
        try:
            res = plan(slug, root, renderer)
        except (ri.InjectError, FileNotFoundError, ValueError) as exc:
            res = Result(slug, motifs=[f"{type(exc).__name__}: {exc}"[:200]])
        n[res.etat] += 1
        if res.etat == "OK" and args.apply:
            save_and_write(res, Path(args.save) if args.save else None)
        print(res.line())
        results.append(res)
    touched = [r.slug for r in results if r.etat == "OK"]
    if args.json:
        rows = [{k: v for k, v in r.__dict__.items() if k != "write"} for r in results]
        Path(args.json).write_bytes(json.dumps(rows, indent=1, ensure_ascii=False).encode("utf-8"))
    print(f"REPARATION2 {'APPLIQUEE' if args.apply else 'PLAN'} total={len(results)} ok={n['OK']} refus={n['REFUS']} "
          f"sain={n['SAIN']} erreur={n['ERREUR']}")
    code = 1 if n["ERREUR"] else 0
    if args.apply and touched and not args.sans_derives:
        # articles sans resume Medium (ni fichier ni objet suivi) : derives sans la partie Medium
        no_md = [s for s in touched if not has_medium(root, s)]
        for group, extra in (([s for s in touched if s not in no_md], []), (no_md, ["--sans-medium"])):
            if group:
                code = code or run_derived(root, group, extra)
    return code


def has_medium(root: Path, slug: str) -> bool:
    rel = f"outputs/medium/{slug}.md"
    if (root / rel).exists():
        return True
    return subprocess.run(["git", "cat-file", "-e", f":{rel}"], cwd=root, capture_output=True).returncode == 0


def run_derived(root: Path, slugs: list[str], extra: list[str]) -> int:
    lst = root / "data" / "rewrite_repair2_derives.txt"
    lst.write_bytes(("\n".join(slugs) + "\n").encode("utf-8"))
    try:
        proc = subprocess.run([sys.executable, str(Path(__file__).resolve().parent / "rewrite_derived.py"),
                               "--slugs", str(lst), "--apply", *extra], cwd=root, capture_output=True, text=True,
                              encoding="utf-8")
    finally:
        lst.unlink()
    tail = (proc.stdout or "").strip().splitlines()[-2:] + (proc.stderr or "").strip().splitlines()[-1:]
    print(f"DERIVES {len(slugs)} article(s){' ' + ' '.join(extra) if extra else ''} : "
          + ("OK" if proc.returncode == 0 else f"ECHEC code {proc.returncode}") + " | " + " | ".join(tail))
    return proc.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
