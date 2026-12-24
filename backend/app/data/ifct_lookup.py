"""
IFCT 2017 local nutrient lookup.

542 foods from India's official food composition tables, embedded as JSON.
Values are per 100g. Fuzzy matching on English names + local/regional names.
"""

import json
import logging
import os
import re
from difflib import SequenceMatcher
from pathlib import Path

logger = logging.getLogger(__name__)

# ---- load once at import ----
_DATA_PATH = Path(__file__).parent / "ifct_foods.json"
_FOODS: dict[str, dict] = {}
_NAME_INDEX: dict[str, str] = {}  # lowercase alias -> code


def _build_index():
    """Build a name->code lookup from English names and local language names."""
    global _FOODS, _NAME_INDEX

    with open(_DATA_PATH) as f:
        _FOODS = json.load(f)

    for code, entry in _FOODS.items():
        # Index by English name
        _NAME_INDEX[entry["name"].lower()] = code

        # Also index short forms: "Rice, raw, milled" -> "rice"
        base = entry["name"].split(",")[0].strip().lower()
        if base not in _NAME_INDEX:
            _NAME_INDEX[base] = code

        # Index local names (semicolon-separated: "H. Chawal; Tam. Arisi; Tel. Biyyam")
        local = entry.get("local_names", "")
        if local:
            for chunk in local.split(";"):
                chunk = chunk.strip()
                # Drop the language prefix ("H. ", "Tel. ", "Kan. ")
                parts = chunk.split(".", 1)
                if len(parts) == 2:
                    name = parts[1].strip().lower()
                else:
                    name = chunk.lower()
                if name and len(name) > 1 and name not in _NAME_INDEX:
                    _NAME_INDEX[name] = code


# Common dish -> raw ingredient mappings
# IFCT has raw ingredients, not cooked dishes. This maps common dishes to their primary ingredient.
_DISH_MAP: dict[str, tuple[str, float]] = {
    # (ifct name fragment, nutrient multiplier vs raw)
    # Cooked rice retains ~130 kcal/100g vs 360 raw -> ~0.36 factor
    "rice": ("rice, raw, milled", 0.36),
    "steamed rice": ("rice, raw, milled", 0.36),
    "cooked rice": ("rice, raw, milled", 0.36),
    "white rice": ("rice, raw, milled", 0.36),
    "jeera rice": ("rice, raw, milled", 0.38),
    "plain rice": ("rice, raw, milled", 0.36),
    "brown rice": ("rice, raw, brown", 0.37),
    # Rotis/chapati
    "roti": ("wheat flour, atta", 0.75),
    "chapati": ("wheat flour, atta", 0.75),
    "phulka": ("wheat flour, atta", 0.70),
    "paratha": ("wheat flour, atta", 0.95),
    "naan": ("wheat flour, refined", 0.80),
    # Dals (cooked dal ~ 1/3 raw nutrient density due to water)
    "dal": ("bengal gram dal", 0.33),
    "dal tadka": ("red gram dal", 0.35),
    "dal fry": ("red gram dal", 0.35),
    "moong dal": ("green gram dal", 0.33),
    "masoor dal": ("lentil dal", 0.33),
    "chana dal": ("bengal gram dal", 0.33),
    "toor dal": ("red gram dal", 0.33),
    "arhar dal": ("red gram dal", 0.33),
    "sambar": ("red gram dal", 0.25),
    "rasam": ("red gram dal", 0.10),
    # Poha/flattened rice
    "poha": ("rice, flakes", 0.45),
    "flattened rice": ("rice, flakes", 0.45),
    "beaten rice": ("rice, flakes", 0.45),
    # Upma
    "upma": ("semolina", 0.40),
    "rava upma": ("semolina", 0.40),
    # Idli/dosa
    "idli": ("rice, raw, milled", 0.35),
    "dosa": ("rice, raw, milled", 0.45),
    "masala dosa": ("rice, raw, milled", 0.50),
    "uttapam": ("rice, raw, milled", 0.50),
    # Egg basics (single ingredient, factor approach works)
    "boiled egg": ("hen egg, whole", 0.95),
    "omelette": ("hen egg, whole", 0.90),
    # Snacks
    "samosa": ("wheat flour, refined", 0.90),
    "pakora": ("bengal gram flour", 0.85),
    "vada": ("black gram dal", 0.70),
    "medu vada": ("black gram dal", 0.70),
    "bhaji": ("bengal gram flour", 0.80),
    "puri": ("wheat flour, whole", 1.10),
    "bhature": ("wheat flour, refined", 1.10),
    # Beverages
    "chai": ("milk, whole, cow", 0.20),
    "tea": ("milk, whole, cow", 0.15),
    "coffee": ("milk, whole, cow", 0.15),
    "lassi": ("curd", 0.50),
    "buttermilk": ("curd", 0.25),
    # Sweets
    "gulab jamun": ("milk, whole, cow", 1.50),
    "rasgulla": ("paneer", 0.80),
    "kheer": ("milk, whole, cow", 0.60),
    "halwa": ("semolina", 0.90),
    # Biryani
    "biryani": ("rice, raw, milled", 0.55),
    "veg biryani": ("rice, raw, milled", 0.50),
    "mutton biryani": ("rice, raw, milled", 0.60),
    # Misc
    "curd": ("milk, whole, cow", 0.90),
    "yogurt": ("milk, whole, cow", 0.90),
    "dahi": ("milk, whole, cow", 0.90),
    "raita": ("milk, whole, cow", 0.55),
    "pickle": ("mango, raw", 0.30),
    "papad": ("black gram dal", 0.80),
    "salad": ("cucumber", 0.90),
    "milk": ("milk, whole, cow", 1.0),
    "paneer": ("paneer", 1.0),
    "ghee": ("ghee", 1.0),
}

