"""Outillage de l'essai de reecriture : extraction, fiche SEO, portail, injection. Site synthetique dans tmp_path,
aucun fichier du vrai site n'est ecrit (build_articles n'est utilise que pour son rendu en memoire)."""

import json
import py_compile
from pathlib import Path

import pytest

import rewrite_common as rc
import rewrite_extract as rx
import rewrite_gate as rg
import rewrite_inject as ri
import seo_sheet as seo
from test_humanize_check import PARAS

SLUG = "paper-plate-crafts-for-kids"
CTA = ('<div class="cta-box" style="background: #fff; padding: 30px;">\n'
       '    <h3 style="color: #333;">Love Learning Activities?</h3>\n'
       '<p style="color: #333;">Discover our free printable worksheets:</p>\n'
       '    <a href="/freebies.html" style="background: #F48C06; color: white;">Free Worksheets</a>\n'
       '</div>')
FIG1 = "<figure class='my-8'><img src='/images/plate-lion.webp' alt='Paper plate lion' loading='lazy' width='800' height='450'></figure>"
FIG2 = "<figure class='my-8'><img src='/images/plate-zoo.webp' alt='Paper plate zoo' loading='lazy' width='800' height='450'></figure>"
LINK_IN = '<a href="https://littlesmartgenius.com/articles/glue-guide-for-kids.html">guide to school glue</a>'
LINK_OUT = '<a href="https://en.wikipedia.org/wiki/Paper_plate" target="_blank" rel="noopener">history of the paper plate</a>'
H2A = "<h2>Paper Plate Crafts: Getting Started</h2>"
H2B = "<h2>Drying and Using Your Plates</h2>"


def body(paras=PARAS, h2a=H2A, link_in=LINK_IN, fig2_section=2, cta=CTA):
    p = [f"<p>{x}</p>" for x in paras]
    parts = [p[0], FIG1, p[1][:-4] + f" Read our {link_in} first.</p>", h2a, p[2],
             p[3][:-4] + f" See the {LINK_OUT}.</p>"]
    if fig2_section == 1:
        parts.append(FIG2)
    parts += [H2B]
    if fig2_section == 2:
        parts.append(FIG2)
    parts += [p[4], p[5]] + ([cta] if cta else []) + [p[6]]
    return "\n\n".join(parts)


CONTENT = body()


def post(content=CONTENT, slug=SLUG, title="Paper Plate Crafts for Kids: 7 Easy Ideas"):
    words, minutes = rc.generator_counts(content)
    return {
        "title": title, "slug": slug, "author": "x", "author_name": "X", "date": "July 1, 2026",
        "iso_date": "2026-07-01T10:00:00", "category": "Creative Activities", "image": "images/cover-plates.webp",
        "content": content, "excerpt": "Cheap and easy paper plate crafts for kids aged 4 to 6.",
        "meta_description": "Cheap and easy paper plate crafts for kids aged 4 to 6, with a lion, a zoo and a puppet.",
        "primary_keyword": "paper plate crafts", "keywords": ["paper plate crafts", "kids crafts"],
        "reading_time": minutes, "word_count": words,
        "faq_schema": [{"q": "What age suits paper plate crafts?", "a": "Ages 4 to 6 with help."}],
        "slot": "keyword", "topic_name": "Paper plate crafts", "version": "V6-Ultimate",
    }


