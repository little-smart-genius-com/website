"""Script de lot de la reecriture : selection figee, preparation, bilan du portail, injection ou mise en attente.

Usage (depuis la racine du site ; WORK = dossier de travail du lot, hors depot) :
  python scripts/rewrite_batch.py selection --inventaire INV.json --n 50 --sortie LISTE.tsv [--exclure F ...]
        articles qui menent a la boutique TPT (lien teacherspayteachers.com dans le content), faisables (palier
        retouche ou reecriture, aucun bloquant fige), corps sain (0 pseudo-balise), hors exclusions ; tri : liens TPT
        (decroissant), date (recente d'abord), slug. Liste figee : slug, palier, mots, liens_tpt, date.
  python scripts/rewrite_batch.py preparer --liste LISTE.tsv --work WORK [--taille 4]
        WORK/<slug>/ par rewrite_extract.py, puis WORK/lots.txt (lots de 4 dans l'ordre de la liste)
  python scripts/rewrite_batch.py bilan --liste LISTE.tsv --work WORK
        une ligne par article : OK (portail.json OK pour le apres.html exact), ECHEC <codes>, ABSENT
  python scripts/rewrite_batch.py finir --liste LISTE.tsv --work WORK [--apply]
        OK -> rewrite_inject.py --apply ; ECHEC ou ABSENT -> data/rewrite_hold/<slug>/ (apres.html, portail.json,
        source.json, raison.txt avec le motif de WORK/<slug>/attente.txt s'il existe) ; puis rewrite_derived.py --apply sur les articles injectes (WORK/injectes.txt)
Sorties courtes : une ligne par article et une ligne de totaux ; code 1 si une etape echoue.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rewrite_common as rc  # noqa: E402
import rewrite_repair as rr  # noqa: E402

ROOT = rc.PROJECT_ROOT
HOLD = ROOT / "data" / "rewrite_hold"
TPT = "teacherspayteachers.com"
ENV = dict(os.environ, PYTHONIOENCODING="utf-8")


def read_list(path: Path) -> list[dict]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            slug, palier, mots, liens, date = (line.split("\t") + [""] * 5)[:5]
            rows.append({"slug": slug, "palier": palier, "mots": mots, "liens_tpt": liens, "date": date})
    return rows


def run(args: list[str]) -> tuple[int, str]:
    r = subprocess.run([sys.executable, *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=ENV)
    out = (r.stdout.strip().splitlines() or [""])[-1]
    return r.returncode, out if r.returncode == 0 else (out + " " + r.stderr.strip()[-300:]).strip()


def selection(args) -> int:
    inv = {a["slug"]: a for a in json.loads(Path(args.inventaire).read_text(encoding="utf-8"))}
    excl = set()
    for f in args.exclure or []:
        excl |= {line.split()[0] for line in Path(f).read_text(encoding="utf-8").splitlines()
                 if line.strip() and not line.startswith("#") and line.split()}
    dates = {a["slug"]: a.get("iso_date", "") for a in
             json.loads((ROOT / "articles.json").read_text(encoding="utf-8"))["articles"]}
    rows = []
    for slug, a in inv.items():
        if a["palier"] not in ("retouche", "reecriture") or a["bloquants_figes"] or slug in excl:
            continue
        content = rc.load_json(rc.archive_dir(ROOT) / a["fichier"])[1].get("content", "")
        n_tpt = content.count(TPT)
        if n_tpt and not rr.pseudo_spans(content):
            rows.append((slug, a["palier"], a["mots"], n_tpt, dates.get(slug, "")))
    rows.sort(key=lambda r: r[0])                    # tris stables : slug, puis date recente, puis liens TPT
    rows.sort(key=lambda r: r[4], reverse=True)
    rows.sort(key=lambda r: r[3], reverse=True)
    pick = rows[:args.n]
    head = "# slug\tpalier\tmots\tliens_tpt\tdate (liste figee : rewrite_batch.py selection)\n"
    Path(args.sortie).write_bytes((head + "".join(f"{s}\t{p}\t{m}\t{n}\t{d}\n" for s, p, m, n, d in pick)).encode("utf-8"))
    pal = {p: sum(1 for r in pick if r[1] == p) for p in ("retouche", "reecriture")}
    print(f"SELECTION candidats={len(rows)} retenus={len(pick)} retouche={pal['retouche']} reecriture={pal['reecriture']} "
          f"mots={sum(int(r[2]) for r in pick)} -> {args.sortie}")
    return 0 if len(pick) == args.n else 1


def preparer(args) -> int:
    rows, work = read_list(Path(args.liste)), Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    todo = [r["slug"] for r in rows if not (work / r["slug"] / "avant.html").exists()]
    for i in range(0, len(todo), 10):
        code, out = run(["scripts/rewrite_extract.py", "--slugs", ",".join(todo[i:i + 10]), "--out", str(work)])
        if code:
            print(f"ERREUR extraction : {out}")
            return 1
    lots = [rows[i:i + args.taille] for i in range(0, len(rows), args.taille)]
    (work / "lots.txt").write_bytes("".join(f"L{k + 1}\t" + " ".join(r["slug"] for r in lot) + "\n"
                                            for k, lot in enumerate(lots)).encode("utf-8"))
    ok = sum((work / r["slug"] / "avant.html").exists() for r in rows)
    print(f"PREPARATION articles={len(rows)} dossiers={ok} lots={len(lots)} -> {work / 'lots.txt'}")
    return 0 if ok == len(rows) else 1


def verdict(d: Path) -> tuple[str, str]:
    apres, port = d / "apres.html", d / "portail.json"
    if not apres.is_file():
        return "ABSENT", "apres.html absent"
    if not port.is_file():
        return "ECHEC", "portail non lance"
    rep = json.loads(port.read_text(encoding="utf-8"))
    if rep.get("sha256_apres") != rc.sha256(apres.read_bytes()):
        return "ECHEC", "apres.html change depuis le portail"
    if rep.get("verdict") != "OK":
        return "ECHEC", " ".join(rep.get("codes", [])) or "portail en echec"
    return "OK", ""


def bilan(args) -> int:
    rows, work = read_list(Path(args.liste)), Path(args.work)
    counts = {"OK": 0, "ECHEC": 0, "ABSENT": 0}
    for r in rows:
        v, why = verdict(work / r["slug"])
        counts[v] += 1
        print(f"{v} {r['slug']}" + (f" : {why}" if why else ""))
    print(f"BILAN articles={len(rows)} ok={counts['OK']} echec={counts['ECHEC']} absent={counts['ABSENT']}")
    return 0


def finir(args) -> int:
    rows, work = read_list(Path(args.liste)), Path(args.work)
    injected, held, errors = [], [], 0
    for r in rows:
        slug, d = r["slug"], work / r["slug"]
        v, why = verdict(d)
        if v == "OK":
            if args.apply:
                code, out = run(["scripts/rewrite_inject.py", str(d), "--apply"])
                if code:
                    errors += 1
                    v, why = "ECHEC", f"injection refusee : {out[:200]}"
            if v == "OK":
                injected.append(slug)
                print(f"INJECTE {slug}" if args.apply else f"A INJECTER {slug}")
                continue
        held.append(slug)
        if (d / "attente.txt").is_file():  # motif d'une mise en attente decidee avant tout redacteur
            why = f"{why} ; {(d / 'attente.txt').read_text(encoding='utf-8').strip()}"
        if args.apply:
            dest = HOLD / slug
            dest.mkdir(parents=True, exist_ok=True)
            for name in ("apres.html", "portail.json", "source.json"):
                if (d / name).is_file():
                    shutil.copy2(d / name, dest / name)
            (dest / "raison.txt").write_bytes(f"{v} : {why}\n".encode("utf-8"))
        print(f"{'EN ATTENTE' if args.apply else 'A METTRE EN ATTENTE'} {slug} : {v} {why}")
    (work / "injectes.txt").write_bytes(("\n".join(injected) + "\n").encode("utf-8"))
    derived = "non lance"
    if args.apply and injected:
        code, derived = run(["scripts/rewrite_derived.py", "--slugs", str(work / "injectes.txt"), "--apply"])
        errors += bool(code)
    print(f"FIN injectes={len(injected)} en_attente={len(held)} erreurs={errors} ; derives : {derived}")
    return 1 if errors else 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("selection")
    s.add_argument("--inventaire", required=True)
    s.add_argument("--n", type=int, default=50)
    s.add_argument("--sortie", required=True)
    s.add_argument("--exclure", nargs="+", action="extend")  # plusieurs --exclure s'ajoutent
    p = sub.add_parser("preparer")
    p.add_argument("--liste", required=True)
    p.add_argument("--work", required=True)
    p.add_argument("--taille", type=int, default=4)
    for name in ("bilan", "finir"):
        q = sub.add_parser(name)
        q.add_argument("--liste", required=True)
        q.add_argument("--work", required=True)
        if name == "finir":
            q.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)
    return {"selection": selection, "preparer": preparer, "bilan": bilan, "finir": finir}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