# Supplementary nutrients for items IFCT doesn't cover (per 100g)
_SUPPLEMENTARY: dict[str, dict] = {
    "curd": {"kcal": 60, "protein": 3.1, "carbs": 4.7, "fat": 3.3, "fibre": 0},
    "yogurt": {"kcal": 60, "protein": 3.1, "carbs": 4.7, "fat": 3.3, "fibre": 0},
    "dahi": {"kcal": 60, "protein": 3.1, "carbs": 4.7, "fat": 3.3, "fibre": 0},
    "buttermilk": {"kcal": 25, "protein": 1.5, "carbs": 3.0, "fat": 0.7, "fibre": 0},
    "lassi": {"kcal": 75, "protein": 2.5, "carbs": 12.0, "fat": 1.5, "fibre": 0},
    "raita": {"kcal": 45, "protein": 2.0, "carbs": 4.0, "fat": 2.0, "fibre": 0.3},
    "khichdi": {"kcal": 105, "protein": 3.5, "carbs": 17.0, "fat": 2.5, "fibre": 1.0},
    "pongal": {"kcal": 115, "protein": 3.0, "carbs": 16.0, "fat": 4.0, "fibre": 0.5},
    "pesarattu": {"kcal": 110, "protein": 5.0, "carbs": 14.0, "fat": 3.5, "fibre": 1.5},
    "pulihora": {"kcal": 160, "protein": 2.5, "carbs": 28.0, "fat": 4.5, "fibre": 0.8},
    "biryani": {"kcal": 180, "protein": 8.0, "carbs": 25.0, "fat": 5.5, "fibre": 0.5},
    "chicken biryani": {"kcal": 200, "protein": 12.0, "carbs": 24.0, "fat": 6.0, "fibre": 0.5},
    "gulab jamun": {"kcal": 325, "protein": 3.5, "carbs": 55.0, "fat": 11.0, "fibre": 0},
    "jalebi": {"kcal": 350, "protein": 2.0, "carbs": 60.0, "fat": 12.0, "fibre": 0},
    "laddu": {"kcal": 400, "protein": 6.0, "carbs": 50.0, "fat": 20.0, "fibre": 2.0},
    "halwa": {"kcal": 250, "protein": 3.0, "carbs": 35.0, "fat": 12.0, "fibre": 0.5},
    "payasam": {"kcal": 130, "protein": 3.0, "carbs": 22.0, "fat": 3.5, "fibre": 0.3},
    "kheer": {"kcal": 130, "protein": 3.0, "carbs": 22.0, "fat": 3.5, "fibre": 0.3},
    "puri": {"kcal": 310, "protein": 6.5, "carbs": 40.0, "fat": 14.0, "fibre": 2.0},
    "bhature": {"kcal": 320, "protein": 6.0, "carbs": 42.0, "fat": 15.0, "fibre": 1.5},
    "samosa": {"kcal": 260, "protein": 5.0, "carbs": 30.0, "fat": 14.0, "fibre": 2.0},
    "pakora": {"kcal": 240, "protein": 6.0, "carbs": 22.0, "fat": 15.0, "fibre": 2.0},
    "maggi": {"kcal": 140, "protein": 3.5, "carbs": 20.0, "fat": 5.0, "fibre": 1.0},
    "bread": {"kcal": 265, "protein": 9.0, "carbs": 49.0, "fat": 3.2, "fibre": 2.7},
    "toast": {"kcal": 290, "protein": 9.5, "carbs": 52.0, "fat": 4.0, "fibre": 2.5},
    "oats": {"kcal": 110, "protein": 4.0, "carbs": 18.0, "fat": 2.0, "fibre": 2.5},
    "cornflakes": {"kcal": 360, "protein": 7.0, "carbs": 84.0, "fat": 0.4, "fibre": 3.3},
    "protein shake": {"kcal": 120, "protein": 24.0, "carbs": 5.0, "fat": 1.5, "fibre": 0.5},
    "whey protein": {"kcal": 120, "protein": 24.0, "carbs": 5.0, "fat": 1.5, "fibre": 0.5},
    "upma": {"kcal": 130, "protein": 3.5, "carbs": 20.0, "fat": 4.0, "fibre": 1.5},
    "rava upma": {"kcal": 130, "protein": 3.5, "carbs": 20.0, "fat": 4.0, "fibre": 1.5},
    "uttapam": {"kcal": 160, "protein": 4.0, "carbs": 24.0, "fat": 5.0, "fibre": 1.0},
    "appam": {"kcal": 120, "protein": 2.5, "carbs": 22.0, "fat": 2.0, "fibre": 0.5},
    "puttu": {"kcal": 150, "protein": 3.0, "carbs": 28.0, "fat": 3.0, "fibre": 1.5},
    "paratha": {"kcal": 260, "protein": 6.0, "carbs": 36.0, "fat": 10.0, "fibre": 2.5},
    "aloo paratha": {"kcal": 220, "protein": 5.0, "carbs": 30.0, "fat": 9.0, "fibre": 2.0},
    "naan": {"kcal": 260, "protein": 7.5, "carbs": 45.0, "fat": 5.0, "fibre": 2.0},
    "kulcha": {"kcal": 270, "protein": 7.0, "carbs": 46.0, "fat": 6.0, "fibre": 1.5},
    "chole": {"kcal": 160, "protein": 8.0, "carbs": 22.0, "fat": 5.0, "fibre": 5.0},
    "chole bhature": {"kcal": 240, "protein": 7.0, "carbs": 32.0, "fat": 10.0, "fibre": 3.0},
    "mutton curry": {"kcal": 180, "protein": 15.0, "carbs": 5.0, "fat": 11.0, "fibre": 0.5},
    "mutton biryani": {"kcal": 200, "protein": 12.0, "carbs": 24.0, "fat": 7.0, "fibre": 0.5},
    "hyderabadi biryani": {"kcal": 200, "protein": 12.0, "carbs": 24.0, "fat": 7.0, "fibre": 0.5},
    "fish curry": {"kcal": 120, "protein": 14.0, "carbs": 4.0, "fat": 5.0, "fibre": 0.5},
    "fish fry": {"kcal": 200, "protein": 16.0, "carbs": 10.0, "fat": 11.0, "fibre": 0.5},
    "prawn curry": {"kcal": 110, "protein": 15.0, "carbs": 4.0, "fat": 4.0, "fibre": 0.5},
    "butter chicken": {"kcal": 175, "protein": 14.0, "carbs": 6.0, "fat": 11.0, "fibre": 0.5},
    "tandoori chicken": {"kcal": 150, "protein": 20.0, "carbs": 3.0, "fat": 6.0, "fibre": 0.3},
    "chicken tikka": {"kcal": 155, "protein": 22.0, "carbs": 3.0, "fat": 6.0, "fibre": 0.3},
    "dal fry": {"kcal": 100, "protein": 5.0, "carbs": 14.0, "fat": 3.0, "fibre": 2.5},
    "dal makhani": {"kcal": 130, "protein": 6.0, "carbs": 15.0, "fat": 5.0, "fibre": 3.0},
    "palak paneer": {"kcal": 160, "protein": 8.0, "carbs": 6.0, "fat": 12.0, "fibre": 2.0},
    "paneer tikka": {"kcal": 200, "protein": 14.0, "carbs": 5.0, "fat": 14.0, "fibre": 1.0},
    "aloo gobi": {"kcal": 100, "protein": 2.5, "carbs": 12.0, "fat": 5.0, "fibre": 2.5},
    "baingan bharta": {"kcal": 90, "protein": 2.0, "carbs": 8.0, "fat": 6.0, "fibre": 3.0},
    "kadai paneer": {"kcal": 180, "protein": 10.0, "carbs": 6.0, "fat": 13.0, "fibre": 1.5},
    "mixed veg curry": {"kcal": 80, "protein": 2.5, "carbs": 10.0, "fat": 3.5, "fibre": 2.5},
    "pav bhaji": {"kcal": 200, "protein": 5.0, "carbs": 28.0, "fat": 8.0, "fibre": 3.0},
    "misal pav": {"kcal": 180, "protein": 7.0, "carbs": 24.0, "fat": 6.0, "fibre": 4.0},
    "chai": {"kcal": 45, "protein": 1.5, "carbs": 6.0, "fat": 1.5, "fibre": 0},
    "tea": {"kcal": 45, "protein": 1.5, "carbs": 6.0, "fat": 1.5, "fibre": 0},
    "coffee": {"kcal": 50, "protein": 1.5, "carbs": 6.0, "fat": 2.0, "fibre": 0},
    "filter coffee": {"kcal": 50, "protein": 1.5, "carbs": 6.0, "fat": 2.0, "fibre": 0},
    "coconut water": {"kcal": 19, "protein": 0.7, "carbs": 3.7, "fat": 0.2, "fibre": 1.1},
    "sugarcane juice": {"kcal": 73, "protein": 0.3, "carbs": 18.0, "fat": 0, "fibre": 0},
    # Curries and sabzis (cooked values incl oil, spices, water)
    "gobi curry": {"kcal": 85, "protein": 2.5, "carbs": 8.0, "fat": 5.0, "fibre": 2.5},
    "cauliflower curry": {"kcal": 85, "protein": 2.5, "carbs": 8.0, "fat": 5.0, "fibre": 2.5},
    "aloo curry": {"kcal": 110, "protein": 2.0, "carbs": 15.0, "fat": 5.0, "fibre": 1.5},
    "aloo sabzi": {"kcal": 110, "protein": 2.0, "carbs": 15.0, "fat": 5.0, "fibre": 1.5},
    "aloo matar": {"kcal": 100, "protein": 3.0, "carbs": 13.0, "fat": 4.0, "fibre": 2.0},
    "matar paneer": {"kcal": 170, "protein": 9.0, "carbs": 8.0, "fat": 12.0, "fibre": 2.0},
    "shahi paneer": {"kcal": 200, "protein": 10.0, "carbs": 7.0, "fat": 15.0, "fibre": 1.0},
    "paneer butter masala": {"kcal": 190, "protein": 10.0, "carbs": 8.0, "fat": 14.0, "fibre": 1.0},
    "chana masala": {"kcal": 160, "protein": 8.0, "carbs": 22.0, "fat": 5.0, "fibre": 5.0},
    "rajma": {"kcal": 130, "protein": 7.0, "carbs": 18.0, "fat": 3.5, "fibre": 5.0},
    "rajma curry": {"kcal": 130, "protein": 7.0, "carbs": 18.0, "fat": 3.5, "fibre": 5.0},
    "kadhi": {"kcal": 60, "protein": 2.0, "carbs": 6.0, "fat": 3.0, "fibre": 0.5},
    "aloo gobi": {"kcal": 95, "protein": 2.5, "carbs": 11.0, "fat": 5.0, "fibre": 2.5},
    "aloo gobi curry": {"kcal": 95, "protein": 2.5, "carbs": 11.0, "fat": 5.0, "fibre": 2.5},
    "aloo gobi sabzi": {"kcal": 95, "protein": 2.5, "carbs": 11.0, "fat": 5.0, "fibre": 2.5},
    "baingan bharta": {"kcal": 100, "protein": 2.0, "carbs": 8.0, "fat": 7.0, "fibre": 3.0},
    "bhindi masala": {"kcal": 90, "protein": 2.5, "carbs": 8.0, "fat": 5.5, "fibre": 3.0},
    "lauki sabzi": {"kcal": 60, "protein": 1.5, "carbs": 6.0, "fat": 3.5, "fibre": 1.5},
    "toor dal": {"kcal": 110, "protein": 7.0, "carbs": 15.0, "fat": 2.5, "fibre": 3.0},
    "moong dal": {"kcal": 100, "protein": 7.0, "carbs": 14.0, "fat": 2.0, "fibre": 2.5},
    "masoor dal": {"kcal": 105, "protein": 7.0, "carbs": 14.0, "fat": 2.5, "fibre": 2.5},
    "chicken curry": {"kcal": 150, "protein": 15.0, "carbs": 5.0, "fat": 8.0, "fibre": 0.5},
    "mutton curry": {"kcal": 180, "protein": 18.0, "carbs": 5.0, "fat": 10.0, "fibre": 0.5},
    "fish curry": {"kcal": 120, "protein": 14.0, "carbs": 5.0, "fat": 5.0, "fibre": 0.5},
    "egg curry": {"kcal": 130, "protein": 9.0, "carbs": 5.0, "fat": 8.0, "fibre": 0.5},
    "chicken biryani": {"kcal": 200, "protein": 12.0, "carbs": 24.0, "fat": 6.0, "fibre": 0.5},
    "mutton biryani": {"kcal": 210, "protein": 13.0, "carbs": 23.0, "fat": 7.0, "fibre": 0.5},
    "veg biryani": {"kcal": 160, "protein": 4.0, "carbs": 26.0, "fat": 5.0, "fibre": 2.0},
    # Bhurji / stir-fry style
    "egg bhurji": {"kcal": 150, "protein": 11.0, "carbs": 2.0, "fat": 11.0, "fibre": 0.3},
    "paneer bhurji": {"kcal": 200, "protein": 12.0, "carbs": 4.0, "fat": 15.0, "fibre": 0.5},
    "aloo bhurji": {"kcal": 120, "protein": 2.5, "carbs": 15.0, "fat": 6.0, "fibre": 2.0},
    "bhurji": {"kcal": 150, "protein": 11.0, "carbs": 2.0, "fat": 11.0, "fibre": 0.3},
    # Mixed veggie dishes (catch-all for LLM-generated compound names)
    "mixed vegetable curry": {"kcal": 80, "protein": 2.5, "carbs": 10.0, "fat": 3.5, "fibre": 2.5},
    "vegetable curry": {"kcal": 80, "protein": 2.5, "carbs": 10.0, "fat": 3.5, "fibre": 2.5},
    "sabzi": {"kcal": 80, "protein": 2.5, "carbs": 10.0, "fat": 3.5, "fibre": 2.5},
    "mixed sabzi": {"kcal": 80, "protein": 2.5, "carbs": 10.0, "fat": 3.5, "fibre": 2.5},
    "vegetable stir fry": {"kcal": 85, "protein": 2.5, "carbs": 9.0, "fat": 4.5, "fibre": 2.5},
}


