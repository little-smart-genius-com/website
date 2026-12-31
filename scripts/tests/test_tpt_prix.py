"""Prix lu par le robot TPT (2026-12-19) : jamais un montant de la description."""
import sys
from pathlib import Path

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import update_site_master as robot  # noqa: E402
from prix_lots import LOTS, prix_hors_solde  # noqa: E402
from update_site_master import extract_single_best_price  # noqa: E402


def fiche(prix, description=""):
    return BeautifulSoup(f"<div><p>{description}</p>{prix}</div>", "html.parser").div


def test_bundle_prix_remise_et_non_description():
    html = ('<div data-testid="base-price"><span>$18.00</span></div>'
            '<div data-testid="stacked-price"><div data-testid="stacked-sale-or-discount-price">$12.60</div></div>')
    assert extract_single_best_price(fiche(html, "6 sets at $3.00 each, free preview")) == "$12.60"


def test_prix_simple():
    assert extract_single_best_price(fiche('<div data-testid="stacked-product-price">$3.00</div>', "Save $1.00")) == "$3.00"


def test_gratuit():
    assert extract_single_best_price(fiche('<div data-testid="stacked-product-price">FREE</div>', "worth $3.00")) == "FREE"


def test_mot_free_dans_description_ne_rend_pas_gratuit():
    assert extract_single_best_price(fiche('<div data-testid="stacked-product-price">$3.00</div>', "Free gift inside")) == "$3.00"


# --- 31/12/2026 : le site affichait le prix barre des lots (mega 96,00 $ au lieu de 57,60 $) ---

def bloc(prix, barre=None):
    """Bloc de prix tel que TPT l'ecrit : un element « price » entoure le prix barre PUIS le prix de vente."""
    if not barre:
        return f'<div data-testid="stacked-product-price"><div>{prix}</div><span>Price {prix}</span></div>'
    return ('<div data-testid="stacked-product-price">'
            f'<div data-testid="base-price"><span>{barre}</span><span>Original Price {barre}</span></div>'
            f'<div data-testid="stacked-price"><div data-testid="stacked-sale-or-discount-price">{prix}</div><span>Price {prix}</span></div></div>')


def test_bloc_qui_entoure_le_prix_barre():
    assert extract_single_best_price(fiche(bloc("$57.60", "$96.00"))) == "$57.60"


def test_bloc_sans_element_precis():
    html = '<div data-testid="bundle-price"><div data-testid="base-price">$96.00</div><b>$57.60</b><i>Save $38.40</i></div>'
    assert extract_single_best_price(fiche(html)) == "$57.60"


def test_economie_jamais_prise_pour_un_prix():
    html = '<div data-testid="bundled-discount-price">Save $49.92</div><div data-testid="stacked-price">$46.08</div>'
    assert extract_single_best_price(fiche(html)) == "$46.08"


def boutique(tmp_path, monkeypatch, fiches):
    """Passe une page de boutique entiere dans le vrai scanner, puis dans la correction des prix."""
    lignes = "".join(
        f'<div data-testid="ProductRow"><a href="/Product/{nom.replace(" ", "-")}-{pid}">{nom}</a>'
        f'<img src="https://ecdn.example/thumbitem/{nom.replace(" ", "-")}-{pid}-1/750f-{pid}-1.jpg">{html}</div>'
        for nom, pid, html in fiches)
    page = tmp_path / "page.html"
    page.write_text(f"<html><body>{lignes}</body></html>", encoding="utf-8")
    monkeypatch.setattr(robot, "LOCAL_TEST_FILE", str(page))
    produits, _ = robot.scan_whole_store()
    assert len(produits) == len(fiches)
    journal = robot.corriger_prix(produits)
    return {p["url"].rsplit("-", 1)[-1]: p["price"] for p in produits}, journal


def test_boutique_sans_solde(tmp_path, monkeypatch):
    prix, journal = boutique(tmp_path, monkeypatch, [
        ("Streets Vol 4", "10478133", bloc("$3.00")), ("MEGA Bundle", "18735850", bloc("$57.60", "$96.00")),
        ("FREE Winter Sampler", "19000001", bloc("FREE"))])
    assert prix == {"10478133": "$3.00", "18735850": "$57.60", "19000001": "FREE"}
    assert journal[0].endswith("non")


def test_boutique_en_solde_affiche_le_prix_hors_solde(tmp_path, monkeypatch):
    prix, journal = boutique(tmp_path, monkeypatch, [
        ("Streets Vol 4", "10478133", bloc("$2.40", "$3.00")), ("MEGA Bundle", "18735850", bloc("$46.08", "$96.00")),
        ("Rooms Bundle", "18735767", bloc("$10.08", "$18.00"))])
    assert prix == {"10478133": "$3.00", "18735850": "$57.60", "18735767": "$12.60"}
    assert journal[0].endswith("oui")


def test_page_sans_aucune_remise_les_lots_restent_justes(tmp_path, monkeypatch):
    """Si TPT envoie au robot une page sans remise, tous les lots connus gardent leur prix de vente."""
    prix, _ = boutique(tmp_path, monkeypatch, [(f"Lot {pid}", pid, bloc(f"${total:.2f}")) for pid, (_, total) in LOTS.items()])
    assert prix == {pid: f"${vente:.2f}" for pid, (vente, _) in LOTS.items()}


def test_lot_change_de_prix_sur_tpt():
    assert prix_hors_solde("18735850", "$49.99", "$96.00") == "$49.99"


def test_lot_inconnu_est_signale(tmp_path, monkeypatch):
    prix, journal = boutique(tmp_path, monkeypatch, [("Winter Cliparts Bundle", "19999999", bloc("$9.00", "$15.00"))])
    assert prix == {"19999999": "$9.00"} and "LOT INCONNU" in journal[1]
