"""Prix lu par le robot TPT (2026-12-19) : jamais un montant de la description."""
import sys
from pathlib import Path

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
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
