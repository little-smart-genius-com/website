"""Tests hors ligne de rewrite_repair2.py (structure figee reparee, page servie = rendu du build)."""

import json

import pytest

import rewrite_inject as ri
import rewrite_repair2 as r2

CTA = ('<div class="cta-box" style="background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); padding: 30px; '
       'border-radius: 15px; margin: 30px 0; text-align: center;">')
READY = '    <h3 style="color: white; margin-bottom: 15px;">Ready to Enhance Your Teaching?</h3>'
TPT = ('        <a href="https://www.teacherspayteachers.com/Product/X-1" target="_blank" rel="noopener" '
       'style="background: white;">X</a>')


# ── Regles communes ─────────────────────────────────────────────────────────────────────────────

def test_unclosed_comment_is_removed_and_what_it_hid_becomes_visible():
    s = "<p>a.</p>\n<p <gem change><!--\n<div class=\"cta-box\"><a href=\"https://www.teacherspayteachers.com/P\">T</a></div>"
    new, notes = r2.fix_comment(s)
    assert "<!--" not in new and notes == ["C1 commentaire non ferme retire"]
    assert r2.counts(new)["tpt"] == 1 and r2.counts(s)["tpt"] == 0


def test_closed_comment_is_kept():
    s = "<p>a</p><!-- note --><p>b</p>"
    assert r2.fix_comment(s) == (s, [])


def test_empty_heading_opener_is_removed():
    new, notes = r2.fix_headings("<p>a.</p>\n<h2>\n\n<p>Para text.</p>\n<h2>Next</h2>")
    assert new == "<p>a.</p>\n\n\n<p>Para text.</p>\n<h2>Next</h2>"
    assert notes == ["C2 titre <h2> vide retire"]


@pytest.mark.parametrize("broken, fixed", [
    ("<h2>Make Your Own\n\n<p>Body.</p>", "<h2>Make Your Own</h2>\n\n<p>Body.</p>"),           # fin de ligne
    ("<H3>Start with one page.</P>\n\n<h2>Next</h2>", "<H3>Start with one page.</h3>\n\n<h2>Next</h2>"),  # </P> mal appariee
    ("<h2>\nLet keeping rotation\nmore</h2x>\n<p>b</p>", "<h2>\nLet keeping rotation</h2>\nmore</h2x>\n<p>b</p>"),
])
def test_unclosed_heading_is_closed_at_the_end_of_its_first_text_line(broken, fixed):
    new, notes = r2.fix_headings(broken)
    assert new == fixed and notes[0].startswith("C3")
    assert r2.defects(new) < r2.defects(broken)


def test_orphan_block_closers_are_removed():
    new, notes = r2.fix_orphans("<p>a</p>\n</div>\n<figure><img src='a.webp'></figure>\n</figure>")
    assert new == "<p>a</p>\n\n<figure><img src='a.webp'></figure>\n"
    assert notes == ["C4 fermeture orpheline </div> retiree", "C4 fermeture orpheline </figure> retiree"]


def test_in_the_json_a_closer_paired_by_build_regexes_is_kept():
    # la balise <span class=" ... avale l'ouverture du bloc ; le build retire quand meme le bloc par expression
    s = ('<p>a <span class=" junk <div class="related-articles">\n<h3>You Might Also Like</h3><ul><li>x</li></ul>\n'
         '</div>\n' + CTA + '\n' + READY + '\n</div>')
    assert r2.fix_orphans(s, source=True)[0] == s
    assert r2.fix_orphans(s)[0] != s


def test_junk_tag_swallowing_a_block_opener_is_cut_back_to_the_opener():
    s = "<p>Text before <pick same only absent visual maybe\n\nmore hidden words.\n\n<figure class=\"x\"><img src='a.webp'></figure>"
    new, notes = r2.fix_swallowed(s)
    assert new == "<p>Text before\n\n<figure class=\"x\"><img src='a.webp'></figure>"
    assert r2.visible_text(new) == r2.visible_text(s)  # le charabia etait deja cache
    assert notes[0].startswith("C5 balise de charabia <pick ...>")
    assert r2.scan(new).orphans == [] and r2.scan(s).orphans == [(len(s) - 9, len(s), "figure")]


def test_in_the_json_only_the_junk_hidden_in_the_page_is_removed():
    junk = "<pick hidden one two three four five six"
    content = f'<p>Start {junk} still visible in the page <div class="note">\n<p>x</p>\n</div>'
    served = f'<p>Start {junk}\n<div style="margin: 2.5rem 0;"><figure><img src="a.webp"></figure></div>\n'
    new, notes = r2.fix_swallowed(content, served)
    assert new == '<p>Start still visible in the page <div class="note">\n<p>x</p>\n</div>'
    assert "8 mots caches dans la page retires, 5 mots visibles dans la page gardes" in notes[0]
    assert r2.fix_swallowed(content)[0] == '<p>Start <div class="note">\n<p>x</p>\n</div>'  # sans page : tout


