"""Controle machine du style humain d'un article du blog (criteres C1 a C8), hors ligne, sans API.

But : qualite et lisibilite pour le lecteur, pas tromper un detecteur. Chaque critere est mesure par
script ; un article est conforme quand tous passent. Les seuils sont dans THRESHOLDS (calibres sur le
corpus du site, voir ETAT_conversion_site.md).

  C1 voix        : le texte s'adresse au lecteur (you/your dans assez de phrases)
  C2 variete     : longueurs de phrases variees (ecart-type, courtes, longues, pas de suite monotone)
  C3 concret     : chiffres, ages, durees, noms + exemples explicites
  C4 formules    : 0 tournure creuse typique d'IA (BANNED_PHRASES) et transitions plafonnees
  C5 structure   : (corpus) ouverture, plan en H2 et paragraphes non repetes d'un article a l'autre
  C6 experience  : 0 fausse experience personnelle, 0 faux titre ou diplome d'auteur
  C7 affirmation : 0 affirmation non verifiable (« fact-checked », « scientifically proven », pourcentage sans source)
  C8 encodage    : 0 caractere de remplacement U+FFFD (texte abime)
  C9 coherence   : 0 passage incoherent (suite de mots sans syntaxe, « salade de mots » dans une phrase de plus de 60 mots)

Usage : python humanize_check.py fichier.json [...]   (code 0 si tout est conforme, 1 sinon)
"""

from __future__ import annotations

import html as htmllib
import json
import re
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

# Planchers de lisibilite. Calibres le 2026-11-27 sur les articles propres du site (phrases <= 60 mots) :
# C1 = percentile 25, C2 = rejette les ~15 a 20 % de textes les plus monotones, C3 = percentile 10.
# A reviser quand les premiers articles ecrits par Claude auront ete mesures (voir ETAT_conversion_site.md).
THRESHOLDS = {
    "you_share_min": 0.12,        # C1 : part des phrases qui disent you/your
    "len_stdev_min": 5.5,         # C2 : ecart-type de la longueur des phrases (mots)
    "short_share_min": 0.15,      # C2 : phrases de 8 mots ou moins
    "long_share_min": 0.04,       # C2 : phrases de 22 mots ou plus
    "same_len_run_max": 6,        # C2 : phrases consecutives de meme longueur (+-2 mots)
    "concrete_per_1000_min": 8.0,  # C3 : chiffres, ages, durees, materiaux
    "examples_min": 1,            # C3 : exemples explicites (« for example », « such as »...)
    "transitions_per_1000_max": 6.0,  # C4
    "min_words": 400,             # en dessous, l'article est trop court pour etre juge
    "salad_min_words": 60,        # C9 : une phrase plus longue ET sans mots-outils est un passage incoherent
    "salad_fw_ratio": 0.18,       # C9 : part de mots-outils (the, a, of, you...) ; la prose normale est a 0.24 en mediane
    "salad_hard_words": 120,      # C9 : une « phrase » de plus de 120 mots est refusee quoi qu'il arrive
    "opening_shared_max": 3,      # C5 : meme debut de 3 mots dans plus de N articles
    "h2_jaccard_max": 0.6,        # C5 : plans en H2 trop proches
    "dup_paragraph_words": 12,    # C5 : paragraphe identique dans un autre article
}