def write_json(path, data, indent=2, crlf=True):
    text = json.dumps(data, indent=indent, ensure_ascii=False)
    if crlf:
        text = text.replace("\n", "\r\n")
    path.write_bytes(text.encode("utf-8"))


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    """Site synthetique : 1 article principal (page servie rendue par build puis retouchee comme les correctifs L5),
    1 article lie, articles.json."""
    root = tmp_path_factory.mktemp("site")
    (root / "data" / "archive_posts").mkdir(parents=True)
    (root / "articles").mkdir()
    data = post()
    write_json(root / "data" / "archive_posts" / f"{SLUG}-1780000000.json", data)
    other = post(body(paras=[f"Box note {i}: " + p.replace("plate", "box") for i, p in enumerate(PARAS)]),
                 "glue-guide-for-kids", "Glue Guide for Kids")
    write_json(root / "data" / "archive_posts" / "glue-guide-for-kids-1780000001.json", other, indent=4)
    arts = [{"title": d["title"], "slug": d["slug"], "url": f"articles/{d['slug']}.html", "keywords": d["keywords"],
             "category": d["category"], "iso_date": d["iso_date"]} for d in (data, other)]
    (root / "articles.json").write_text(json.dumps({"articles": arts}), encoding="utf-8")
    (root / "articles" / "glue-guide-for-kids.html").write_text("<html></html>", encoding="utf-8")
    renderer = ri.Renderer(root, tpt_products=[], freebies=[])
    with_build = renderer.ba.generate_article_html
    import contextlib, io  # noqa: E401
    saved = renderer.ba.ARTICLES_DIR
    renderer.ba.ARTICLES_DIR = str(root / "articles")
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            page = with_build(data, SLUG, all_articles=renderer.all_articles, tpt_products=[], freebies=[])
    finally:
        renderer.ba.ARTICLES_DIR = saved
    assert "#F48C06" in page
    page = page.replace("background: #F48C06;", "background: #C2410C;")  # correctif servi absent du JSON (comme L5/A11Y)
    (root / "articles" / f"{SLUG}.html").write_bytes(page.replace("\n", "\r\n").encode("utf-8"))
    return root, renderer


def fresh_copy(site, tmp_path):
    """Copie modifiable du site (les tests qui ecrivent ne touchent pas la fixture partagee)."""
    import shutil
    root = tmp_path / "copie"
    shutil.copytree(site[0], root)
    return root, ri.Renderer(root, tpt_products=[], freebies=[])


def rewritten(content=CONTENT):
    """Reecriture legere : la prose change, le squelette fige ne bouge pas."""
    new = content.replace("Start with the mess, because the mess decides whether the afternoon goes well.",
                          "Plan for the mess first, since a messy table can sink the whole afternoon.")
    assert new != content
    return new


# ── Format JSON, squelette, caracteres ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("indent,crlf,ensure_ascii,final", [(2, True, False, ""), (4, False, False, "\n"), (2, False, True, "")])
def test_json_format_is_detected_and_reproduced(indent, crlf, ensure_ascii, final):
    data = {"title": "Café ✓", "content": "<p>a\nb</p>", "n": 3}
    text = json.dumps(data, indent=indent, ensure_ascii=ensure_ascii) + final
    raw = (text.replace("\n", "\r\n") if crlf else text).encode("utf-8")
    fmt = rc.detect_json_format(raw)
    assert fmt and rc.dump_json(data, fmt) == raw
    assert rc.detect_json_format(b'{"a":  1}') is None  # espacement non standard : refuse


def test_skeleton_detects_each_kind_of_change():
    base = rc.skeleton(CONTENT)
    # 2 H2 ; 2 liens dans la prose (celui du CTA fait partie du bloc) ; images dans les figures ; 2 figures + 1 CTA
    assert {k: len(base.of(k)) for k in ("titre", "lien", "image", "bloc")} == {"titre": 2, "lien": 2, "image": 0, "bloc": 3}
    cases = {
        "S_LIENS": [body(link_in="guide to school glue"), body(link_in=LINK_IN.replace("guide to school glue", "glue guide"))],
        "S_TITRES": [body(h2a="<h2>Paper Plate Crafts: Start Here</h2>")],
        "S_BLOCS": [body(fig2_section=1), body(cta=None)],
    }
    for code, variants in cases.items():
        for v in variants:
            diff = rc.compare_skeletons(base, rc.skeleton(v))
            assert code in diff, (code, diff)
    moved = rc.compare_skeletons(base, rc.skeleton(body(fig2_section=1)))["S_BLOCS"]
    assert any("deplace de la section 2" in m for m in moved)
    assert rc.compare_skeletons(base, rc.skeleton(rewritten())) == {}


def test_standalone_image_moved_to_another_section_is_s_images():
    img = '<img src="/images/a.webp" alt="a">'
    a = f"<p>x</p>{img}<h2>One</h2><p>y</p><h2>Two</h2><p>z</p>"
    b = f"<p>x</p><h2>One</h2><p>y</p>{img}<h2>Two</h2><p>z</p>"
    assert "S_IMAGES" in rc.compare_skeletons(rc.skeleton(a), rc.skeleton(b))


