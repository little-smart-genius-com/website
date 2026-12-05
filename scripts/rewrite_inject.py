"""Injection d'un corps reecrit (WORK/<slug>/apres.html) dans le JSON source et dans la page servie.

Usage (depuis la racine du site) :
  python scripts/rewrite_inject.py WORK/<slug>             simulation : rien n'est ecrit, resume du diff
  python scripts/rewrite_inject.py WORK/<slug> --apply     ecrit le JSON et la page (portail.json OK exige),
                                                           sauvegarde d'abord les deux fichiers dans WORK/<slug>/sauvegarde/
  python scripts/rewrite_inject.py WORK/<slug> --restore   remet l'etat d'avant (sauvegarde octet pour octet, sinon avant.html)
  python scripts/rewrite_inject.py --check-roundtrip --all [--jobs N] [--limit N] [--json SORTIE]
        preuve : pour chaque article, reinjection du content INCHANGE en memoire ; attendu 0 difference (JSON et HTML)

JSON : seule la valeur `content` change, plus word_count et reading_time recalcules par la formule du generateur
(auto_blog_v6_ultimate.py) quand le content change ; la serialisation d'origine (indentation, ensure_ascii, ordre des
cles, fins de ligne CRLF/LF, fin de fichier, BOM) est detectee puis reproduite, sinon rien n'est ecrit.

Page servie : reconstruire depuis le JSON ne redonne pas le fichier servi (mesure du 2026-12-05 : zone du corps identique
pour 33 pages sur 847 ; ecarts = liens internes injectes avec une autre liste d'articles, correctifs L5 appliques aux pages
seulement, images placees autrement). Donc remplacement chirurgical de la zone issue du content
(<div class="article-content"> ... avant </div> <!-- CTA SECTION -->) par fusion a trois voies ligne a ligne :
  base   = rendu build (generate_article_html de build_articles.py) du content d'avant,
  servie = zone actuelle de la page,
  neuve  = rendu build du content d'apres (memes transformations : ids des H2, sommaire, paragraphes coupes, espaceurs,
           images redistribuees, liens internes injectes, lazy-loading...).
Une ligne que la reecriture ne touche pas garde ses octets servis ; une ligne touchee prend le rendu build ; en cas de
conflit, rendu build, puis reprise des corrections servies des lignes inchangees. Si les controles echouent, second
essai « rendu build + reprises » ; s'ils echouent encore : rien n'est ecrit, code 1.
Controles avant toute ecriture : JSON-LD identiques octet pour octet, <head> identique, tout ce qui est hors zone identique
(sauf le temps de lecture affiche si reading_time change), squelette servi identique (titres et ids, sommaire, liens
non injectes par section, images, blocs).
"""

from __future__ import annotations

import contextlib
import difflib
import io
import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from rewrite_common import (  # noqa: E402
    PROJECT_ROOT, SCRIPTS_DIR, archive_dir, articles_dir, compare_skeletons, detect_json_format, dump_json,
    find_json, generator_counts, image_sections, load_json, sha256, skeleton,
)

START = '<div class="article-content">\n                '
END = "\n            </div>\n\n            <!-- CTA SECTION -->"
RT_SPAN = re.compile(r'<span class="reading-time">&#128214; (\d+) min read</span>')
JSONLD = re.compile(r'<script type="application/ld\+json">.*?</script>', re.S)
HEAD = re.compile(r"<head\b.*?</head>", re.S | re.I)


class InjectError(Exception):
    pass


# ── Rendu par build_articles.py ─────────────────────────────────────────────────────────────────

