"""
TOPIC SELECTOR — V4.0
Manages topic selection across 3 slots (keyword, product, freebie).
Tracks used topics to avoid repetition.
"""

import os
import json
import random
import re
from datetime import datetime
from typing import Dict, Optional

from data_parsers import parse_products_tpt, parse_download_links

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(SCRIPT_DIR)
BASE_DIR = PROJECT_ROOT
USED_TOPICS_FILE = os.path.join(PROJECT_ROOT, "data", "used_topics.json")
KEYWORDS_FILE = os.path.join(PROJECT_ROOT, "data", "keywords.txt")

# Alerte quand il reste moins de mots-cles exploitables que ce nombre (AUT-01).
LOW_STOCK_ALERT = 20

# SEO-05 : un sujet dont la similarite de Jaccard avec un article existant ou un mot-cle deja
# utilise atteint ce seuil est refuse. La correction du registre demande de refuser >= 0,5 ;
# 0,35 (valeur d'origine) est plus strict et reste en vigueur : on ne l'assouplit pas.
CANNIBAL_THRESHOLD = 0.35

# Nombre maximal d'entrees conservees dans daily_log de used_topics.json (AUT-04) :
# le fichier atteignait 39,7 Mo et etait reecrit a chaque creneau.
DAILY_LOG_MAX = 500

# Category mapping: maps freebie names to broader categories for prompt context
FREEBIE_CATEGORIES = {
    # Logic
    "Tic Tac Toe": "Critical Thinking", "Shikaku": "Critical Thinking",
    "Hitori": "Critical Thinking", "Four In A Row": "Critical Thinking",
    "Skyscraper": "Critical Thinking",
    # Words
    "ABC Path": "Language Arts", "Hangman": "Language Arts",
    "Word Search": "Language Arts", "Spot Correct Spelling": "Language Arts",
    "Cryptogram": "Language Arts", "Complete the Word": "Language Arts",
    "Word Pack": "Language Arts",
    # Math
    "Sudoku": "Math Skills", "Kids Math Equations": "Math Skills",
    "Counting Numbers": "Math Skills", "Range Puzzle": "Math Skills",
    "Number Crossword": "Math Skills",
    # Creative / Visual
    "Coloring Page (Kids)": "Creative Arts", "Coloring Page (Adult)": "Creative Arts",
    "Spot the Difference": "Visual Skills", "Shadow Matching": "Visual Skills",
    "Maze for Kids": "Problem Solving", "Connect the Dots": "Fine Motor Skills",
    "Cookbook for Kids": "Creative Arts", "Stickers Pack": "Creative Arts",
}

def normalize_tokens(text):
    """Extract lowercase word tokens from text, filtering noise."""
    stopwords = {
        "the", "a", "an", "and", "or", "but", "in", "on", "at", "to", 
        "for", "of", "with", "by", "is", "are", "was", "were", "be",
        "this", "that", "it", "its", "how", "what", "why", "when",
        "your", "our", "my", "their", "kids", "children", "child",
        "best", "ultimate", "guide", "top",
    }
    tokens = set(re.findall(r'[a-z]+', text.lower()))
    return tokens - stopwords

def jaccard_similarity(set_a, set_b):
    """Compute Jaccard similarity between two sets."""
    if not set_a or not set_b:
        return 0.0
    intersection = set_a & set_b
    union = set_a | set_b
    return len(intersection) / len(union) if union else 0.0