def _fuzzy_find(query: str, threshold: float = 0.55, _from_dish_map: bool = False) -> str | None:
    """Find best matching IFCT code for a food name query."""
    q = query.lower().strip()

    # 1. Exact match
    if q in _NAME_INDEX:
        return _NAME_INDEX[q]

    # 2. Check dish map (only once -- no recursion)
    if not _from_dish_map and q in _DISH_MAP:
        mapped_name, _ = _DISH_MAP[q]
        result = _fuzzy_find(mapped_name, threshold=0.50, _from_dish_map=True)
        if result:
            return result

    # 3. Substring match -- but require significant overlap
    candidates = []
    for name, code in _NAME_INDEX.items():
        if q == name:
            return code
        # Only accept substring matches where the shorter string is at least
        # 60% of the longer one (prevents "egg" matching "eggplant" etc)
        shorter, longer = (q, name) if len(q) <= len(name) else (name, q)
        if shorter in longer and len(shorter) / len(longer) >= 0.5:
            candidates.append((abs(len(name) - len(q)), name, code))
    if candidates:
        candidates.sort(key=lambda x: x[0])
        return candidates[0][2]

    # 4. For multi-word queries (compound dishes), try the main keyword
    words = q.split()
    if len(words) >= 2 and not _from_dish_map:
        # Try each word as a standalone lookup (skip generic words)
        skip = {"curry", "sabzi", "masala", "fry", "bhurji", "gravy",
                "dry", "wet", "fried", "roasted", "boiled", "steamed",
                "cooked", "raw", "fresh", "small", "large", "medium",
                "hot", "cold", "spicy", "mild", "plain", "mixed", "with"}
        for word in words:
            if word not in skip and len(word) > 2 and word in _NAME_INDEX:
                return _NAME_INDEX[word]

    # 5. Sequence matching -- higher threshold for multi-word queries
    effective_threshold = threshold if len(words) <= 2 else 0.70
    best_score = 0
    best_code = None
    for name, code in _NAME_INDEX.items():
        score = SequenceMatcher(None, q, name).ratio()
        if score > best_score:
            best_score = score
            best_code = code

    if best_score >= effective_threshold:
        return best_code

    return None


