"""Tests hors ligne de rewrite_repair.py (pseudo-balises lues comme un navigateur)."""

import pytest

import rewrite_repair as rr


@pytest.mark.parametrize("broken, fixed", [
    ("<p>word </ junk text> more.</p>", "<p>word more.</p>"),                    # commentaire jusqu'au « > »
    ("<p>word </ junk> .</p>", "<p>word.</p>"),                                  # pas d'espace avant la ponctuation
    ("<p>end.</p compose variation></p>", "<p>end.</p></p>"),                     # fermeture d'element connu
    ("<p>a</P overall sort</p><p>b</p>", "<p>a</p><p>b</p>"),                    # nom en majuscules, attributs jusqu'au « > »
    ("<p>a</bl These story builds></p>", "<p>a</p>"),                            # element inconnu : rien
    ("<p>a</p.\n\nContinue binder <h3>T</h3>", "<p>aT</h3>"),                     # « p. » n'est pas p ; <h3> avale comme le navigateur
    ("<p>lies .</p>\n</.\n\n<figure class='m'><img src='a.webp'></figure>", "<p>lies .</p>\n<img src='a.webp'></figure>"),
    ("<p>x</>y</p>", "<p>xy</p>"),
    ("<p>v</a b=\"c>d\" e>w</p>", "<p>v</a>w</p>"),                               # valeur entre guillemets : « > » ignore
    ("<p>a</br junk>b</p>", "<p>a<br>b</p>"),
    ("<p>a</IMG join playing>b</p>", "<p>ab</p>"),                               # fermeture d'element vide : sans effet
])
def test_pseudo_tags_are_read_like_a_browser(broken, fixed):
    new, n = rr.repair(broken)
    assert (new, n) == (fixed, 1)
    assert rr.pseudo_spans(new) == []
    assert rr.events(new) == rr.events(broken)  # meme arbre pour html.parser, independant de la regle


def test_slash_inside_an_opening_tag_with_junk_attributes_is_not_a_pseudo_tag():
    s = "<p>a.</p>\n<P style area </ur detail problem, > -children yes <h3>T</h3></p>"
    assert rr.pseudo_spans(s) == []
    assert rr.visible(s).startswith("a. -children yes")
    s2 = '<p>x</p><script>if (a </ b) {}</script><!-- </ c --><p>y</p>'
    assert rr.pseudo_spans(s2) == []


def test_valid_markup_is_untouched():
    ok = '<p>Hi <strong>there</strong>.</p>\n<h2 id="x">T</h2>\n<ul><li>a</li><li>b</li></ul><img src="a.webp" alt="b"></p >'
    assert rr.repair(ok) == (ok, 0)


def test_events_see_what_a_browser_hides():
    assert rr.visible("<p>a </ hidden words> b.</p>") == "a b."
    assert rr.visible("<p>a</x hidden=\"y>z\" more>b</p>") == "ab"
    assert rr.events("<p>a</p.junk>b</p>") == rr.events("<p>ab</p>")


def test_checks_catch_a_changed_text_a_moved_image_or_a_new_hole():
    old = '<p>one two.</p><div><img src="a.webp" alt="x"></div><p>three.</p>'
    assert rr.check_side("t", old, old) == []
    assert any("arbre" in f for f in rr.check_side("t", old, old.replace("two", "2")))
    moved = '<p>one two.</p><p>three.</p><div><img src="a.webp" alt="x"></div>'
    assert any("arbre" in f for f in rr.check_side("t", old, moved))
    assert any("trous" in f for f in rr.check_side("t", old, old.replace("two.", "two  three.")))
    assert any("pseudo" in f for f in rr.check_side("t", old, old + "</ x>"))