BANNED_PHRASES = [
    "it's important to note", "it is important to note", "it's worth noting", "it is worth noting",
    "in today's fast-paced", "in today's digital age", "in today's world", "in the ever-evolving",
    "ever-evolving landscape", "in this article, we will", "without further ado", "in a nutshell",
    "at the end of the day", "it goes without saying", "in conclusion", "to sum up", "in summary,",
    "delve", "tapestry", "testament to", "embark on a journey", "embark on", "unlock the", "unleash",
    "dive into", "game-changer", "game changer", "seamless", "navigating the", "a treasure trove",
    "rich tapestry", "plays a crucial role", "plays a vital role", "paramount", "holistic approach",
    "look no further", "whether you're a", "take it to the next level", "elevate your",
    "foster a love", "the realm of", "cutting-edge", "revolutionize", "stands as a",
]
TRANSITIONS = [
    "moreover", "furthermore", "additionally", "subsequently", "consequently", "nevertheless",
    "nonetheless", "in addition", "as a result", "on the other hand", "that being said",
]
FAKE_EXPERIENCE = [
    r"\bin my (own )?(classroom|class|practice|experience|years)\b", r"\bas a (teacher|mom|mother|dad|father|parent|educator|therapist)\b",
    r"\bi('ve| have) (taught|been teaching|tested|tried|worked|seen)\b", r"\bmy (students|pupils|kids|children|daughter|son|class)\b",
    r"\bwhen i was\b", r"\bi (tested|tried|used|watched|noticed) (this|these|it|them)\b", r"\bwe (tested|tried) (this|these|it|them)\b",
    r"\b\d+\+? years of (experience|teaching)\b", r"\bwhat i see every day\b", r"\bi('m| am) a (teacher|mom|mother|dad|father|parent|certified)\b",
    r"\b(board-)?certified (teacher|educator|therapist|specialist)\b", r"\bexpert (teacher|educator)\b",
]
# titres et diplomes : cherches dans le texte d'origine (la casse compte : « Dr. Smith », « PhD »)
FAKE_TITLES = re.compile(r"\bDr\.? [A-Z][a-z]+|\bPh\.?D\b|\bM\.?Ed\b|\bEd\.?D\b|\bMD\b|\bBCBA\b")
UNSUPPORTED = [
    r"\bfact-checked\b", r"\bscientifically proven\b", r"\bresearch (proves|has proven|shows that)\b", r"\bstudies (show|prove|have shown)\b",
    r"\bclinically (proven|tested)\b", r"\bguaranteed\b", r"\b100% (safe|effective|proven)\b", r"\bexperts agree\b", r"\baggregaterating\b",
]
PERCENT = re.compile(r"\b\d{1,3}(?:\.\d+)?\s?%")
SOURCE_HINT = re.compile(r"\b(according to|source:|survey|report|study by|published|ministry|association)\b", re.I)
CONCRETE = re.compile(r"\b\d+(?:[-–]\d+)?\b|\b(?:ages?|minutes?|hours?|weeks?|grade|crayons?|scissors|glue|markers)\b", re.I)
EXAMPLE = re.compile(r"\b(for example|for instance|such as|e\.g\.|like a|like an|like the|imagine|picture this|say your|say you)\b", re.I)
FUNCTION_WORDS = frozenset(
    "the a an and or but to of in on at for with from by is are was were be been it its this that these those you your we our they their "
    "he she i my as not no so if then than can will would should could do does did have has had".split()
)
REPLACEMENT_CHAR = chr(0xFFFD)
SENT_SPLIT = re.compile(r"(?<=[.!?])[\"']?\s+(?=[A-Z0-9\"'])")
TAG = re.compile(r"<[^>]+>")


@dataclass
class Report:
    metrics: dict = field(default_factory=dict)
    failures: dict = field(default_factory=dict)  # code -> message court

    @property
    def ok(self) -> bool:
        return not self.failures

    def line(self) -> str:
        return "OK" if self.ok else " ".join(f"{c}:{m}" for c, m in sorted(self.failures.items()))


def text_of(html: str) -> str:
    plain = htmllib.unescape(TAG.sub(" ", re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=re.S)))
    plain = plain.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", plain).strip()


BLOCK = re.compile(r"<(p|li|blockquote|td|dd)\b[^>]*>(.*?)</\1>", re.S | re.I)


def sentences(html: str) -> list[str]:
    """Phrases de la prose (p, li, blockquote, td) ; les titres sont exclus. Une puce sans point final = une phrase."""
    out: list[str] = []
    for _tag, inner in BLOCK.findall(html):
        block = text_of(inner)
        if not block:
            continue
        out.extend(s.strip() for s in SENT_SPLIT.split(block) if len(s.split()) >= 2)
    return out


def paragraphs(html: str, with_links: bool = True) -> list[str]:
    """Paragraphes <p> ; with_links=False saute ceux qui portent un lien (CTA, renvois modeles du site)."""
    raw = re.findall(r"<p[^>]*>(.*?)</p>", html, flags=re.S | re.I)
    return [text_of(p) for p in raw if text_of(p) and (with_links or not re.search(r"<a\s", p, re.I))]