def test_bad_chars_flags_bidi_control_and_replacement():
    assert rc.bad_chars("plain text\nwith tab\t") == []
    found = {b["car"] for b in rc.bad_chars("a\u202eb\u2066c\u200fd\ufffde\x07f\r\n")}
    assert found == {"bidi U+202E", "bidi U+2066", "bidi U+200F", "U+FFFD", "controle U+0007", "controle U+000D"}


# ── Fiche SEO ───────────────────────────────────────────────────────────────────────────────────

def test_seo_sheet_on_fixture():
    s = seo.sheet(post(), None, "Paper Plate Crafts for Kids: 7 Easy Ideas")
    c = s["controles"]
    assert c["titre_longueur"] == {"valeur": 41, "max": 60, "statut": "vert", "fige": True}
    assert c["meta_longueur"]["valeur"] == len(post()["meta_description"]) <= 160 and c["meta_longueur"]["statut"] == "vert"
    assert c["h1_egal_titre"]["statut"] == "vert"
    assert c["mot_cle_titre"]["correspondance"] == "phrase"
    assert c["mot_cle_100_premiers_mots"]["correspondance"] == "phrase"
    assert c["mot_cle_h2"]["statut"] == "vert" and c["mot_cle_h2"]["h2"].startswith("Paper Plate Crafts")
    assert s["liens_internes"]["hrefs"] == ["https://littlesmartgenius.com/articles/glue-guide-for-kids.html", "/freebies.html"]
    assert s["liens_externes"]["nombre"] == 1
    assert s["mots"] == len(rc.plain_text(CONTENT).split())


def test_seo_keyword_matching_rules():
    assert seo.match("Our Paper-Plate CRAFTS!", "paper plate crafts")[0] == "phrase"
    assert seo.match("crafts with a plate of paper", "paper plate crafts")[0] == "mots"  # mots pleins, pluriel ramene
    assert seo.match("plate ideas", "paper plate crafts") == (None, 0.33)
    assert seo.stem("activities") == "activity" and seo.stem("boxes") == "box" and seo.stem("glass") == "glass"


def test_seo_verdict_rules():
    before = seo.sheet(post(), None, None)
    assert seo.verdict(before, seo.sheet(post(), rewritten(), None))["vert"]
    no_kw = CONTENT.replace("Paper plate crafts are cheap", "These are cheap", 1).replace("a paper plate, some", "a plate, some", 1)
    assert "mot-cle principal absent" in " ".join(seo.verdict(before, seo.sheet(post(), no_kw, None))["raisons"])
    short = "\n".join(CONTENT.split("\n\n")[:4])
    assert not seo.verdict(before, seo.sheet(post(), short, None))["vert"]
    bad_title = seo.sheet(post(title="A" * 70), None, None)
    assert "titre_longueur (70)" in seo.verdict(bad_title, bad_title)["a_corriger_seo"]


# ── Portail ─────────────────────────────────────────────────────────────────────────────────────

def make_work(tmp_path, apres, avant=CONTENT):
    work = tmp_path / "work"
    d = work / SLUG
    d.mkdir(parents=True)
    (d / "avant.html").write_bytes(avant.encode("utf-8"))
    (d / "apres.html").write_bytes(apres.encode("utf-8"))
    return d


def test_gate_ok_on_a_faithful_rewrite(site, tmp_path):
    root, renderer = site
    d = make_work(tmp_path, rewritten())
    rep = rg.gate(d, root, renderer=renderer)
    assert rep["verdict"] == "OK", rep["details"]
    assert rep["injection_simulee"]["ok"] and rep["duree_s"] < 20
    rg.write_report(d, rep)
    assert json.loads((d / "portail.json").read_text(encoding="utf-8"))["sha256_apres"] == rc.sha256(rewritten().encode())