class Renderer:
    """Rendu de la zone du corps par generate_article_html (aucune ecriture : build n'ecrit que dans build_all).
    Environ 1,5 a 4 s par article (inject_internal_links de build parcourt ~10 000 expressions)."""

    def __init__(self, root=PROJECT_ROOT, tpt_products=None, freebies=None):
        self.root = Path(root)
        if str(SCRIPTS_DIR) not in sys.path:
            sys.path.insert(0, str(SCRIPTS_DIR))
        with contextlib.redirect_stdout(io.StringIO()):
            import build_articles
        self.ba = build_articles
        index = json.loads((self.root / "articles.json").read_text(encoding="utf-8"))
        # meme liste que build_all (articles.json fusionne, du plus recent au plus ancien)
        self.all_articles = sorted(index["articles"], key=lambda a: a.get("iso_date", ""), reverse=True)
        self.tpt = build_articles.load_tpt_products() if tpt_products is None else tpt_products
        self.freebies = build_articles.load_freebies() if freebies is None else freebies

    def zone(self, data: dict, slug: str, content: str) -> str:
        post = dict(data)
        post["content"] = content
        saved = self.ba.ARTICLES_DIR
        self.ba.ARTICLES_DIR = str(articles_dir(self.root))  # build verifie l'existence des articles lies
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                page = self.ba.generate_article_html(post, slug, all_articles=self.all_articles,
                                                     tpt_products=self.tpt, freebies=self.freebies)
        finally:
            self.ba.ARTICLES_DIR = saved
        return Page.split(page)[1]


# ── Page servie ─────────────────────────────────────────────────────────────────────────────────

@dataclass
class Page:
    prefix: str
    zone: str
    suffix: str
    crlf: bool
    bom: bool

    @staticmethod
    def split(text: str) -> tuple[str, str, str]:
        if text.count(START) != 1 or text.count(END) != 1:
            raise InjectError(f"zone du corps introuvable (debut x{text.count(START)}, fin x{text.count(END)})")
        i = text.index(START) + len(START)
        j = text.index(END)
        if j < i:
            raise InjectError("zone du corps mal formee (fin avant debut)")
        return text[:i], text[i:j], text[j:]

    @classmethod
    def parse(cls, raw: bytes) -> "Page":
        bom = raw.startswith(b"\xef\xbb\xbf")
        text = (raw[3:] if bom else raw).decode("utf-8")
        crlf = "\r\n" in text
        if crlf and text.count("\n") != text.count("\r\n"):
            raise InjectError("fins de ligne mixtes (CRLF et LF) dans la page servie")
        if crlf:
            text = text.replace("\r\n", "\n")
        return cls(*cls.split(text), crlf=crlf, bom=bom)

    def assemble(self, prefix: str, zone: str) -> bytes:
        text = prefix + zone + self.suffix
        if self.crlf:
            text = text.replace("\n", "\r\n")
        body = text.encode("utf-8")
        return b"\xef\xbb\xbf" + body if self.bom else body


# ── Fusion a trois voies ────────────────────────────────────────────────────────────────────────

def _matching(a: list[str], b: list[str]) -> dict[int, int]:
    m: dict[int, int] = {}
    for blk in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        for k in range(blk.size):
            m[blk.a + k] = blk.b + k
    return m


def drift_map(base: list[str], ours: list[str]) -> dict[str, str]:
    """Corrections portees par la page servie : ligne du rendu build -> ligne servie (remplacements 1 pour 1, ligne unique)."""
    counts: dict[str, int] = {}
    for line in base:
        counts[line] = counts.get(line, 0) + 1
    out: dict[str, str] = {}
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, base, ours, autojunk=False).get_opcodes():
        if op == "replace" and i2 - i1 == j2 - j1:
            for k in range(i2 - i1):
                if counts[base[i1 + k]] == 1 and base[i1 + k].strip():
                    out[base[i1 + k]] = ours[j1 + k]
    return out