def _match_supplementary(query: str) -> str | None:
    """Match a query against supplementary dict with partial matching.

    Handles compound LLM-generated names like 'aloo gobi gajar tamatar curry'
    by matching against simpler supplementary entries like 'aloo curry' or 'gobi curry'.
    """
    q = query.lower().strip()

    # 1. Exact match
    if q in _SUPPLEMENTARY:
        return q

    # 2. Partial key matching -- check if any supplementary key is contained in query
    #    or if the query is contained in any supplementary key.
    #    Prefer longer (more specific) matches.
    candidates = []
    for key in _SUPPLEMENTARY:
        if key in q:
            candidates.append((len(key), key))
        elif q in key:
            candidates.append((len(key), key))

    if candidates:
        # Longest match wins (more specific)
        candidates.sort(key=lambda x: x[0], reverse=True)
        return candidates[0][1]

    # 3. Word-overlap matching for compound names
    #    "aloo gobi gajar tamatar curry" should match "vegetable curry" or "aloo curry"
    q_words = set(q.split())
    skip_words = {"and", "with", "in", "the", "a", "of", "or"}
    q_words -= skip_words
    best_match = None
    best_overlap = 0

    for key in _SUPPLEMENTARY:
        key_words = set(key.split()) - skip_words
        overlap = len(q_words & key_words)
        # Need at least 1 word match, and match must be significant
        # relative to the key's word count
        if overlap > 0 and overlap >= len(key_words) * 0.5:
            # Prefer higher overlap ratio relative to key length
            score = overlap / len(key_words)
            if score > best_overlap:
                best_overlap = score
                best_match = key

    if best_match and best_overlap >= 0.5:
        return best_match

    return None