@pytest.mark.parametrize("apres,code", [
    (body(link_in="guide to school glue"), "S_LIENS"),                                          # lien retire
    (body(link_in=LINK_IN.replace("guide to school glue", "glue tips")), "S_LIENS"),           # ancre changee
    (body(h2a="<h2>Paper Plate Crafts: Start Here</h2>"), "S_TITRES"),                          # titre H2 modifie
    (body(fig2_section=1), "S_BLOCS"),                                                          # figure deplacee de section
    (body(cta=None), "S_BLOCS"),                                                                # encadre CTA supprime
    (rewritten().replace("cheap, fast", "cheap,\u202e fast"), "CARS"),                          # caractere bidi
    (rewritten().replace("Next, talk", "It's important to note that you should delve. Next, talk"), "C4"),
    (rewritten().replace("\n\n", ""), "S_LIGNES"),                                            # corps colle sur une ligne
])
def test_gate_refuses(site, tmp_path, apres, code):
    root, renderer = site
    rep = rg.gate(make_work(tmp_path, apres), root, with_injection=False, renderer=renderer)
    assert rep["verdict"] == "ECHEC" and code in rep["codes"], rep["details"]


def test_gate_c5_cache_matches_files(site, tmp_path):
    root, _ = site
    import humanize_check as hc
    work = tmp_path / "w"
    work.mkdir()
    dup = CONTENT  # copie exacte de l'article : C5 contre l'autre fichier, pas contre lui-meme
    direct = hc.style_gate(dup, [rc.archive_dir(root)], exclude=frozenset({"glue-guide-for-kids-1780000001.json"}))
    with rg.cached_loader(rg.corpus_cache(work, root)):
        cached = hc.style_gate(dup, [rc.archive_dir(root)], exclude=frozenset({"glue-guide-for-kids-1780000001.json"}))
    assert direct.failures == cached.failures and "C5" in cached.failures
    assert (work / rg.CACHE_NAME).is_file()


# ── Injection ───────────────────────────────────────────────────────────────────────────────────

def test_roundtrip_unchanged_content_is_byte_identical(site):
    root, renderer = site
    plan = ri.make_plan(SLUG, post()["content"], renderer, root)
    assert plan.ok, plan.fails
    assert plan.new_json == plan.old_json and plan.new_html == plan.old_html


def test_injection_changes_only_the_body_zone(site):
    root, renderer = site
    new = rewritten() + "\n\n<p>" + " ".join(["Extra calm words for the test."] * 45) + "</p>"
    plan = ri.make_plan(SLUG, new, renderer, root)
    assert plan.ok, plan.fails
    before, after = json.loads(plan.old_json), json.loads(plan.new_json)
    assert list(before) == list(after)
    assert {k for k in before if before[k] != after[k]} == {"content", "word_count", "reading_time"}
    assert after["reading_time"] == rc.generator_counts(new)[1] != before["reading_time"]
    assert plan.new_json.count(b"\r\n") == plan.old_json.count(b"\r\n")
    old, cur = ri.Page.parse(plan.old_html), ri.Page.parse(plan.new_html)
    assert cur.suffix == old.suffix and ri.JSONLD.findall(plan.new_html.decode()) == ri.JSONLD.findall(plan.old_html.decode())
    assert cur.prefix.replace(f"&#128214; {after['reading_time']} min", f"&#128214; {before['reading_time']} min") == old.prefix
    assert "background: #C2410C;" in cur.zone and "#F48C06" not in cur.zone  # correctif servi garde
    assert "Plan for the mess first" in cur.zone and b"\r\n" in plan.new_html


def test_merge3_keeps_served_fixes_and_takes_new_lines():
    base = ["a", "b", "c", "d"]
    ours = ["a", "B!", "c", "d"]       # correctif servi
    theirs = ["a", "b", "c", "D2"]     # reecriture
    assert ri.merge3(base, ours, theirs)[0] == ["a", "B!", "c", "D2"]
    assert ri.merge3(base, ours, base)[0] == ours
    merged, stats = ri.merge3(["x", "b"], ["y", "B!"], ["z", "b"])  # conflit : rendu neuf, correctif repris
    assert merged == ["z", "B!"] and stats["conflits"] == 1