def headings(html: str) -> list[str]:
    return [text_of(h).lower() for h in re.findall(r"<h2[^>]*>(.*?)</h2>", html, flags=re.S | re.I)]


def opening(html: str) -> str:
    first = paragraphs(html)[:1]
    return " ".join(first[0].lower().split()[:3]) if first else ""


def _count_phrases(low: str, phrases: list[str]) -> int:
    return sum(len(re.findall(r"(?<![a-z])" + re.escape(p) + r"(?![a-z])", low)) for p in phrases)


def function_word_ratio(sentence: str) -> float:
    words = re.findall(r"[a-z']+", sentence.lower())
    return sum(w in FUNCTION_WORDS for w in words) / max(1, len(words))


def is_salad(sentence: str, t: dict) -> bool:
    n = len(sentence.split())
    return n > t["salad_hard_words"] or (n > t["salad_min_words"] and function_word_ratio(sentence) < t["salad_fw_ratio"])


def check_article(html: str, thresholds: dict | None = None) -> Report:
    t = {**THRESHOLDS, **(thresholds or {})}
    rep = Report()
    text = text_of(html)
    low = text.lower()
    words = len(text.split())
    all_sents = sentences(html)
    salad = [x for x in all_sents if is_salad(x, t)]
    sents = [x for x in all_sents if not is_salad(x, t)]
    lens = [len(x.split()) for x in sents]
    m = rep.metrics
    m["words"] = words
    m["salad_segments"] = len(salad)
    m["salad_words"] = sum(len(x.split()) for x in salad)
    if salad:
        rep.failures["C9"] = f"incoherent x{len(salad)} ({m['salad_words']} mots)"
    if words < t["min_words"] or len(lens) < 10:
        rep.failures.setdefault("C0", f"trop court ({words} mots)" if words < t["min_words"] else f"peu de vraies phrases ({len(lens)})")
        return rep
    m["you_share"] = round(sum(bool(re.search(r"\b(you|your|you're|yours)\b", s, re.I)) for s in sents) / len(sents), 3)
    m["len_stdev"] = round(statistics.pstdev(lens), 2)
    m["short_share"] = round(sum(n <= 8 for n in lens) / len(lens), 3)
    m["long_share"] = round(sum(n >= 22 for n in lens) / len(lens), 3)
    run = best = 1
    for a, b in zip(lens, lens[1:]):
        run = run + 1 if abs(a - b) <= 2 else 1
        best = max(best, run)
    m["same_len_run"] = best
    m["concrete_per_1000"] = round(len(CONCRETE.findall(text)) * 1000 / words, 1)
    m["examples"] = len(EXAMPLE.findall(text))
    m["banned"] = _count_phrases(low, BANNED_PHRASES)
    m["transitions_per_1000"] = round(_count_phrases(low, TRANSITIONS) * 1000 / words, 1)
    m["fake_experience"] = sum(len(re.findall(p, low)) for p in FAKE_EXPERIENCE) + len(FAKE_TITLES.findall(text))
    pct_unsourced = len(PERCENT.findall(text)) if not SOURCE_HINT.search(text) else 0
    m["unsupported"] = sum(len(re.findall(p, low)) for p in UNSUPPORTED) + pct_unsourced
    m["bad_chars"] = html.count(REPLACEMENT_CHAR)

    f = rep.failures
    if m["you_share"] < t["you_share_min"]:
        f["C1"] = f"voix {m['you_share']}"
    if (m["len_stdev"] < t["len_stdev_min"] or m["short_share"] < t["short_share_min"]
            or m["long_share"] < t["long_share_min"] or best > t["same_len_run_max"]):
        f["C2"] = f"variete sd={m['len_stdev']} court={m['short_share']} long={m['long_share']} suite={best}"
    if m["concrete_per_1000"] < t["concrete_per_1000_min"] or m["examples"] < t["examples_min"]:
        f["C3"] = f"concret {m['concrete_per_1000']}/1000 ex={m['examples']}"
    if m["banned"] or m["transitions_per_1000"] > t["transitions_per_1000_max"]:
        f["C4"] = f"formules {m['banned']} transitions {m['transitions_per_1000']}/1000"
    if m["fake_experience"]:
        f["C6"] = f"fausse experience/titre x{m['fake_experience']}"
    if m["unsupported"]:
        f["C7"] = f"affirmations x{m['unsupported']}"
    if m["bad_chars"]:
        f["C8"] = f"caracteres abimes x{m['bad_chars']}"
    return rep