def test_text_gap_counts_words_on_each_side():
    assert r2.text_gap("<p>a b c</p>", "<p>a x c d</p>") == (1, 2)


def test_junk_tag_without_swallowed_opener_is_left_alone():
    s = "<p>a <yet untra aggressive no real.</em> b</p>"
    assert r2.fix_swallowed(s) == (s, [])


# ── Regles du JSON ──────────────────────────────────────────────────────────────────────────────

def test_heading_opener_swallowed_in_the_json_is_restored_from_the_served_page():
    content = "<p>skills</details>Easy Steps to Turn Coloring</h2>\n\n<p>Body</p>"
    zone = '<p>skills</details>\n<h2 id="easy-steps">Easy Steps to Turn <a href="/x" class="internal-link">Coloring</a></h2>'
    new, notes = r2.fix_json_openers(content, zone)
    assert new == "<p>skills</details><h2>Easy Steps to Turn Coloring</h2>\n\n<p>Body</p>"
    assert notes == ["J1 ouverture <h2> remise (Easy Steps to Turn Coloring)"]
    assert r2.fix_json_openers(content, "<p>other</p>") == (content, [])  # pas de titre servi : rien


def test_related_block_opener_is_restored_only_if_the_page_shows_the_cta_box():
    content = "<p>end</p>\n    <h3>You Might Also Like</h3>\n<ul><li>x</li></ul>\n</div>\n" + CTA + "\n" + READY + "\n</div>"
    new, notes = r2.fix_json_related(content, "<p>end</p>\n" + READY)
    assert new.startswith("<p>end</p>\n" + r2.RELATED_OPEN + "\n    <h3>You Might Also Like</h3>")
    assert r2.RELATED_OK.search(new) and notes == ["J2 ouverture du bloc related-articles remise"]
    assert r2.fix_json_related(content, "<p>end</p>") == (content, [])


def test_dead_link_absent_from_the_page_is_unwrapped():
    content = "<strong>See <a href='https' target='_blank'>our articles</a>.</strong>"
    assert r2.fix_json_dead_links(content, "<strong>See our articles.</strong>")[0] == "<strong>See our articles.</strong>"
    assert r2.fix_json_dead_links(content, content)[0] == content


def test_tag_missing_its_gt_is_closed_when_the_page_shows_the_hidden_text():
    content = "<p>a</p><p\n\nAll right fine continuous center cognitive ensure becomes every</hpro>"
    zone = "<p>a</p>\n\nAll right fine continuous center cognitive ensure becomes every"
    new, notes = r2.fix_json_hidden(content, zone)
    assert new == "<p>a</p><p>\n\nAll right fine continuous center cognitive ensure becomes every</hpro>"
    assert notes and notes[0].startswith("J4")


def test_figure_opener_swallowed_in_the_json_is_restored_from_the_page():
    content = "<p>hands!<img src='../images/a.webp' alt='x'></figure>\n<p>b</p>"
    zone = "<p>hands!</p>\n<div style=\"margin: 2.5rem 0;\"><figure class=\"my-8\"><img src='../images/a.webp' alt='x'></figure></div>"
    new, notes = r2.fix_json_figures(content, zone)
    assert new == "<p>hands!<figure class=\"my-8\"><img src='../images/a.webp' alt='x'></figure>\n<p>b</p>"
    assert notes == ['J5 ouverture <figure class="my-8"> remise devant l\'image']


# ── Regles de la page ───────────────────────────────────────────────────────────────────────────

def test_cta_box_opener_is_restored_in_the_page_from_the_json():
    zone = "<p>end</p>\n" + READY + "\n<div style=\"display: flex;\">\n" + TPT + "\n</div>\n</div>"
    new, notes = r2.fix_page_cta(zone, "<p>end</p>\n" + CTA + "\n" + READY)
    assert new == "<p>end</p>\n" + CTA + "\n" + zone[len("<p>end</p>\n"):]
    assert notes == ["P1 ouverture de l'encadre cta-box remise"]
    assert r2.scan(new).orphans == [] and r2.scan(zone).orphans
    assert r2.fix_page_cta(new, CTA) == (new, [])  # deja la : rien


def test_image_wrapper_opener_is_restored_in_the_page():
    zone = "<p>a</p>\nContent text<figure class='my-8'><img src='a.webp'></figure></div>\n<p>b</p>"
    new, notes = r2.fix_page_wrappers(zone)
    assert new == "<p>a</p>\nContent text\n<div style=\"margin: 2.5rem 0;\"><figure class='my-8'><img src='a.webp'></figure></div>\n<p>b</p>"
    assert notes == ["P2 ouverture du cadre d'image remise"] and r2.scan(new).orphans == []


# ── Mesures, reprise des lignes servies ─────────────────────────────────────────────────────────

