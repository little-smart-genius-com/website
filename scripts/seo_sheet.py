"""Fiche SEO d'un article, sur le corps publie ou sur un corps reecrit. Lecture seule.

Usage (depuis la racine du site) :
  python scripts/seo_sheet.py <slug> [--content FICHIER] [--json SORTIE]
    --content : corps a evaluer a la place du content du JSON (ex. WORK/<slug>/apres.html)
    --json    : ecrit la fiche complete
  Une ligne de sortie ; code 0 si les controles du corps sont verts (mot-cle dans les 100 premiers mots, 400 mots ou plus).

Controles (statut vert/rouge) :
  titre_longueur <= 60 car., meta_longueur <= 160 car., h1_egal_titre (H1 de la page servie = titre du JSON),
  mot_cle_titre, mot_cle_h1, mot_cle_100_premiers_mots, mot_cle_h2 (au moins un H2 qui contient la phrase ou 60 % de ses mots pleins).
  Correspondance du mot-cle principal : phrase exacte normalisee (casse, ponctuation, entites), sinon tous ses mots pleins
  (hors mots-outils, pluriel simple ramene) presents dans la zone.
Comptes : liens internes (domaine du site ou relatifs ; ancres #... a part), liens externes, mots.
Verdict « SEO vert » d'une reecriture (verdict()) : aucun controle vert avant ne devient rouge, mot-cle dans les 100 premiers
mots, liens internes identiques a avant, mots >= 400 et >= 60 % de avant. Les controles sur champs figes (titre, meta, H1,
H2) restent dans la fiche comme « a corriger SEO » sans bloquer.
"""

from __future__ import annotations

import html as htmllib
import json
import re
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from rewrite_common import PROJECT_ROOT, SITE_HOSTS, articles_dir, find_json, load_json, plain_text  # noqa: E402

TITLE_MAX, META_MAX = 60, 160
FIRST_WORDS, MIN_WORDS, MIN_SHARE, H2_SHARE = 100, 400, 0.60, 0.60
STOPWORDS = frozenset(
    "a an the and or but nor of to in on at for with without from by as into onto about over under up down out off than "
    "then so if is are was were be been being am do does did have has had can could will would should may might must "
    "this that these those it its it's you your yours you're we our us they their them he she his her i me my mine "
    "what which who whom whose when where why how all any each every some no not more most very just also too vs via "
    "s t".split()
)
BODY_CHECKS = ("mot_cle_100_premiers_mots",)
FROZEN_CHECKS = ("titre_longueur", "meta_longueur", "h1_egal_titre", "mot_cle_titre", "mot_cle_h1", "mot_cle_h2")