def merge3(base: list[str], ours: list[str], theirs: list[str]) -> tuple[list[str], dict]:
    """diff3 (Khanna, Kunal, Pierce) : morceaux stables recopies ; morceau change d'un seul cote : ce cote ; change pareil
    des deux cotes : ce changement ; conflit : rendu neuf (theirs) avec reprise des corrections servies (drift_map)."""
    ma, mb = _matching(base, ours), _matching(base, theirs)
    drift = None
    out: list[str] = []
    stats = {"morceaux": 0, "neuf": 0, "servi": 0, "conflits": 0, "reprises": 0}
    lo = la = lb = 0
    n = len(base)

    def resolve(o, a, b):
        nonlocal drift
        stats["morceaux"] += 1
        if a == o:
            stats["neuf"] += b != o
            return b
        if b == o or a == b:
            stats["servi"] += 1
            return a
        stats["conflits"] += 1
        if drift is None:
            drift = drift_map(base, ours)
        fixed = [drift.get(line, line) for line in b]
        stats["reprises"] += sum(x != y for x, y in zip(fixed, b))
        return fixed

    while True:
        i = 0
        while lo + i < n and ma.get(lo + i) == la + i and mb.get(lo + i) == lb + i:
            i += 1
        if i:
            out.extend(base[lo:lo + i])
            lo, la, lb = lo + i, la + i, lb + i
            continue
        j = lo
        while j < n and not (j in ma and j in mb):
            j += 1
        if j >= n:
            if lo < n or la < len(ours) or lb < len(theirs):
                out.extend(resolve(base[lo:], ours[la:], theirs[lb:]))
            break
        out.extend(resolve(base[lo:j], ours[la:ma[j]], theirs[lb:mb[j]]))
        lo, la, lb = j, ma[j], mb[j]
    return out, stats


# ── Controles de la page ────────────────────────────────────────────────────────────────────────

def check_page(old: Page, new_raw: bytes, rt_old, rt_new) -> tuple[list[str], dict]:
    """Echecs (liste vide = OK) et informations, en relisant la page produite comme un fichier independant."""
    fails: list[str] = []
    info: dict = {}
    try:
        new = Page.parse(new_raw)
    except (InjectError, UnicodeDecodeError) as exc:
        return [f"page produite illisible : {exc}"], info
    if (new.crlf, new.bom) != (old.crlf, old.bom):
        fails.append("fins de ligne ou BOM changes")
    expected_prefix = old.prefix
    if rt_new != rt_old:
        expected_prefix = RT_SPAN.sub(lambda m: m.group(0).replace(f"; {m.group(1)} min", f"; {rt_new} min"), old.prefix, count=1)
    if new.prefix != expected_prefix:
        fails.append("hors zone : debut de page different" + (" (temps de lecture compris)" if rt_new != rt_old else ""))
    if new.suffix != old.suffix:
        fails.append("hors zone : fin de page differente")
    old_full, new_full = old.prefix + old.zone + old.suffix, new.prefix + new.zone + new.suffix
    if JSONLD.findall(old_full) != JSONLD.findall(new_full):
        fails.append("blocs JSON-LD differents")
    if HEAD.findall(old_full)[:1] != HEAD.findall(new_full)[:1]:
        fails.append("<head> different")
    sk_old, sk_new = skeleton(old.zone, served=True), skeleton(new.zone, served=True)
    for code, msgs in compare_skeletons(sk_old, sk_new, served=True).items():
        fails.extend(f"{code} (page servie) : {m}" for m in msgs[:3])
    inj_old = [u.html for u in sk_old.of("lien") if u.injected]
    inj_new = [u.html for u in sk_new.of("lien") if u.injected]
    info["liens_injectes"] = f"{len(inj_old)} -> {len(inj_new)} (garde {len(set(inj_old) & set(inj_new))})"
    so, sn = image_sections(sk_old), image_sections(sk_new)
    info["images_changees_de_section"] = sum(sorted(so[k]) != sorted(sn.get(k, [])) for k in so)
    return fails, info


# ── Plan d'injection ────────────────────────────────────────────────────────────────────────────

@dataclass
class Plan:
    slug: str
    json_path: Path
    html_path: Path
    old_json: bytes
    new_json: bytes
    old_html: bytes
    new_html: bytes
    strategy: str
    fails: list = field(default_factory=list)
    info: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.fails


