"""Prix hors solde des produits TPT, commun au robot (update_site_master.py) et a la refonte (extraire.py).

31/12/2026 : depuis le 21/12 le site affichait le prix barre des lots (mega 96,00 $ au lieu de 57,60 $).
Regle : on affiche le prix hors solde, jamais le prix barre d'un lot ni un prix de solde
(le robot passe tous les deux jours : un prix de solde resterait affiche apres la fin de la solde).
"""

# id TPT : (prix de vente du lot, somme barree). Releve sur chaque fiche TPT le 31/12/2026 :
# prix de la fiche / 0,80 (solde de 20 %, fiche simple a 2,40 $ pour 3,00 $).
LOTS = {
    "18735850": (57.60, 96.00),   # Spot, MEGA Bundle, 32 volumes
    "18735728": (14.70, 21.00),   # Spot, Streets
    "18735767": (12.60, 18.00),   # Spot, Rooms
    "14654622": (12.60, 18.00),   # Spot, Animals
    "18735792": (8.40, 12.00),    # Spot, Buildings
    "18735822": (16.80, 24.00),   # Spot, School Classroom
    "18669799": (31.50, 45.00),   # Winter Break Packet
    "10534022": (12.00, 20.00),   # Thanksgiving Word Search, 10 volumes
}


def montant(texte):
    """"$57.60" -> 57.6 ; None pour "FREE", "$?.??" ou un texte vide."""
    try:
        return float(str(texte).replace("$", "").replace(",", ""))
    except ValueError:
        return None


def prix_hors_solde(pid, lu, barre=None, solde=False):
    """Prix a afficher. lu : prix lu sur la boutique ; barre : prix barre lu sur la meme fiche ;
    solde : une solde de boutique est en cours (des produits simples ont un prix barre)."""
    prix, somme = montant(lu), montant(barre)
    if prix is None:
        return lu
    if pid in LOTS:
        vente, total = LOTS[pid]
        # total lu, ou solde en cours : prix connu. Sinon le prix lu fait foi (le lot a change de prix sur TPT).
        return f"${vente:.2f}" if solde or prix >= total else lu
    return barre if solde and somme and somme > prix else lu


def corriger(produits):
    """Corrige sur place "price" de chaque produit (cles : name, url, price, price_base) ; rend les lignes a journaliser."""
    est_lot = lambda p, pid: pid in LOTS or "bundle" in p["name"].lower()
    avec_id = [(p, p["url"].split("?")[0].rsplit("-", 1)[-1]) for p in produits]
    solde = any(p.get("price_base") for p, pid in avec_id if not est_lot(p, pid))
    journal = [f"solde de boutique en cours : {'oui' if solde else 'non'}"]
    for p, pid in avec_id:
        lu, base = p["price"], p.get("price_base")
        lot = est_lot(p, pid)
        if not lot or pid in LOTS:
            p["price"] = prix_hors_solde(pid, lu, base, solde)
        if lot:
            alerte = "" if pid in LOTS else " | LOT INCONNU : verifier le prix et l'ajouter a scripts/prix_lots.py"
            journal.append(f"lot {pid} : lu {lu}, barre {base or '-'}, affiche {p['price']}{alerte}")
    return journal
