"""Inventaire : lecture seule, classement correct.

Porte depuis la branche de conversion (site_lsg_claude) : le test de humanize_cost_estimate (module non porte,
il depend de humanize_existing_posts et de l'API) a ete retire ; le reste est inchange.
"""

import json

import humanize_inventory as inv
from test_humanize_check import GOOD


def test_tier_separates_light_fixes_from_full_rewrites():
    assert inv.tier(set()) == "conforme"
    assert inv.tier({"C4", "C6"}) == "retouche"
    assert inv.tier({"C4", "C9"}) == "reecriture"
    assert inv.tier({"C0"}) == "reecriture"


def one_post(tmp_path, name, content):
    folder = tmp_path / name
    folder.mkdir()
    (folder / "a.json").write_text(json.dumps({"title": name, "content": content}), encoding="utf-8")
    return folder


def test_inventory_classifies_and_never_writes(tmp_path):
    fake = GOOD + "<p>In my classroom I tested this for ten years, as a PhD in child development.</p>"
    cases = {"good": (GOOD, "conforme", None), "fake": (fake, "retouche", "C6"), "short": ("<p>Too short.</p>", "reecriture", "C0")}
    rows = []
    for name, (content, tier, code) in cases.items():  # un dossier par article : le corpus (C5) ne les compare pas entre eux
        folder = one_post(tmp_path, name, content)
        before = (folder / "a.json").read_bytes()
        (row,) = inv.inventory([folder])
        assert row["tier"] == tier and (code is None or code in row["codes"]), (name, row)
        assert (folder / "a.json").read_bytes() == before  # rien n'a ete modifie
        rows.append(row)
    assert "ARTICLES 3 | CONFORMES 1 | RETOUCHE 1 | REECRITURE 1" in inv.summary(rows)


def test_inventory_flags_articles_that_share_their_text(tmp_path):
    posts = tmp_path / "posts"
    posts.mkdir()
    for name in ("a.json", "b.json"):
        (posts / name).write_text(json.dumps({"title": name, "content": GOOD}), encoding="utf-8")
    # le premier article garde son texte, c'est la copie qui est signalee
    assert {r["file"]: r["codes"] for r in inv.inventory([posts])} == {"a.json": [], "b.json": ["C5"]}