def plan_json(raw: bytes, data: dict, new_content: str) -> tuple[bytes, dict]:
    fmt = detect_json_format(raw, data)
    if fmt is None:
        raise InjectError("serialisation du JSON source non reproductible : rien ne sera ecrit")
    new = dict(data)  # meme ordre des cles
    new["content"] = new_content
    if new_content != data.get("content"):
        words, minutes = generator_counts(new_content)
        if "word_count" in new:
            new["word_count"] = words
        if "reading_time" in new:
            new["reading_time"] = minutes
    out = dump_json(new, fmt)
    back = json.loads((out[3:] if fmt["bom"] else out).decode("utf-8"))
    if list(back) != list(data) or back != new:
        raise InjectError("controle du JSON produit en echec")
    changed = sorted(k for k in data if back[k] != data[k])
    if not set(changed) <= {"content", "word_count", "reading_time"}:
        raise InjectError(f"champs modifies hors perimetre : {changed}")
    return out, new


def make_plan(slug: str, new_content: str, renderer: Renderer, root=PROJECT_ROOT, json_path: Path | None = None,
              loaded: tuple[bytes, dict] | None = None) -> Plan:
    json_path = Path(json_path) if json_path else find_json(slug, root)
    html_path = articles_dir(root) / f"{slug}.html"
    old_json, data = loaded if loaded else load_json(json_path)
    if data.get("slug") != slug:
        raise InjectError(f"{json_path.name} n'a pas le slug {slug}")
    new_json, new_data = plan_json(old_json, data, new_content)
    old_html = html_path.read_bytes()
    page = Page.parse(old_html)
    base = renderer.zone(data, slug, data.get("content", ""))
    theirs = base if new_content == data.get("content") else renderer.zone(data, slug, new_content)
    rt_old, rt_new = data.get("reading_time"), new_data.get("reading_time")
    prefix = page.prefix
    if rt_new != rt_old:
        if len(RT_SPAN.findall(prefix)) != 1:
            raise InjectError("temps de lecture affiche introuvable ou multiple")
        prefix = RT_SPAN.sub(lambda m: m.group(0).replace(f"; {m.group(1)} min", f"; {rt_new} min"), prefix, count=1)
    b_lines, o_lines, t_lines = base.split("\n"), page.zone.split("\n"), theirs.split("\n")
    attempts = []
    merged, stats = merge3(b_lines, o_lines, t_lines)
    attempts.append(("fusion 3 voies", merged, stats))
    if theirs != base:
        drift = drift_map(b_lines, o_lines)
        fixed = [drift.get(line, line) for line in t_lines]
        attempts.append(("rendu build + reprises", fixed, {"reprises": sum(x != y for x, y in zip(fixed, t_lines))}))
    plan = None
    for name, lines, st in attempts:
        new_html = page.assemble(prefix, "\n".join(lines))
        fails, info = check_page(page, new_html, rt_old, rt_new)
        info.update(strategie=name, fusion=st)
        changed = sum(op != "equal" for op, *_ in difflib.SequenceMatcher(None, o_lines, lines, autojunk=False).get_opcodes())
        info["lignes_zone"] = f"{len(o_lines)} -> {len(lines)} ({changed} blocs de lignes changes)"
        info["mots"] = f"{data.get('word_count')} -> {new_data.get('word_count')}"
        info["lecture_min"] = f"{rt_old} -> {rt_new}"
        info["rendu_build_identique_a_la_page"] = base == page.zone
        plan = Plan(slug, json_path, html_path, old_json, new_json, old_html, new_html, name, fails, info)
        if not fails:
            break
    return plan


# ── Ecriture, sauvegarde, restauration ─────────────────────────────────────────────────────────

