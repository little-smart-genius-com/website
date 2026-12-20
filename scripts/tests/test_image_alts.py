"""Un texte alternatif ne doit jamais citer une marque ni une consigne d'image (constat du 19/12/2026)."""
import json
import re

import build_articles
import image_alts

SALE = "a-pristine-3d-cgi-animated-render-in-the-modern-pixardisney-style-featuring-small-hands - crafts for kids"
CARTE = {"a-img1.webp": "Two hands folding a sheet of paper"}


def test_remplace_seulement_les_consignes():
    page = f"<p>x</p><img src='../images/a-img1.webp' alt='{SALE}' width='1200'><img src=\"b.webp\" alt=\"Two kids drawing\">"
    net = image_alts.clean_alts(page, "Crafts", CARTE)
    assert net == page.replace(SALE, CARTE["a-img1.webp"])
    assert image_alts.clean_alts(net, "Crafts", CARTE) == net


def test_repli_sur_le_titre_et_echappement():
    net = image_alts.clean_alts(f"<img src='z.webp' alt='{SALE}'>", "Kids' \"Best\" Crafts", {})
    assert net == "<img src='z.webp' alt='Kids&#x27; &quot;Best&quot; Crafts'>"


def test_commentaire_de_consigne_retire():
    assert image_alts.clean_alts(f"<p>a</p>\n[(IMAGE_1)]\n<!--IMAGE: {SALE}-->\n<p>b</p>", "", {}) == "<p>a</p>\n\n<p>b</p>"
    assert image_alts.clean_alts("<!-- CTA SECTION -->", "", {}) == "<!-- CTA SECTION -->"


def test_balise_abimee():
    page = "<img src='../images/a-img1.webp' alt='a-high-fidelity-3d'animated-cgi-render-in-the-modernpixardisney-nature - word search'>"
    net = image_alts.clean_alts(page, "Crafts", CARTE)
    assert net == f"<img src='../images/a-img1.webp' alt='{CARTE['a-img1.webp']} - word search'>"


def test_generateur_ne_remet_pas_la_consigne(monkeypatch):
    monkeypatch.setattr(image_alts, "load_map", lambda: CARTE)
    for q in ("'", '"'):
        net = build_articles.fix_image_paths(f"<img src={q}../images/a-img1.webp{q} alt={q}{SALE}{q}>", "Crafts")
        assert CARTE["a-img1.webp"] in net and not image_alts.BRAND.search(net), q


def test_carte_publiee_propre():
    carte = json.loads(image_alts.MAP_FILE.read_text(encoding="utf-8"))
    assert len(carte) >= 2046
    for nom, texte in carte.items():
        assert 20 <= len(texte) <= 150, (nom, texte)
        assert not image_alts.is_prompt(texte) and not re.search(r"[<>\"&]", texte), (nom, texte)


def test_aucune_marque_dans_les_pages_ni_les_sources():
    assert image_alts.main([]) == 0
