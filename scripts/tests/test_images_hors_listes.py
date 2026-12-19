"""Une image redistribuee par le build ne doit jamais tomber dans une liste, un tableau ou une citation (defaut vu le 19/12/2026)."""
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from build_articles import redistribute_images as redistribuer  # noqa: E402

MOTS = " ".join(["word"] * 30)
FIG = '<figure class="my-8"><img src="../images/{}.webp" alt="x"></figure>'


def corps(ouvre, ligne, ferme, n=12):
    return "\n".join([f"<p>{MOTS}</p>", FIG.format("a"), ouvre] + [ligne.format(MOTS)] * n + [ferme, f"<p>{MOTS}</p>", FIG.format("b"), f"<p>{MOTS}</p>"])


def dedans(html, balise):
    return [b for b in re.findall(rf"<{balise}\b.*?</{balise}>", html, re.S) if "<img" in b]


def test_image_jamais_dans_un_conteneur():
    for balise, ligne in (("ul", "<li>{}</li>"), ("ol", "<li>{}</li>"), ("table", "<tr><td>{}</td></tr>"), ("blockquote", "<p>{}</p>"), ("div", "<p>{}</p>")):
        html = redistribuer(corps(f"<{balise}>", ligne, f"</{balise}>"))
        corps_seul = html.replace('<div style="margin: 2.5rem 0;">', "<span>").replace("</figure></div>", "</figure></span>")
        assert not dedans(corps_seul, balise), balise
        assert html.count("<img") == 2, balise


def test_hors_liste_rien_ne_change():
    html = redistribuer(corps("<h2>Title</h2>", "<p>{}</p>", "<p>End</p>"))
    assert html.count('<div style="margin: 2.5rem 0;">') == 2
    assert html.index("a.webp") < html.index("b.webp") < html.rindex("<p>")


def test_balise_jamais_fermee_garde_les_images():
    html = redistribuer(corps("<ul>", "<li>{}</li>", ""))
    assert html.count("<img") == 2
    assert not re.search(r"</figure></div>\s*<div style=\"margin: 2.5rem 0;\">", html), "images empilees"
