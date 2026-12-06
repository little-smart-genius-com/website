"""Reparation des corps casses (pseudo-balises fermantes) sans changer le texte visible.

Usage (depuis la racine du site) :
  python scripts/rewrite_repair.py --list SORTIE [--root DIR]        articles a reparer (slug, pseudo-balises)
  python scripts/rewrite_repair.py --slugs FICHIER [--root DIR] [--json SORTIE]                    simulation
  python scripts/rewrite_repair.py --slugs FICHIER --apply --save DIR [--root DIR] [--json SORTIE]  ecriture

Regle 1 (pseudo-balise) : un « </ » qui n'ouvre pas une balise fermante valide (</nom> ou </nom >) est lu comme le
lit un navigateur (tokeniseur HTML5) : « </ » + lettre = balise fermante dont le nom va jusqu'a un blanc, « / » ou
« > », puis des attributs (valeurs entre guillemets comprises) jusqu'au « > » ; « </ » + autre chose = commentaire
jusqu'au premier « > » ; « </> » = rien. Ce que le navigateur cache est retire ; la fermeture d'un element connu
devient </nom> (</br> devient <br>) ; autour d'un retrait, pas de double espace ni d'espace avant une ponctuation.
La regle s'applique au content du JSON source et, a l'identique, a la zone du corps de la page servie : les images
posees par build dans la page ne bougent pas (aucun nouveau rendu). Le content n'est pas reequilibre : c'est une source
que build transforme (paragraphes), pas du HTML final.
Controles avant toute ecriture (sinon rien n'est ecrit pour l'article) : 0 pseudo-balise apres ; texte visible
identique (aux espaces pres) selon html.parser de Python, independant de la regle ; trous (espace avant ponctuation,
double espace) pas plus nombreux ; balises ouvrantes identiques et dans le meme ordre ; JSON : seuls content,
word_count et reading_time changent, serialisation reproduite ; page : controles de rewrite_inject.check_page
(JSON-LD, <head>, hors zone au temps de lecture pres, squelette fige).
Ecriture : sauvegarde octet pour octet dans SAVE/<slug>/ (jamais ecrasee), puis JSON et page en tout ou rien.
"""

from __future__ import annotations

import argparse
import html as htmllib
import json
import re
import sys
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rewrite_common as rc  # noqa: E402
import rewrite_inject as ri  # noqa: E402

VALID_CLOSE = re.compile(r"</[A-Za-z][A-Za-z0-9]*\s*>")
NAME = re.compile(r"[^\s/>]*")

ANY_TAG = re.compile(r"<!--.*?-->|<[A-Za-z/!?][^>]*>", re.S)
TRUNC = re.compile(r"(?<=[A-Za-z]) [.,;:!?](?=\s|$)")
DOUBLE = re.compile(r"(?<=[A-Za-z]) {2,}(?=[A-Za-z])")
PUNCT = ".,;:!?"
BLANK = " \t"


# ─── regle 1 : pseudo-balises ─────────────────────────────────────────

def _tag_end(s: str, p: int) -> int:
    """Fin (apres « > ») d'une balise fermante a partir de ses attributs, valeurs entre guillemets comprises."""
    n = len(s)
    while p < n:
        c = s[p]
        if c == ">":
            return p + 1
        if c == "=":
            p += 1
            while p < n and s[p] in " \t\n\r\f":
                p += 1
            if p < n and s[p] in "\"'":
                q = s.find(s[p], p + 1)
                if q < 0:
                    return n
                p = q + 1
            continue
        p += 1
    return n


def pseudo_spans(s: str) -> list[tuple[int, int, str]]:
    """(debut, fin, remplacement) de chaque pseudo-balise fermante, lue comme un navigateur : seuls les « </ » du
    texte comptent ; une balise ouvrante (attributs de charabia compris), un commentaire, <script> ou <style> sont
    sautes en entier."""
    out: list[tuple[int, int, str]] = []
    i, n = 0, len(s)
    while (j := s.find("<", i)) >= 0:
        nxt = s[j + 1:j + 2]
        if s.startswith("<!--", j):
            e = s.find("-->", j + 4)
            i = n if e < 0 else e + 3
            continue
        if nxt in ("!", "?"):
            e = s.find(">", j)
            i = n if e < 0 else e + 1
            continue
        if nxt.isascii() and nxt.isalpha():
            name = NAME.match(s, j + 1).group(0)
            i = _tag_end(s, j + 1 + len(name))
            if name.lower() in ("script", "style"):
                m = re.compile(rf"</{name}\s*>", re.I).search(s, i)
                i = m.end() if m else n
            continue
        if nxt != "/":
            i = j + 1
            continue
        if m := VALID_CLOSE.match(s, j):
            i = m.end()
            continue
        k = j + 2
        if k < len(s) and s[k] == ">":
            out.append((j, k + 1, ""))
        elif k < len(s) and s[k].isascii() and s[k].isalpha():
            name = NAME.match(s, k).group(0)
            low = name.lower()
            rep = "<br>" if low == "br" else (f"</{low}>" if low in rc.KNOWN and low not in rc.VOID else "")
            out.append((j, _tag_end(s, k + len(name)), rep))
        else:
            gt = s.find(">", k)
            out.append((j, gt + 1 if gt >= 0 else len(s), ""))
        i = out[-1][1]
    return out