def normalize(text: str) -> str:
    t = htmllib.unescape(text or "").lower()
    t = t.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    t = re.sub(r"[^\w\s]|_", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def stem(word: str) -> str:
    """Pluriel simple ramene au singulier (activities -> activity, boxes -> box, puzzles -> puzzle)."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("es") and word[:-2].endswith(("s", "x", "z", "ch", "sh")):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def content_words(keyword: str) -> list[str]:
    return [stem(w) for w in normalize(keyword).split() if w not in STOPWORDS]


def match(zone: str, keyword: str) -> tuple[str | None, float]:
    """('phrase' | 'mots' | None, part des mots pleins presents)."""
    nk = normalize(keyword)
    nz = normalize(zone)
    if not nk:
        return None, 0.0
    if f" {nk} " in f" {nz} ":
        return "phrase", 1.0
    words = content_words(keyword)
    if not words:
        return None, 0.0
    present = {stem(w) for w in nz.split()}
    share = sum(w in present for w in words) / len(words)
    return ("mots" if share == 1.0 else None), round(share, 2)


def classify_href(href: str) -> str:
    h = (href or "").strip()
    if not h:
        return "autre"
    if h.startswith("#"):
        return "ancre"
    low = h.lower()
    if low.startswith(("mailto:", "tel:", "javascript:", "data:")):
        return "autre"
    if low.startswith("//"):
        h = "https:" + h
        low = h.lower()
    if re.match(r"^[a-z][a-z0-9+.-]*:", low):
        host = (urlsplit(h).hostname or "").lower()
        return "interne" if host in SITE_HOSTS else "externe"
    return "interne"


def links(content: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {"interne": [], "externe": [], "ancre": [], "autre": []}
    for m in re.finditer(r"<a\b[^>]*?\bhref\s*=\s*(\"([^\"]*)\"|'([^']*)'|([^\s>]+))", content, re.I):
        href = htmllib.unescape(next(g for g in m.groups()[1:] if g is not None))
        out[classify_href(href)].append(href)
    return out


def headings(content: str, levels: str = "12") -> list[str]:
    """H2 du corps (un H1 du corps devient H2 au build : SEO-09)."""
    return [plain_text(h) for h in re.findall(rf"<h[{levels}]\b[^>]*>(.*?)</h[{levels}]>", content, flags=re.S | re.I)]


def served_h1(slug: str, root=PROJECT_ROOT) -> str | None:
    page = articles_dir(root) / f"{slug}.html"
    if not page.is_file():
        return None
    m = re.search(r"<h1\b[^>]*>(.*?)</h1>", page.read_text(encoding="utf-8", errors="replace"), flags=re.S | re.I)
    return plain_text(m.group(1)) if m else None


def _status(ok: bool) -> str:
    return "vert" if ok else "rouge"


def sheet(post: dict, content: str | None = None, h1: str | None = None) -> dict:
    """Fiche SEO. `post` : JSON de l'article ; `content` : corps evalue (defaut : post['content']) ; `h1` : H1 servi."""
    body = post.get("content", "") if content is None else content
    title = post.get("title", "") or ""
    meta = post.get("meta_description", "") or ""
    kw = post.get("primary_keyword") or ""
    if isinstance(kw, list):
        kw = kw[0] if kw else ""
    h1_text = title if h1 is None else h1
    text = plain_text(body)
    words = text.split()
    first = " ".join(words[:FIRST_WORDS])
    h2s = headings(body)
    checks: dict[str, dict] = {}
    checks["titre_longueur"] = {"valeur": len(title), "max": TITLE_MAX, "statut": _status(len(title) <= TITLE_MAX)}
    checks["meta_longueur"] = {"valeur": len(meta), "max": META_MAX, "statut": _status(0 < len(meta) <= META_MAX)}
    checks["h1_egal_titre"] = {"h1": h1_text[:120], "statut": _status(normalize(h1_text) == normalize(title))}
    for name, zone in (("mot_cle_titre", title), ("mot_cle_h1", h1_text), ("mot_cle_100_premiers_mots", first)):
        how, share = match(zone, kw)
        checks[name] = {"correspondance": how, "part_mots": share, "statut": _status(how is not None)}
    best, best_share, best_how = None, 0.0, None
    for h in h2s:
        how, share = match(h, kw)
        if how == "phrase" or share > best_share:
            best, best_share, best_how = h, share, how
        if how == "phrase":
            break
    checks["mot_cle_h2"] = {"h2": (best or "")[:120], "part_mots": best_share, "correspondance": best_how,
                            "statut": _status(best_how == "phrase" or best_share >= H2_SHARE)}
    for name in checks:
        checks[name]["fige"] = name in FROZEN_CHECKS
    lk = links(body)
    return {
        "slug": post.get("slug"),
        "mot_cle": kw,
        "controles": checks,
        "liens_internes": {"nombre": len(lk["interne"]), "hrefs": lk["interne"]},
        "liens_externes": {"nombre": len(lk["externe"]), "hrefs": lk["externe"]},
        "ancres_de_page": len(lk["ancre"]),
        "mots": len(words),
    }


def verdict(avant: dict, apres: dict) -> dict:
    reasons = []
    for name, c in avant["controles"].items():
        if c["statut"] == "vert" and apres["controles"][name]["statut"] == "rouge":
            reasons.append(f"{name} passe au rouge")
    if apres["controles"]["mot_cle_100_premiers_mots"]["statut"] != "vert":
        reasons.append("mot-cle principal absent des 100 premiers mots")
    ia, ib = Counter(avant["liens_internes"]["hrefs"]), Counter(apres["liens_internes"]["hrefs"])
    if ia != ib:
        miss, extra = list((ia - ib).elements()), list((ib - ia).elements())
        reasons.append(f"liens internes changes (manquants {miss[:3]}, en trop {extra[:3]})")
    floor = max(MIN_WORDS, MIN_SHARE * avant["mots"])
    if apres["mots"] < floor:
        reasons.append(f"mots {apres['mots']} < {floor:.0f} (400 et 60 % de {avant['mots']})")
    to_fix = [f"{n} ({_detail(c)})" for n, c in apres["controles"].items() if c["fige"] and c["statut"] == "rouge"]
    return {"vert": not reasons, "raisons": reasons, "a_corriger_seo": to_fix}


def _detail(c: dict) -> str:
    """Longueur, H1, ou part des mots du mot-cle presents (et H2 le plus proche)."""
    if "valeur" in c:
        return str(c["valeur"])
    parts = [c.get("h2") or c.get("h1") or ""]
    if c.get("part_mots") is not None:
        parts.append(f"{c['part_mots']:.0%} des mots du mot-cle")
    return " ; ".join(p for p in parts if p)


def line(s: dict) -> str:
    c = s["controles"]
    return (f"SEO {s['slug']} : titre {c['titre_longueur']['valeur']}/{TITLE_MAX} {c['titre_longueur']['statut']} | "
            f"meta {c['meta_longueur']['valeur']}/{META_MAX} {c['meta_longueur']['statut']} | H1=titre {c['h1_egal_titre']['statut']} | "
            f"mot-cle titre {c['mot_cle_titre']['statut']}, H1 {c['mot_cle_h1']['statut']}, 100 premiers mots "
            f"{c['mot_cle_100_premiers_mots']['statut']}, H2 {c['mot_cle_h2']['statut']} | liens internes "
            f"{s['liens_internes']['nombre']}, externes {s['liens_externes']['nombre']} | mots {s['mots']}")


def main(argv: list[str]) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    args = list(argv)
    content_file = out = None
    for flag in ("--content", "--json"):
        if flag in args:
            k = args.index(flag)
            if flag == "--content":
                content_file = Path(args[k + 1])
            else:
                out = Path(args[k + 1])
            del args[k:k + 2]
    if len(args) != 1:
        print(__doc__)
        return 2
    slug = args[0]
    _, post = load_json(find_json(slug))
    content = content_file.read_bytes().decode("utf-8") if content_file else None
    s = sheet(post, content, served_h1(slug))
    s["source_du_corps"] = str(content_file) if content_file else "content du JSON"
    print(line(s))
    if out:
        out.write_text(json.dumps(s, indent=1, ensure_ascii=False), encoding="utf-8")
    body_ok = all(s["controles"][n]["statut"] == "vert" for n in BODY_CHECKS) and s["mots"] >= MIN_WORDS
    return 0 if body_ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
