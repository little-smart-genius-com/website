"""Tests hors ligne de rewrite_derived.py (index, cartes, resumes Medium) : aucun reseau, aucun git."""

import json

import pytest

import rewrite_derived as rd

CARD = ('<article class="rounded-2xl overflow-hidden shadow-lg" style="x">\n'
        '  <a href="/articles/{slug}.html" class="block">\n'
        '    <span class="text-xs text-slate-500">{icon} {n} min</span>\n'
        '  </a>\n</article>')


def card(slug, n, icon="&#128214;"):
    return CARD.format(slug=slug, n=n, icon=icon)


def test_cards_updated_only_for_listed_slugs():
    page = "\n".join([card("a-b", 9), card("c-d", 7, "\U0001F4D6"), card("x-y", 3)])
    new, changes, odd = rd.plan_cards(page, {"a-b": 6, "c-d": 7})
    assert changes == ["a-b 9 -> 6"]
    assert card("a-b", 6) in new and card("c-d", 7, "\U0001F4D6") in new and card("x-y", 3) in new
    assert odd == []
    assert rd.plan_cards(new, {"a-b": 6, "c-d": 7})[1] == []


def test_card_with_two_durations_or_two_links_is_left_alone():
    two = card("a-b", 9).replace("</a>", '<span class="text-xs text-slate-500">&#128214; 4 min</span></a>')
    other = card("a-b", 9).replace("</a>", '<a href="/articles/c-d.html">x</a></a>')
    for page in (two, other):
        new, changes, _ = rd.plan_cards(page, {"a-b": 6, "c-d": 2})
        assert new == page and changes == []


def test_duration_near_a_link_outside_a_card_is_reported_not_changed():
    page = '<div><a href="/articles/a-b.html">t</a> <span>&#128214; 9 min</span></div>'
    new, changes, odd = rd.plan_cards(page, {"a-b": 6})
    assert new == page and changes == [] and len(odd) == 1


CONTENT = ("<p>Intro one, with a <a href='#'>link</a> .</p><p>Intro two.</p>"
           "<h2>Why it works</h2><p>First sentence here. Second sentence follows. Third one is cut.</p>"
           "<h2>Pick the level?</h2><p>A very long first sentence " + "word " * 30 + "ends. Not kept.</p>"
           "<h2>Frequently Asked Questions</h2><p>Skipped answer.</p>"
           "<h2>Unclosed</h2><p>Open paragraph <ul><li>item</li></ul><p>Closed one. Done.</p>")


def test_abstract_body_is_an_extract_without_additions():
    body = rd.abstract_body(CONTENT)
    parts = body.split("\n\n")
    assert parts[0] == "Intro one, with a link." and parts[1] == "Intro two."
    assert parts[2] == "**Why it works.** First sentence here. Second sentence follows."
    assert parts[3].startswith("**Pick the level?** A very long first sentence") and "Not kept" not in parts[3]
    assert "Skipped" not in body and "Frequently" not in body
    assert parts[4] == "**Unclosed.** Closed one. Done."


OLD_MD = """# Title Here

*By Jane Fictive · Little Smart Genius*

---

![Featured Image](https://littlesmartgenius.com/images/og/t.jpg)

Old abstract with a fake study.

**Why you should read the full article.** Research-backed.

---

## \U0001F4D6 Read the Full Article

Want the complete guide with printable resources, step-by-step activities, and expert tips?

| \U0001F4DA **Education Blog** — 100+ expert articles on child development | [Visit the Blog](https://littlesmartgenius.com/blog/) |

*Little Smart Genius creates printable educational resources. All resources are crafted by experienced educators and child development specialists.*
"""


def test_new_abstract_replaces_body_byline_and_claims():
    md = rd.new_abstract(OLD_MD, CONTENT)
    assert md.startswith("# Title Here\n\n*By Little Smart Genius*\n\n---\n\n![Featured Image](")
    assert "Jane Fictive" not in md and "fake study" not in md and "Research-backed" not in md
    assert "expert" not in md and "specialists" not in md
    assert "Want the complete guide with printable resources and step-by-step activities?" in md
    assert "**Why it works.** First sentence here." in md
    assert rd.new_abstract(md, CONTENT) == md


def test_new_abstract_refuses_a_remaining_credential():
    with pytest.raises(RuntimeError):
        rd.new_abstract(OLD_MD.replace("Little Smart Genius creates", "Certified teachers create"), CONTENT)
    with pytest.raises(RuntimeError):
        rd.new_abstract("# T\n\nno image, no trailer\n", CONTENT)


@pytest.mark.parametrize("crlf", [False, True])
def test_index_values_follow_the_source_json(tmp_path, monkeypatch, crlf):
    data = {"generated_at": "2026-01-01T00:00:00", "total_articles": 2,
            "articles": [{"slug": "a-b", "word_count": 100, "reading_time": 9},
                         {"slug": "x-y", "word_count": 50, "reading_time": 1}]}
    text = json.dumps(data, indent=2, ensure_ascii=False)
    (tmp_path / "articles.json").write_bytes((text.replace("\n", "\r\n") if crlf else text).encode("utf-8"))
    monkeypatch.setattr(rd, "ROOT", tmp_path)
    changes, missing, out = rd.plan_index("articles.json", {"a-b": {"word_count": 80, "reading_time": 6}}, "STAMP")
    assert changes == ["a-b word_count 100 -> 80", "a-b reading_time 9 -> 6"] and missing == []
    assert (b"\r\n" in out) == crlf
    new = json.loads(out.decode("utf-8"))
    assert new["generated_at"] == "STAMP" and new["articles"][1] == data["articles"][1]
    assert new["articles"][0] == {"slug": "a-b", "word_count": 80, "reading_time": 6}
    assert rd.plan_index("articles.json", {"a-b": {"word_count": 100, "reading_time": 9}}, "S")[2] is None


def test_index_with_unknown_serialisation_is_refused(tmp_path, monkeypatch):
    (tmp_path / "articles.json").write_text('{"articles": []}', encoding="utf-8")
    monkeypatch.setattr(rd, "ROOT", tmp_path)
    with pytest.raises(RuntimeError):
        rd.plan_index("articles.json", {}, "S")


def test_slug_without_medium_abstract_is_skipped(tmp_path, monkeypatch):
    monkeypatch.setattr(rd, "ROOT", tmp_path)
    monkeypatch.setattr(rd, "tracked", lambda spec: {})
    assert not rd.has_medium_abstract("a-b")
    monkeypatch.setattr(rd, "tracked", lambda spec: {"outputs/medium/a-b.md": "S"})
    assert rd.has_medium_abstract("a-b")
    monkeypatch.setattr(rd, "tracked", lambda spec: {})
    (tmp_path / "outputs" / "medium").mkdir(parents=True)
    (tmp_path / "outputs" / "medium" / "a-b.md").write_text("# T\n", encoding="utf-8")
    assert rd.has_medium_abstract("a-b") and not rd.has_medium_abstract("x-y")