def remove_spans(s: str, spans: list[tuple[int, int, str]]) -> str:
    out: list[str] = []
    last = 0
    for a, b, rep in spans:
        out.append(s[last:a])
        if rep:
            out.append(rep)
        elif "".join(out[-2:]).endswith(tuple(BLANK)):
            while b < len(s) and s[b] in BLANK:
                b += 1
            if b < len(s) and s[b] in PUNCT:
                out = ["".join(out).rstrip(BLANK)]
        last = b
    out.append(s[last:])
    return "".join(out)


def repair(s: str) -> tuple[str, int]:
    spans = pseudo_spans(s)
    return remove_spans(s, spans), len(spans)


# ─── mesures ──────────────────────────────────────────────────────────

def _no_raw(s: str) -> str:
    return re.sub(r"<(script|style)\b[^>]*>.*?</\1\s*>", "", s, flags=re.S | re.I)


class _Events(HTMLParser):
    """Lecture par html.parser (tokeniseur HTML5 : « </ » casse = commentaire ou fermeture a attributs ignores)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ev: list[tuple] = []

    def handle_starttag(self, tag, attrs):
        self.ev.append(("S", tag, tuple(attrs)))

    def handle_startendtag(self, tag, attrs):
        self.ev.append(("S", tag, tuple(attrs)))

    def handle_endtag(self, tag):
        if tag == "br":
            self.ev.append(("S", "br", ()))  # </br> vaut <br> pour un navigateur
        elif tag in rc.KNOWN and tag not in rc.VOID:  # fermeture d'un element inconnu ou vide (</img>) : sans effet
            self.ev.append(("E", tag))

    def handle_data(self, data):
        if self.ev and self.ev[-1][0] == "D":
            self.ev[-1] = ("D", self.ev[-1][1] + data)
        else:
            self.ev.append(("D", data))


def _norm(text: str) -> str:
    return re.sub(r" ([.,;:!?])", r"\1", re.sub(r"\s+", " ", text)).strip()


def events(s: str) -> list[tuple]:
    """Arbre lu par html.parser : balises (attributs compris) et texte (espaces reduits), commentaires ignores.
    Independant de la regle de reparation : deux corps aux memes evenements s'affichent pareil."""
    p = _Events()
    p.feed(s)
    p.close()
    out = []
    for e in p.ev:
        if e[0] != "D":
            out.append(e)
        elif _norm(e[1]):
            out.append(("D", _norm(e[1])))
    return out


def visible(s: str) -> str:
    return " ".join(e[1] for e in events(_no_raw(s)) if e[0] == "D")


def holes(s: str) -> int:
    s = _no_raw(s)
    s = remove_spans(s, pseudo_spans(s))
    nodes = [htmllib.unescape(t) for t in ANY_TAG.split(s)]
    return sum(len(TRUNC.findall(t)) + len(DOUBLE.findall(t)) for t in nodes)


def check_side(label: str, old: str, new: str) -> list[str]:
    fails = []
    n = len(pseudo_spans(new))
    if n:
        fails.append(f"{label} : encore {n} pseudo-balise(s)")
    if events(old) != events(new):
        fails.append(f"{label} : arbre lu par html.parser change (balises ou texte visible)")
    if holes(new) > holes(old):
        fails.append(f"{label} : trous {holes(old)} -> {holes(new)}")
    return fails


# ─── plan par article ─────────────────────────────────────────────────

def plan(slug: str, root: Path) -> dict:
    json_path = rc.find_json(slug, root)
    html_path = rc.articles_dir(root) / f"{slug}.html"
    old_json, data = rc.load_json(json_path)
    old_html = html_path.read_bytes()
    page = ri.Page.parse(old_html)
    content = data.get("content", "")
    new_content, n_json = repair(content)
    new_zone, n_html = repair(page.zone)
    res = {"slug": slug, "pseudo_json": n_json, "pseudo_page": n_html, "fails": [],
           "json_change": new_content != content, "page_change": new_zone != page.zone}
    if not res["json_change"] and not res["page_change"]:
        res["etat"] = "SAIN"
        return res
    res["fails"] += check_side("JSON", content, new_content) + check_side("page", page.zone, new_zone)
    try:
        new_json, new_data = ri.plan_json(old_json, data, new_content)
    except ri.InjectError as exc:
        res["fails"].append(f"JSON : {exc}")
        new_json, new_data = old_json, data
    rt_old, rt_new = data.get("reading_time"), new_data.get("reading_time")
    prefix = page.prefix
    if rt_new != rt_old:
        if len(ri.RT_SPAN.findall(prefix)) != 1:
            res["fails"].append("temps de lecture affiche introuvable ou multiple")
        prefix = ri.RT_SPAN.sub(lambda m: m.group(0).replace(f"; {m.group(1)} min", f"; {rt_new} min"), prefix, count=1)
    new_html = page.assemble(prefix, new_zone)
    page_fails, info = ri.check_page(page, new_html, rt_old, rt_new)
    if events(page.zone) == events(new_zone):
        # le squelette fige compare le HTML brut (titres, blocs) : une pseudo-balise retiree dedans le change, alors que
        # l'arbre lu (balises, attributs, texte, ordre) est identique ; ces ecarts-la seulement sont admis
        res["squelette_brut_change"] = sum(f.startswith("S_") for f in page_fails)
        page_fails = [f for f in page_fails if not f.startswith("S_")]
    res["fails"] += [f"page : {f}" for f in page_fails]
    res.update(mots=f"{data.get('word_count')} -> {new_data.get('word_count')}", lecture=f"{rt_old} -> {rt_new}",
               images_changees_de_section=info.get("images_changees_de_section"), etat="OK" if not res["fails"] else "ECHEC")
    res["_write"] = (json_path, old_json, new_json, html_path, old_html, new_html)
    return res