def check_corpus(articles: dict[str, str], thresholds: dict | None = None) -> dict[str, list[str]]:
    """C5 : repetitions d'un article a l'autre. Rend {slug: [messages]} pour les articles en cause."""
    t = {**THRESHOLDS, **(thresholds or {})}
    out: dict[str, list[str]] = defaultdict(list)
    openings = {s: opening(h) for s, h in articles.items()}
    count = Counter(o for o in openings.values() if o)
    for s, o in openings.items():
        if o and count[o] > t["opening_shared_max"]:
            out[s].append(f"C5 ouverture '{o}' x{count[o]}")
    sigs = {s: {" ".join(h.split()[:2]) for h in headings(html)} for s, html in articles.items()}
    slugs = [s for s in sorted(sigs) if len(sigs[s]) >= 4]
    for i, a in enumerate(slugs):
        for b in slugs[i + 1:]:
            union = sigs[a] | sigs[b]
            if union and len(sigs[a] & sigs[b]) / len(union) >= t["h2_jaccard_max"]:
                out[b].append(f"C5 plan H2 proche de {a[:40]}")
                break
    seen: dict[str, str] = {}
    for s in sorted(articles):
        for p in paragraphs(articles[s], with_links=False):
            if len(p.split()) >= t["dup_paragraph_words"]:
                key = p.lower()
                if key in seen and seen[key] != s:
                    out[s].append(f"C5 paragraphe repris de {seen[key][:40]}")
                    break
                seen.setdefault(key, s)
    return dict(out)


def check_against_existing(html: str, posts_dirs, thresholds: dict | None = None, exclude: frozenset = frozenset()) -> list[str]:
    """C5 pour un nouvel article : son ouverture et ses paragraphes ne doivent pas deja exister dans le blog publie."""
    t = {**THRESHOLDS, **(thresholds or {})}
    dirs = [Path(d) for d in ([posts_dirs] if isinstance(posts_dirs, (str, Path)) else posts_dirs) if d]
    files = sorted(f for d in dirs if d.is_dir() for f in d.glob("*.json") if f.name not in exclude)
    mine = opening(html)
    own = {p.lower() for p in paragraphs(html, with_links=False) if len(p.split()) >= t["dup_paragraph_words"]}
    shared_openings = 0
    msgs: list[str] = []
    for f in files:
        try:
            other = load_content(f)
        except (OSError, ValueError):
            continue
        if mine and opening(other) == mine:
            shared_openings += 1
        if own and not msgs:
            hit = own & {p.lower() for p in paragraphs(other, with_links=False)}
            if hit:
                msgs.append(f"paragraphe deja publie dans {f.name[:40]}")
    if mine and shared_openings >= t["opening_shared_max"]:
        msgs.append(f"ouverture '{mine}' deja utilisee par {shared_openings} articles")
    return msgs


def style_gate(html: str, posts_dirs=None, thresholds: dict | None = None, exclude: frozenset = frozenset()) -> Report:
    """Portail avant publication : criteres C1 a C9 sur l'article + C5 contre les articles deja publies."""
    rep = check_article(html, thresholds)
    if posts_dirs:
        msgs = check_against_existing(html, posts_dirs, thresholds, exclude)
        if msgs:
            rep.failures["C5"] = "; ".join(msgs)
    return rep


def load_content(path: Path) -> str:
    data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    return data.get("content", "") if isinstance(data, dict) else str(data)


def main(argv: list[str]) -> int:
    paths = [Path(a) for a in argv if not a.startswith("-")]
    if not paths:
        print(__doc__)
        return 2
    bad = 0
    for p in paths:
        rep = check_article(load_content(p))
        bad += not rep.ok
        print(f"{p.name[:60]}: {rep.line()}")
    print(f"CONFORMES {len(paths) - bad}/{len(paths)}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
