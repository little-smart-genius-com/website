"""Le plan du site ne propose jamais a Google un article de data/noindex_articles.txt."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import build_articles


@pytest.mark.parametrize("liste, attendus", [
    ("faible\n", {"bon"}),            # format en ligne : nom seul
    ("faible.html\n", {"bon"}),       # format de la refonte : nom de fichier
    (None, {"bon", "faible"}),        # sans liste, rien n'est retire
])
def test_articles_masques_hors_du_plan(tmp_path, monkeypatch, liste, attendus):
    (tmp_path / "articles").mkdir()
    (tmp_path / "data").mkdir()
    for nom in ("bon", "faible"):
        (tmp_path / "articles" / f"{nom}.html").write_text("x", encoding="utf-8")
    if liste is not None:
        (tmp_path / "data" / "noindex_articles.txt").write_text(liste, encoding="utf-8")
    monkeypatch.setattr(build_articles, "BASE_DIR", str(tmp_path))
    monkeypatch.setattr(build_articles, "_blog_lastmods", lambda articles: {})
    monkeypatch.setattr(build_articles, "_git_lastmod", lambda page: None)
    build_articles.write_sitemap([{"url": f"articles/{nom}.html"} for nom in ("bon", "faible")])
    plan = (tmp_path / "sitemap.xml").read_text(encoding="utf-8")
    assert {nom for nom in ("bon", "faible") if f"/articles/{nom}.html<" in plan} == attendus