def save_and_write(res: dict, save: Path) -> None:
    json_path, old_json, new_json, html_path, old_html, new_html = res["_write"]
    d = save / res["slug"]
    d.mkdir(parents=True, exist_ok=True)
    for src, data in ((json_path, old_json), (html_path, old_html)):
        if not (d / src.name).exists():
            (d / src.name).write_bytes(data)
    ri.write_pair(json_path, new_json, old_json, html_path, new_html)
    manifest = {"date": datetime.now().isoformat(timespec="seconds"), "slug": res["slug"],
                "sha256": {"json_avant": rc.sha256((d / json_path.name).read_bytes()), "json_apres": rc.sha256(new_json),
                           "html_avant": rc.sha256((d / html_path.name).read_bytes()), "html_apres": rc.sha256(new_html)},
                "pseudo_json": res["pseudo_json"], "pseudo_page": res["pseudo_page"], "mots": res["mots"],
                "lecture": res["lecture"]}
    (d / "reparation.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf-8")


def list_broken(root: Path, out: Path) -> int:
    rows = []
    for slug, json_path in sorted(rc.slug_index(root).items()):
        _, data = rc.load_json(json_path)
        n_j = len(pseudo_spans(data.get("content", "")))
        html_path = rc.articles_dir(root) / f"{slug}.html"
        n_h = len(pseudo_spans(ri.Page.parse(html_path.read_bytes()).zone)) if html_path.exists() else 0
        if n_j or n_h:
            rows.append(f"{slug}\t{n_j}\t{n_h}")
    out.write_bytes(("# slug\tpseudo_json\tpseudo_page\n" + "\n".join(rows) + "\n").encode("utf-8"))
    n_json = sum(1 for r in rows if r.split("\t")[1] != "0")
    print(f"LISTE articles_a_reparer={len(rows)} pseudo_json={n_json} -> {out}")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=str(rc.PROJECT_ROOT))
    ap.add_argument("--list")
    ap.add_argument("--slugs")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--save")
    ap.add_argument("--json")
    args = ap.parse_args(argv)
    root = Path(args.root)
    if args.list:
        return list_broken(root, Path(args.list))
    if not args.slugs or (args.apply and not args.save):
        ap.error("--slugs requis ; --apply demande --save")
    slugs = [line.split("\t")[0].strip() for line in Path(args.slugs).read_text(encoding="utf-8").splitlines()
             if line.strip() and not line.startswith("#")]
    results, counts = [], {"OK": 0, "ECHEC": 0, "SAIN": 0, "ERREUR": 0}
    for slug in slugs:
        try:
            res = plan(slug, root)
        except (ri.InjectError, FileNotFoundError, ValueError) as exc:
            res = {"slug": slug, "etat": "ERREUR", "fails": [str(exc)]}
        counts[res["etat"]] += 1
        if res["etat"] == "OK" and args.apply:
            save_and_write(res, Path(args.save))
        line = f"{res['etat']} {slug}"
        if res["etat"] in ("OK", "ECHEC"):
            line += f" : pseudo json {res['pseudo_json']} page {res['pseudo_page']} ; mots {res['mots']} ; lecture {res['lecture']}"
        if res["fails"]:
            line += " ; " + " | ".join(res["fails"][:4])
        print(line)
        res.pop("_write", None)
        results.append(res)
    if args.json:
        Path(args.json).write_bytes(json.dumps(results, indent=1, ensure_ascii=False).encode("utf-8"))
    print(f"REPARATION {'APPLIQUEE' if args.apply else 'SIMULEE'} total={len(slugs)} ok={counts['OK']} "
          f"echec={counts['ECHEC']} sain={counts['SAIN']} erreur={counts['ERREUR']}")
    return 1 if counts["ECHEC"] or counts["ERREUR"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