def test_counts_read_like_a_browser():
    zone = ('<h2 id="a">Title <a href="/articles/x.html" class="internal-link" style="c">One</a></h2>\n'
            '<p><a href="https://www.teacherspayteachers.com/P">T</a> <img src="a.webp"> words here</p>\n'
            '<!-- <a href="/articles/hidden.html">h</a> -->')
    c = r2.counts(zone)
    assert (c["tpt"], c["internes"], c["images"], c["titres"]) == (1, 1, 1, ["Title One"])


def test_keep_served_restores_served_bytes_for_equivalent_lines_only():
    served = ['<p>A <a href="/articles/x.html" class="internal-link" style="s">child</a> runs.</p>',
              '<a href="/freebies.html" style="background: #C2410C; color: white;">Get</a>',
              '<h2>Make Your Own</h2>']
    rendered = ['<p>A child runs.</p>', '<a href="/freebies.html" style="background: #F48C06; color: white;">Get</a>',
                '<h2 id="make-your-own">Make Your Own</h2>', '<p>new line</p>']
    assert r2.keep_served(rendered, served) == served[:2] + rendered[2:]


def test_render_gaps_ignore_the_cta_box_and_split_images():
    base = "<h2>T</h2>\n" + CTA + "\n" + READY + "\n</div>"
    assert r2.verdict(base, base) == "OK"
    assert r2.verdict("<h2>T</h2>\n<h3>X</h3>", base) == "CASSE"


# ── Plan complet sur un site minimal (rendu du build simule) ────────────────────────────────────

class FakeRenderer:
    """Rendu simule : le content tel quel (le vrai Renderer importe build_articles.py)."""

    def zone(self, data, slug, content):
        return content


def _site(tmp_path, content, zone):
    (tmp_path / "data" / "archive_posts").mkdir(parents=True)
    (tmp_path / "articles").mkdir()
    data = {"slug": "s", "content": content, "word_count": 3, "reading_time": 1}
    (tmp_path / "data" / "archive_posts" / "s-1.json").write_bytes(json.dumps(data, indent=2, ensure_ascii=False).encode())
    page = ('<html><head></head><body><span class="reading-time">&#128214; 1 min read</span>' + ri.START + zone + ri.END
            + "\n</body></html>")
    (tmp_path / "articles" / "s.html").write_bytes(page.encode())


def test_plan_repairs_json_and_page_and_writes_both(tmp_path):
    body = "<p>One two.</p>\n<h2>\n<p>Three four five.</p>"
    _site(tmp_path, body, body)
    res = r2.plan("s", tmp_path, FakeRenderer())
    assert res.etat == "OK" and res.rendu == "OK->OK" and res.strategie.startswith("A")
    r2.save_and_write(res, tmp_path / "save")
    new = json.loads((tmp_path / "data" / "archive_posts" / "s-1.json").read_text(encoding="utf-8"))
    assert new["content"] == "<p>One two.</p>\n\n<p>Three four five.</p>"
    assert ri.Page.parse((tmp_path / "articles" / "s.html").read_bytes()).zone == new["content"]
    assert (tmp_path / "save" / "s" / "s.html").read_bytes().count(b"<h2>") == 1  # sauvegarde de l'original
    assert b"\r\n" not in (tmp_path / "articles" / "s.html").read_bytes()


def test_plan_refuses_when_the_repair_makes_page_and_json_text_diverge(tmp_path):
    junk = "<pick hidden one two three four five six"
    _site(tmp_path, f'<p>Start {junk} more visible words <div class="note">\n<p>x</p>\n</div>',
          f'<p>Start {junk} <div class="note">\n<p>x</p>\n</div>')
    res = r2.plan("s", tmp_path, FakeRenderer())
    assert res.etat == "REFUS" and res.write is None
    assert any("plus divergent qu'avant (page seule 0->0, rendu seul 0->3 mots)" in m for m in res.motifs)


def test_plan_keeps_a_text_divergence_that_predates_the_repair_and_reports_it(tmp_path):
    _site(tmp_path, "<h2>T\n<p>a</p>", "<h2>T\n<p>a</p>\n<p>text only in the page</p>")
    res = r2.plan("s", tmp_path, FakeRenderer())
    assert res.etat == "OK" and res.info["texte_page_seule_rendu_seul"] == "5/0 -> 5/0"


def test_plan_leaves_a_sound_article_alone(tmp_path):
    _site(tmp_path, "<h2>T</h2>\n<p>a</p>", "<h2>T</h2>\n<p>a</p>")
    assert r2.plan("s", tmp_path, FakeRenderer()).etat == "SAIN"


def test_has_medium_finds_the_summary_file(tmp_path):
    assert not r2.has_medium(tmp_path, "s")  # ni fichier ni objet suivi : derives sans la partie Medium
    (tmp_path / "outputs" / "medium").mkdir(parents=True)
    (tmp_path / "outputs" / "medium" / "s.md").write_bytes(b"x")
    assert r2.has_medium(tmp_path, "s")
