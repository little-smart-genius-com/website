"""Tests hors ligne de rewrite_batch.py (selection figee, verdict du portail, fin de lot) : aucun reseau, aucun git."""

import json
from argparse import Namespace

import rewrite_batch as rb
import rewrite_common as rc


def write_post(root, slug, content, n=1):
    folder = root / "data" / "archive_posts"
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{slug}-{1000 + n}.json"
    (folder / name).write_text(json.dumps({"slug": slug, "content": content}), encoding="utf-8")
    return name


def test_selection_is_frozen_sorted_and_filtered(tmp_path, monkeypatch):
    tpt = '<a href="https://www.teacherspayteachers.com/Product/x">shop</a>'
    posts = {  # slug: (content, palier, bloquants, date)
        "two-links": (f"<p>a {tpt} b {tpt}</p>", "reecriture", [], "2026-01-01"),
        "one-new": (f"<p>{tpt}</p>", "retouche", [], "2026-06-01"),
        "one-old": (f"<p>{tpt}</p>", "reecriture", [], "2026-02-01"),
        "conforme": (f"<p>{tpt}</p>", "conforme", [], "2026-07-01"),
        "blocked": (f"<p>{tpt}</p>", "reecriture", ["texte fige 40%"], "2026-07-01"),
        "excluded": (f"<p>{tpt}</p>", "reecriture", [], "2026-07-01"),
        "broken": (f"<p>{tpt} word </ junk> end</p>", "reecriture", [], "2026-07-01"),
        "no-shop": ("<p>nothing to sell</p>", "reecriture", [], "2026-07-01"),
    }
    inv = []
    for i, (slug, (content, palier, blockers, _)) in enumerate(posts.items()):
        inv.append({"slug": slug, "fichier": write_post(tmp_path, slug, content, i), "mots": 100 + i,
                    "palier": palier, "codes": [], "bloquants_figes": blockers})
    (tmp_path / "articles.json").write_text(json.dumps({"articles": [
        {"slug": s, "iso_date": d} for s, (_, _, _, d) in posts.items()]}), encoding="utf-8")
    (tmp_path / "inv.json").write_text(json.dumps(inv), encoding="utf-8")
    (tmp_path / "excl.txt").write_text("# exclusions\nexcluded\n", encoding="utf-8")
    monkeypatch.setattr(rb, "ROOT", tmp_path)
    out = tmp_path / "liste.tsv"
    args = Namespace(inventaire=str(tmp_path / "inv.json"), n=3, sortie=str(out), exclure=[str(tmp_path / "excl.txt")])
    assert rb.selection(args) == 0
    rows = rb.read_list(out)
    assert [r["slug"] for r in rows] == ["two-links", "one-new", "one-old"]
    assert rows[0] == {"slug": "two-links", "palier": "reecriture", "mots": "100", "liens_tpt": "2", "date": "2026-01-01"}
    args.n = 10  # moins de candidats que demandes : code 1
    assert rb.selection(args) == 1 and len(rb.read_list(out)) == 3
    (tmp_path / "excl2.txt").write_text("two-links\n", encoding="utf-8")
    argv = ["selection", "--inventaire", str(tmp_path / "inv.json"), "--n", "2", "--sortie", str(out),
            "--exclure", str(tmp_path / "excl.txt"), "--exclure", str(tmp_path / "excl2.txt")]
    assert rb.main(argv) == 0  # deux --exclure s'ajoutent : le second ne remplace pas le premier
    assert [r["slug"] for r in rb.read_list(out)] == ["one-new", "one-old"]


def make_slug_dir(work, slug, apres=None, verdict=None, codes=(), stale=False):
    d = work / slug
    d.mkdir(parents=True)
    (d / "source.json").write_text("{}", encoding="utf-8")
    if apres is not None:
        (d / "apres.html").write_bytes(apres.encode("utf-8"))
    if verdict is not None:
        sha = rc.sha256((apres + (" " if stale else "")).encode("utf-8"))
        (d / "portail.json").write_text(json.dumps({"verdict": verdict, "codes": list(codes), "sha256_apres": sha}),
                                        encoding="utf-8")
    return d


def test_verdict_requires_a_green_gate_on_the_exact_file(tmp_path):
    assert rb.verdict(make_slug_dir(tmp_path, "a")) == ("ABSENT", "apres.html absent")
    assert rb.verdict(make_slug_dir(tmp_path, "b", "<p>x</p>")) == ("ECHEC", "portail non lance")
    assert rb.verdict(make_slug_dir(tmp_path, "c", "<p>x</p>", "OK", stale=True))[1] == "apres.html change depuis le portail"
    assert rb.verdict(make_slug_dir(tmp_path, "d", "<p>x</p>", "ECHEC", ["C5", "S_LIENS"])) == ("ECHEC", "C5 S_LIENS")
    assert rb.verdict(make_slug_dir(tmp_path, "e", "<p>x</p>", "OK")) == ("OK", "")


def test_finish_injects_green_articles_and_holds_the_rest(tmp_path, monkeypatch, capsys):
    work, hold = tmp_path / "work", tmp_path / "hold"
    make_slug_dir(work, "ok-one", "<p>x</p>", "OK")
    make_slug_dir(work, "refused", "<p>y</p>", "OK")
    make_slug_dir(work, "failed", "<p>z</p>", "ECHEC", ["C9"])
    make_slug_dir(work, "missing")
    (work / "missing" / "attente.txt").write_text("source cassee\n", encoding="utf-8")
    (work / "liste.tsv").write_text("# entete\nok-one\tr\t1\t1\t\nrefused\tr\t1\t1\t\nfailed\tr\t1\t1\t\nmissing\tr\t1\t1\t\n",
                                    encoding="utf-8")
    calls = []

    def fake_run(args):
        calls.append(args)
        if args[0].endswith("rewrite_inject.py"):
            return (1, "INJECTION REFUSEE S_LIENS") if "refused" in args[1] else (0, "INJECTION OK")
        return 0, "CHECK derives_pas_a_jour=0"

    monkeypatch.setattr(rb, "run", fake_run)
    monkeypatch.setattr(rb, "HOLD", hold)
    args = Namespace(liste=str(work / "liste.tsv"), work=str(work), apply=False)
    assert rb.finir(args) == 0 and calls == [] and not hold.exists()
    assert "A INJECTER ok-one" in capsys.readouterr().out
    args.apply = True
    assert rb.finir(args) == 1  # une injection refusee compte comme erreur
    assert (work / "injectes.txt").read_text(encoding="utf-8").split() == ["ok-one"]
    assert sorted(p.name for p in hold.iterdir()) == ["failed", "missing", "refused"]
    assert (hold / "failed" / "raison.txt").read_text(encoding="utf-8") == "ECHEC : C9\n"
    assert (hold / "missing" / "raison.txt").read_text(encoding="utf-8") == "ABSENT : apres.html absent ; source cassee\n"
    assert (hold / "refused" / "raison.txt").read_text(encoding="utf-8").startswith("ECHEC : injection refusee")
    assert sorted(p.name for p in (hold / "failed").iterdir()) == ["apres.html", "portail.json", "raison.txt", "source.json"]
    assert calls[-1] == ["scripts/rewrite_derived.py", "--slugs", str(work / "injectes.txt"), "--apply"]
    assert sum(c[0].endswith("rewrite_inject.py") for c in calls) == 2