def test_apply_requires_gate_then_restore_is_byte_exact(site, tmp_path):
    root, renderer = fresh_copy(site, tmp_path)
    new = rewritten()
    d = make_work(tmp_path, new)
    assert "portail.json absent" in ri.gate_ok(d, new.encode())
    rep = rg.gate(d, root, renderer=renderer)
    rg.write_report(d, rep)
    assert ri.gate_ok(d, new.encode()) is None
    plan = ri.make_plan(SLUG, new, renderer, root)
    jp, hp = plan.json_path, plan.html_path
    original = (jp.read_bytes(), hp.read_bytes())
    ri.apply(d, plan)
    assert (jp.read_bytes(), hp.read_bytes()) == (plan.new_json, plan.new_html)
    assert json.loads(jp.read_bytes())["content"] == new
    assert ri.restore(d, lambda: renderer, root).startswith("restaure depuis la sauvegarde")
    assert (jp.read_bytes(), hp.read_bytes()) == original


def test_simulation_writes_nothing(site, tmp_path):
    root, renderer = site
    jp = next(rc.archive_dir(root).glob(f"{SLUG}-*.json"))
    hp = rc.articles_dir(root) / f"{SLUG}.html"
    before = (jp.read_bytes(), hp.read_bytes())
    ri.make_plan(SLUG, rewritten(), renderer, root)
    assert (jp.read_bytes(), hp.read_bytes()) == before


# ── Extraction ──────────────────────────────────────────────────────────────────────────────────

def test_inventory_selection_and_extraction(site, tmp_path):
    root, _ = fresh_copy(site, tmp_path)
    archive = rc.archive_dir(root)
    for i in range(6):  # articles « reecriture » (trop courts) de longueurs variees
        write_json(archive / f"short-{i}-17800001{i:02d}.json", post("<p>" + " ".join(["Tiny text."] * (5 + 20 * i)) + "</p>", f"short-{i}"))
    work = tmp_path / "work"
    rows = rx.run_inventory(work, root)
    assert {r["slug"]: r["palier"] for r in rows}["short-0"] == "reecriture"
    assert (work / "inventaire.json").is_file() and (work / rg.CACHE_NAME).is_file()
    sel1 = rx.run_select(work, "0,3", None)
    sel2 = rx.run_select(work, "0,3", None)
    rewrites = {r["slug"] for r in rows if r["palier"] == "reecriture" and not r["bloquants_figes"]}
    assert sel1 == sel2 and len(sel1) == 3 and {r["slug"] for r in sel1} <= rewrites
    assert [r["mots"] for r in sel1] == sorted(r["mots"] for r in sel1)
    first = sel1[0]["slug"]
    (tmp_path / "ex.txt").write_text(first + "\n", encoding="utf-8")
    assert first not in [r["slug"] for r in rx.run_select(work, "0,3", tmp_path / "ex.txt")]
    assert rx.run_extract([SLUG], work, root) == 0
    d = work / SLUG
    assert (d / "avant.html").read_bytes() == CONTENT.encode("utf-8")
    for name in ("avant.txt", "source.json", "figes.json", "fiche_seo_avant.json", "hors_perimetre.json"):
        assert (d / name).is_file(), name
    assert json.loads((d / "figes.json").read_text(encoding="utf-8"))["resume"]["sections"] == 3
    (d / "avant.html").write_bytes(b"<p>autre</p>")  # deja injecte : refus
    assert rx.run_extract([SLUG], work, root) == 1


def test_pick_takes_regular_quantiles_and_one_long_article():
    rows = [{"slug": f"s{i:02d}", "mots": 500 + 100 * i} for i in range(30)]  # 500 .. 3400 mots
    assert [r["mots"] for r in rx.pick(rows, 5)] == [800, 1400, 2000, 2600, 3200]
    rows = [{"slug": f"s{i:02d}", "mots": 500 + 100 * i} for i in range(25)] + [{"slug": "long", "mots": 4000}]
    assert [r["mots"] for r in rx.pick(rows, 5)] == [700, 1200, 1800, 2300, 4000]  # un article > 3000 mots garanti
    assert rx.pick(rows, 0) == []


def test_scripts_compile():
    here = Path(rc.__file__).resolve().parent
    for name in ("rewrite_common", "rewrite_extract", "rewrite_gate", "rewrite_inject", "seo_sheet",
                 "humanize_check", "humanize_inventory"):
        py_compile.compile(str(here / f"{name}.py"), doraise=True)