def _write_atomic(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp-reecriture")
    tmp.write_bytes(data)
    os.replace(tmp, path)
    if path.read_bytes() != data:
        raise InjectError(f"relecture differente apres ecriture : {path}")


def write_pair(plan_json_path: Path, new_json: bytes, old_json: bytes, html_path: Path, new_html: bytes) -> None:
    _write_atomic(plan_json_path, new_json)
    try:
        _write_atomic(html_path, new_html)
    except Exception:
        _write_atomic(plan_json_path, old_json)  # tout ou rien
        raise


def gate_ok(slug_dir: Path, apres: bytes) -> str | None:
    """None si portail.json dit OK pour ce apres.html exact, sinon la raison du refus."""
    p = slug_dir / "portail.json"
    if not p.is_file():
        return "portail.json absent : lancer d'abord scripts/rewrite_gate.py"
    rep = json.loads(p.read_text(encoding="utf-8"))
    if rep.get("verdict") != "OK":
        return f"portail en echec : {' '.join(rep.get('codes', []))}"
    if rep.get("sha256_apres") != sha256(apres):
        return "apres.html a change depuis le portail : relancer scripts/rewrite_gate.py"
    return None


def apply(slug_dir: Path, plan: Plan) -> None:
    backup = slug_dir / "sauvegarde"
    backup.mkdir(exist_ok=True)
    for src, data in ((plan.json_path, plan.old_json), (plan.html_path, plan.old_html)):
        dest = backup / src.name
        if not dest.exists():  # la premiere sauvegarde est l'original : ne jamais l'ecraser
            dest.write_bytes(data)
    write_pair(plan.json_path, plan.new_json, plan.old_json, plan.html_path, plan.new_html)
    manifest = {
        "date": datetime.now().isoformat(timespec="seconds"), "slug": plan.slug,
        "json": str(plan.json_path), "html": str(plan.html_path), "strategie": plan.strategy, "info": plan.info,
        "sha256": {"json_avant": sha256((backup / plan.json_path.name).read_bytes()),
                   "html_avant": sha256((backup / plan.html_path.name).read_bytes()),
                   "json_apres": sha256(plan.new_json), "html_apres": sha256(plan.new_html)},
    }
    (slug_dir / "injection.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf-8")


def restore(slug_dir: Path, renderer_factory, root=PROJECT_ROOT) -> str:
    man_path = slug_dir / "injection.json"
    if man_path.is_file():
        man = json.loads(man_path.read_text(encoding="utf-8"))
        jp, hp = Path(man["json"]), Path(man["html"])
        bj, bh = slug_dir / "sauvegarde" / jp.name, slug_dir / "sauvegarde" / hp.name
        cur_j, cur_h = sha256(jp.read_bytes()), sha256(hp.read_bytes())
        h = man["sha256"]
        if (cur_j, cur_h) == (h["json_avant"], h["html_avant"]):
            return "deja restaure (fichiers identiques a la sauvegarde)"
        if (cur_j, cur_h) == (h["json_apres"], h["html_apres"]) and bj.is_file() and bh.is_file():
            write_pair(jp, bj.read_bytes(), jp.read_bytes(), hp, bh.read_bytes())
            if (sha256(jp.read_bytes()), sha256(hp.read_bytes())) != (h["json_avant"], h["html_avant"]):
                raise InjectError("restauration : empreintes differentes de la sauvegarde")
            return "restaure depuis la sauvegarde (octet pour octet)"
    avant = (slug_dir / "avant.html").read_bytes().decode("utf-8")
    plan = make_plan(slug_dir.name, avant, renderer_factory(), root)
    if not plan.ok:
        raise InjectError("restauration par avant.html refusee : " + " ; ".join(plan.fails[:4]))
    write_pair(plan.json_path, plan.new_json, plan.old_json, plan.html_path, plan.new_html)
    return f"restaure par reinjection de avant.html ({plan.strategy}) : fichiers modifies depuis l'injection"


# ── Preuve d'aller-retour ───────────────────────────────────────────────────────────────────────

_RENDERER = None


def _init_worker(root):
    global _RENDERER
    _RENDERER = Renderer(root)


def roundtrip_one(args) -> dict:
    json_path, root = args
    row = {"fichier": Path(json_path).name}
    try:
        raw, data = load_json(Path(json_path))
        slug = data.get("slug")
        row["slug"] = slug
        plan = make_plan(slug, data.get("content", ""), _RENDERER, root, json_path=Path(json_path), loaded=(raw, data))
        row["json_identique"] = plan.new_json == plan.old_json
        row["html_identique"] = plan.new_html == plan.old_html
        row["controles"] = plan.fails[:3]
        row["rendu_build_identique"] = plan.info["rendu_build_identique_a_la_page"]
    except Exception as exc:  # une erreur compte comme une difference
        row["erreur"] = f"{type(exc).__name__}: {exc}"[:200]
    return row


def check_roundtrip(root=PROJECT_ROOT, jobs: int = 4, limit: int | None = None, out: Path | None = None) -> int:
    t0 = time.time()
    files = sorted(archive_dir(root).glob("*.json"))[:limit]
    args = [(str(f), str(root)) for f in files]
    if jobs > 1:
        import multiprocessing as mp
        with mp.Pool(jobs, initializer=_init_worker, initargs=(str(root),)) as pool:
            rows = pool.map(roundtrip_one, args, chunksize=8)
    else:
        _init_worker(str(root))
        rows = [roundtrip_one(a) for a in args]
    n = len(rows)
    err = [r for r in rows if "erreur" in r]
    dj = [r for r in rows if "erreur" not in r and not r["json_identique"]]
    dh = [r for r in rows if "erreur" not in r and not r["html_identique"]]
    dc = [r for r in rows if "erreur" not in r and r["controles"]]
    same_build = sum(bool(r.get("rendu_build_identique")) for r in rows)
    print(f"ROUNDTRIP {n} articles : JSON {len(dj)} difference, HTML {len(dh)} difference, controles {len(dc)} echec, "
          f"erreurs {len(err)} | rendu build = page servie pour {same_build}/{n} zones | {time.time() - t0:.0f} s")
    for r in (err + dj + dh + dc)[:10]:
        print("  ", r.get("slug") or r["fichier"], r.get("erreur") or r.get("controles") or "")
    if out:
        Path(out).write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
    return 0 if not (err or dj or dh or dc) else 1


# ── Ligne de commande ───────────────────────────────────────────────────────────────────────────

def _summary(plan: Plan, label: str) -> str:
    i = plan.info
    return (f"{label} {plan.slug} : {'OK' if plan.ok else 'REFUS'} | {i.get('strategie')} | JSON {len(plan.old_json)} -> "
            f"{len(plan.new_json)} octets, mots {i.get('mots')}, lecture {i.get('lecture_min')} min | zone {i.get('lignes_zone')} | "
            f"liens injectes {i.get('liens_injectes')} | images changees de section {i.get('images_changees_de_section')}")


def main(argv: list[str]) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    args = list(argv)
    opt = {a for a in args if a.startswith("--")}

    def value(name, default=None):
        if name in args:
            k = args.index(name)
            return args[k + 1]
        return default

    if "--check-roundtrip" in opt:
        if "--all" not in opt and value("--limit") is None:
            print("--check-roundtrip exige --all (ou --limit N)")
            return 2
        lim = value("--limit")
        return check_roundtrip(PROJECT_ROOT, int(value("--jobs", "4")), int(lim) if lim else None, value("--json"))
    dirs = [a for a in args if not a.startswith("--") and a not in {value("--jobs"), value("--limit"), value("--json")}]
    if len(dirs) != 1:
        print(__doc__)
        return 2
    slug_dir = Path(dirs[0]).resolve()
    slug = slug_dir.name
    try:
        if "--restore" in opt:
            print(f"RESTAURATION {slug} : {restore(slug_dir, lambda: Renderer(PROJECT_ROOT))}")
            return 0
        apres = (slug_dir / "apres.html").read_bytes()
        plan = make_plan(slug, apres.decode("utf-8"), Renderer(PROJECT_ROOT))
        if "--apply" not in opt:
            print(_summary(plan, "SIMULATION"))
            for f in plan.fails[:8]:
                print("  ECHEC", f)
            return 0 if plan.ok else 1
        if not plan.ok:
            print(_summary(plan, "INJECTION"))
            for f in plan.fails[:8]:
                print("  ECHEC", f)
            return 1
        reason = gate_ok(slug_dir, apres)
        if reason:
            print(f"INJECTION {slug} : REFUS ({reason})")
            return 1
        apply(slug_dir, plan)
        print(_summary(plan, "INJECTION") + " | ecrit (sauvegarde dans sauvegarde/)")
        return 0
    except (InjectError, OSError, UnicodeDecodeError, ValueError) as exc:
        print(f"INJECTION {slug} : ERREUR {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
