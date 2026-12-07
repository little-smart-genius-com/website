"""SEO A2 : one TPT product per article family (scripts/_post_process.py)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import _post_process as pp

SPOT = {"title": "Spot the Difference | Picture Puzzle | Animals Vol.1", "category": "Spot the Difference (Photorealistic)",
        "url": "https://www.teacherspayteachers.com/Product/Spot-Animals-Vol1-10436437", "price": "$3.00", "rating": "5", "reviews": "4"}
WS = {"title": "Thanksgiving Word Search Adventure | Vol.1", "category": "Word Search Activity Worksheet",
      "url": "https://www.teacherspayteachers.com/Product/Thanksgiving-Word-Search-Vol1-10511265", "price": "$2.00", "rating": "New", "reviews": ""}


def test_title_names_the_family_before_the_category():
    assert pp.tpt_family_key("Telling Time Worksheets for Kids", "telling-time-worksheets", "Problem Solving") == "telling_time"
    assert pp.tpt_family_key("Best Free DIY Multiplication Worksheets", "", "Coloring Book") == "multiplication"
    assert pp.tpt_family_key("Benefits of Puzzles for Child Brain Development", "", "Critical Thinking") == "logic"


def test_sub_rules_and_word_boundaries():
    assert pp.tpt_family_key("Thanksgiving Word Search for Kids") == "word_search_thanksgiving"
    assert pp.tpt_family_key("Christmas Word Search Fun") == "word_search_christmas"
    assert pp.tpt_family_key("Word Search Tips") == "word_search"
    assert pp.tpt_family_key("Kakuro for Kids") == "kakuro"
    assert pp.tpt_family_key("Printable Mazes for Kids") == "mazes"
    assert pp.tpt_family_key("Amazement at the Zoo") == ""
    assert pp.tpt_family_key("Unlock Your Child's Imagination: Free Creative Pack") == "sampler"
    assert pp.tpt_family_key("Backpacking with Children") == ""


def test_every_rule_key_has_a_product():
    keys = {key for _pattern, subs in pp.TPT_FAMILY_RULES for _sub, key in subs}
    assert keys - {"spot"} <= set(pp.TPT_FAMILY_PRODUCTS)
    for product in pp.TPT_FAMILY_PRODUCTS.values():
        assert pp._tpt_id(product["url"])


def test_product_of_the_family_never_an_unrelated_one():
    products = [SPOT, WS]
    assert pp.find_matching_tpt_product("Coloring Book", "Coloring Pages for Kids", products)["url"].endswith("-18667079")
    assert pp.find_matching_tpt_product("", "Thanksgiving Word Search", products) is WS  # listed by the scraper : live data
    assert pp.find_matching_tpt_product("Visual Skills", "Shadow Matching for 6-Year-Olds", products) is SPOT
    assert pp.find_matching_tpt_product("Education", "Motivating Reward Charts for Kids", products).get("store")
    assert pp.find_matching_tpt_product("", "Spot the Difference Fun", [WS]).get("store")


def test_cards():
    card = pp.generate_tpt_product_html(pp.tpt_store_card())
    assert card.count("<a href=") == 1 and pp.TPT_STORE_URL in card and "TPT PRODUCT RECOMMENDATION" in card
    card = pp.generate_tpt_product_html(pp.TPT_FAMILY_PRODUCTS["sampler"])
    assert "FREE" in card and card.count("<a href=") == 2 and "-18669713" in card