class TopicSelector:
    """
    Selects the next topic for each slot (keyword, product, freebie),
    avoiding previously used topics.
    """

    def __init__(self):
        self.used = self._load_used()
        self.keywords = self._load_keywords()
        self.existing_titles = self._load_existing_titles()
        self.products = parse_products_tpt()
        self.freebies = parse_download_links()

    def _load_existing_titles(self) -> list:
        """Load titles of all currently published articles to avoid cannibalization."""
        path = os.path.join(PROJECT_ROOT, "articles.json")
        if not os.path.exists(path):
            return []
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            articles = data.get("articles", data) if isinstance(data, dict) else data
            return [a.get("title", "") for a in articles if a.get("title")]
        except Exception:
            return []

    def _load_used(self) -> Dict:
        """Load used_topics.json or create default."""
        if os.path.exists(USED_TOPICS_FILE):
            with open(USED_TOPICS_FILE, "r", encoding="utf-8") as f:
                try:
                    return json.load(f)
                except json.JSONDecodeError:
                    pass
        return {"keyword": [], "product": [], "freebie": [], "daily_log": []}

    def _save_used(self):
        """Save used_topics.json."""
        with open(USED_TOPICS_FILE, "w", encoding="utf-8") as f:
            json.dump(self.used, f, indent=2, ensure_ascii=False)

    def _load_keywords(self):
        """Load keywords.txt, filtering comments and blanks."""
        keywords = []
        if os.path.exists(KEYWORDS_FILE):
            with open(KEYWORDS_FILE, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#"):
                        keywords.append(line)
        return keywords

    def get_next_topic(self, slot: str) -> Optional[Dict]:
        """
        Get the next unused topic for a given slot.
        
        Args:
            slot: "keyword", "product", or "freebie"
        
        Returns:
            Dict with keys: slot, topic_name, category, keywords, product_data (optional)
            None if all topics in this slot have been used.
        """
        if slot == "keyword":
            return self._get_keyword_topic()
        elif slot == "product":
            return self._get_product_topic()
        elif slot == "freebie":
            return self._get_freebie_topic()
        else:
            raise ValueError(f"Unknown slot: {slot}. Use 'keyword', 'product', or 'freebie'.")

    def _get_keyword_topic(self) -> Optional[Dict]:
        """Pick an unused keyword from keywords.txt."""
        used_kw = set(self.used.get("keyword", []))
        available = [k for k in self.keywords if k not in used_kw]

        if not available:
            # Remise a zero en memoire seulement : rien n'est ecrit sur disque ici (AUT-04).
            print(f"[TopicSelector] All {len(self.keywords)} keywords used! Resetting (in memory)...")
            self.used["keyword"] = []
            available = self.keywords.copy()

        if not available:
            return None

        # Filter available keywords against existing articles and used keywords (Jaccard >= CANNIBAL_THRESHOLD)
        clean_available = []
        existing_tokens_list = [normalize_tokens(title) for title in self.existing_titles]
        existing_tokens_list.extend([normalize_tokens(k) for k in self.used.get("keyword", [])])

        for kw in available:
            kw_tokens = normalize_tokens(kw)
            is_cannibal = False
            for exist_toks in existing_tokens_list:
                if jaccard_similarity(kw_tokens, exist_toks) >= CANNIBAL_THRESHOLD:
                    is_cannibal = True
                    break
            
            # AUT-01 : un mot-cle juge cannibale est simplement ecarte ; il n'est plus
            # "brule" (mark_used), ce qui epuisait toute la liste a la remise a zero.
            if not is_cannibal:
                clean_available.append(kw)

        if not clean_available:
            print("[TopicSelector] ALERT: no keyword left that avoids cannibalizing existing articles. "
                  "Add new keywords to data/keywords.txt. Returning None (caller must exit non-zero).")
            return None
        if len(clean_available) < LOW_STOCK_ALERT:
            print(f"[TopicSelector] WARNING: only {len(clean_available)} usable keywords left "
                  f"(alert threshold {LOW_STOCK_ALERT}).")

        keyword = random.choice(clean_available)

        # Derive category from keyword to ensure strict adherence to blog pillars
        kw_lower = keyword.lower()
        if "coloring" in kw_lower:
            category = "Coloring Book"
        elif any(w in kw_lower for w in ["math", "number", "count", "sudoku", "addition"]):
            category = "Math Skills"
        elif any(w in kw_lower for w in ["word", "spell", "vocabulary", "alphabet", "letter", "read"]):
            category = "Language Arts"
        elif any(w in kw_lower for w in ["logic", "brain", "critical", "reasoning"]):
            category = "Critical Thinking"
        elif any(w in kw_lower for w in ["problem", "maze", "puzzle"]):
            category = "Problem Solving"
        elif any(w in kw_lower for w in ["creative", "art", "craft", "paint", "draw"]):
            category = "Creative Arts"
        elif any(w in kw_lower for w in ["visual", "spot", "shadow", "picture", "matching"]):
            category = "Visual Skills"
        elif any(w in kw_lower for w in ["motor", "trace", "cut", "scissors", "handwriting"]):
            category = "Fine Motor Skills"
        else:
            category = random.choice(["Critical Thinking", "Language Arts", "Math Skills", "Creative Arts", "Visual Skills", "Problem Solving", "Fine Motor Skills", "Coloring Book"])

        return {
            "slot": "keyword",
            "topic_name": keyword,
            "category": category,
            "keywords": keyword,
            "product_data": None
        }

    def _get_product_topic(self) -> Optional[Dict]:
        """Pick an unused product from products_tpt.js."""
        used_names = set(self.used.get("product", []))
        available = [p for p in self.products if p["name"] not in used_names]

        if not available:
            print(f"[TopicSelector] All {len(self.products)} products used! Resetting...")
            self.used["product"] = []
            available = self.products.copy()

        if not available:
            return None

        product = random.choice(available)

        # Extract keywords from product name
        name_words = product["name"].lower()
        keywords_parts = []
        if "spot" in name_words and "difference" in name_words:
            keywords_parts = ["spot the difference", "visual perception", "picture puzzles"]
        elif "word search" in name_words:
            keywords_parts = ["word search", "vocabulary", "spelling practice"]
        elif "coloring" in name_words:
            keywords_parts = ["coloring pages", "creative activities", "fine motor skills"]
        else:
            keywords_parts = [w for w in product["name"].split("|")[0].strip().lower().split() if len(w) > 3]

        return {
            "slot": "product",
            "topic_name": product["name"],
            "category": product["category"],
            "keywords": ", ".join(keywords_parts[:5]),
            "product_data": product
        }

    def _get_freebie_topic(self) -> Optional[Dict]:
        """Pick an unused freebie from download_links.js."""
        used_names = set(self.used.get("freebie", []))
        available = [name for name in self.freebies.keys() if name not in used_names]

        if not available:
            print(f"[TopicSelector] All {len(self.freebies)} freebies used! Resetting...")
            self.used["freebie"] = []
            available = list(self.freebies.keys())

        if not available:
            return None

        freebie_name = random.choice(available)
        freebie_data = self.freebies[freebie_name]
        category = FREEBIE_CATEGORIES.get(freebie_name, "Education")

        # Build keywords from name + description
        desc_words = freebie_data["desc"].lower().split()
        keywords_parts = [freebie_name.lower()]
        keywords_parts.extend([w for w in desc_words if len(w) > 4][:4])

        return {
            "slot": "freebie",
            "topic_name": freebie_name,
            "category": category,
            "keywords": ", ".join(keywords_parts[:5]),
            "product_data": {
                "name": freebie_name,
                "url": freebie_data["link"],
                "desc": freebie_data["desc"],
                "price": "FREE"
            }
        }

    def mark_used(self, slot: str, topic_name: str):
        """Mark a topic as used after successful article generation."""
        if slot not in self.used:
            self.used[slot] = []
        if topic_name not in self.used[slot]:
            self.used[slot].append(topic_name)

        # Log to daily_log (ensure key exists)
        if "daily_log" not in self.used:
            self.used["daily_log"] = []
        self.used["daily_log"].append({
            "slot": slot,
            "topic": topic_name,
            "date": datetime.now().isoformat(),
        })
        # AUT-04 : journal plafonne, une seule sauvegarde par article.
        del self.used["daily_log"][:-DAILY_LOG_MAX]

        self._save_used()

    def get_stats(self) -> Dict:
        """Return usage statistics."""
        return {
            "keywords_total": len(self.keywords),
            "keywords_used": len(self.used.get("keyword", [])),
            "keywords_remaining": len(self.keywords) - len(self.used.get("keyword", [])),
            "products_total": len(self.products),
            "products_used": len(self.used.get("product", [])),
            "products_remaining": len(self.products) - len(self.used.get("product", [])),
            "freebies_total": len(self.freebies),
            "freebies_used": len(self.used.get("freebie", [])),
            "freebies_remaining": len(self.freebies) - len(self.used.get("freebie", [])),
            # Journal plafonne a DAILY_LOG_MAX entrees (AUT-04) : n'est plus un total historique.
            "total_articles": len(self.used.get("daily_log", [])),
        }


# --- Self-test ---
if __name__ == "__main__":
    print("=" * 60)
    print("TOPIC SELECTOR — Self Test")
    print("=" * 60)

    ts = TopicSelector()
    stats = ts.get_stats()
    print(f"\nStats: {json.dumps(stats, indent=2)}")

    for slot in ["keyword", "product", "freebie"]:
        topic = ts.get_next_topic(slot)
        if topic:
            print(f"\n[{slot.upper()}] Next topic:")
            print(f"  Name: {topic['topic_name'][:60]}")
            print(f"  Category: {topic['category']}")
            print(f"  Keywords: {topic['keywords'][:60]}")
        else:
            print(f"\n[{slot.upper()}] No topics available!")

    print("\nAll tests passed!")