def lookup(name: str, grams: float) -> dict | None:
    """
    Look up nutrient values for a food item.

    Returns dict with keys: calories, protein, carbs, fat, fibre, matched_name, source
    or None if not found.

    Priority: supplementary dict -> IFCT with dish-map cooking factors -> IFCT fuzzy.
    """
    if not _FOODS:
        _build_index()

    q = name.lower().strip()

    # 1. Check supplementary database first (cooked dishes not in IFCT)
    # 1a. Exact match
    supp_key = _match_supplementary(q)
    if supp_key:
        s = _SUPPLEMENTARY[supp_key]
        scale = grams / 100.0
        return {
            "calories": round(s["kcal"] * scale, 1),
            "protein": round(s["protein"] * scale, 1),
            "carbs": round(s["carbs"] * scale, 1),
            "fat": round(s["fat"] * scale, 1),
            "fibre": round(s["fibre"] * scale, 1),
            "matched_name": name,
            "source": "supplementary",
        }

    # 2. Check dish map for cooking factor
    cook_factor = 1.0
    lookup_name = q
    if q in _DISH_MAP:
        mapped_name, cook_factor = _DISH_MAP[q]
        lookup_name = mapped_name

    # 3. IFCT lookup
    code = _fuzzy_find(lookup_name)
    if code is None and lookup_name != q:
        code = _fuzzy_find(q)
    if code is None:
        return None

    entry = _FOODS[code]
    scale = (grams / 100.0) * cook_factor

    return {
        "calories": round(entry["kcal"] * scale, 1),
        "protein": round(entry["protein"] * scale, 1),
        "carbs": round(entry["carbs"] * scale, 1),
        "fat": round(entry["fat"] * scale, 1),
        "fibre": round(entry["fibre"] * scale, 1),
        "matched_name": entry["name"],
        "source": "ifct",
    }


# Pre-build on import
try:
    _build_index()
    logger.info(f"IFCT loaded: {len(_FOODS)} foods, {len(_NAME_INDEX)} name entries")
except Exception as e:
    logger.error(f"Failed to load IFCT data: {e}")
