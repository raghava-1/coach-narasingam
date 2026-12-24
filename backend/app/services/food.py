"""
Food logging service.

Photo or text -> Claude identifies dishes -> IFCT nutrient lookup -> formatted reply.
"""

import json
import logging
import re
from dataclasses import dataclass

from app.llm.coach import get_llm
from app.db.supabase import get_supabase

logger = logging.getLogger(__name__)


def _extract_json(raw: str) -> list[dict]:
    """Parse JSON from LLM response, handling markdown code blocks."""
    text = raw.strip()
    # Strip markdown code fences if present
    match = re.search(r"```(?:json)?\s*\n?(.*?)\n?\s*```", text, re.DOTALL)
    if match:
        text = match.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        logger.error(f"Failed to parse LLM JSON: {raw[:300]}")
        return []

FOOD_VISION_SYSTEM = """You are a food identification expert specializing in Indian cuisine.
Given a photo of a meal, identify every dish and estimate portion sizes.

Reply ONLY with valid JSON -- no markdown, no explanation. Format:

[
  {"name": "dal tadka", "portion": "1 bowl (200g)", "grams": 200},
  {"name": "jeera rice", "portion": "1 plate (250g)", "grams": 250}
]

Rules:
- Use common Indian dish names (lowercase).
- If you see roti/chapati, estimate count and weight (1 roti ~ 40g).
- If a dish is unclear, give your best guess with a reasonable portion.
- Always include "grams" as a number.
- If the image is NOT food, reply with: []
"""

FOOD_TEXT_SYSTEM = """You are a food identification expert specializing in Indian cuisine.
Given a text description of what someone ate, parse it into structured items.

Reply ONLY with valid JSON -- no markdown, no explanation. Format:

[
  {"name": "dal tadka", "portion": "1 bowl (200g)", "grams": 200},
  {"name": "jeera rice", "portion": "1 plate (250g)", "grams": 250}
]

Rules:
- Use common Indian dish names (lowercase).
- Convert casual descriptions: "2 rotis" -> {"name": "roti", "portion": "2 pieces (80g)", "grams": 80}
- If quantities aren't specified, use typical Indian serving sizes.
- Always include "grams" as a number.
"""


@dataclass
class FoodItem:
    name: str
    portion: str
    grams: float
    calories: float = 0
    protein: float = 0
    carbs: float = 0
    fat: float = 0
    fibre: float = 0
    matched: bool = False


@dataclass
class MealResult:
    items: list[FoodItem]
    total_calories: float = 0
    total_protein: float = 0
    total_carbs: float = 0
    total_fat: float = 0
    total_fibre: float = 0
    confidence: str = "medium"


async def identify_food_from_photo(image_data: bytes) -> list[dict]:
    """Send photo to Claude Vision, get back identified dishes."""
    llm = get_llm()
    raw = await llm.vision(
        system=FOOD_VISION_SYSTEM,
        image_data=image_data,
        prompt="What dishes are in this photo? Identify each item with portion size.",
    )
    return _extract_json(raw)


async def identify_food_from_text(text: str) -> list[dict]:
    """Send text description to Claude, get back identified dishes."""
    llm = get_llm()
    raw = await llm.chat(
        system=FOOD_TEXT_SYSTEM,
        messages=[{"role": "user", "content": text}],
    )
    return _extract_json(raw)


async def lookup_nutrients(items: list[dict]) -> list[FoodItem]:
    """Match identified items against IFCT database and compute nutrients."""
    # Try to get Supabase client; if it fails, skip DB entirely
    db = None
    try:
        db = get_supabase()
    except Exception as e:
        logger.warning(f"Supabase unavailable, using LLM estimates only: {e}")

    result_items = []

    for item in items:
        name = item.get("name", "unknown")
        grams = item.get("grams", 100)
        portion = item.get("portion", f"{grams}g")

        food_item = FoodItem(name=name, portion=portion, grams=grams)

        # Try fuzzy match against IFCT (only if DB is available)
        matched = False
        if db is not None:
            try:
                resp = db.table("ifct_foods").select("*").ilike("name", f"%{name}%").limit(1).execute()

                if resp.data:
                    match = resp.data[0]
                    nutrients = match.get("nutrients", {})
                    scale = grams / 100  # IFCT is per 100g

                    food_item.calories = round((nutrients.get("energy_kcal", 0) or 0) * scale, 1)
                    food_item.protein = round((nutrients.get("protein_g", 0) or 0) * scale, 1)
                    food_item.carbs = round((nutrients.get("carbohydrate_g", 0) or 0) * scale, 1)
                    food_item.fat = round((nutrients.get("fat_g", 0) or 0) * scale, 1)
                    food_item.fibre = round((nutrients.get("fibre_g", 0) or 0) * scale, 1)
                    food_item.matched = True
                    matched = True

            except Exception as e:
                logger.error(f"IFCT lookup failed for {name}: {e}")

        if not matched:
            food_item = await _llm_nutrient_estimate(food_item)

        result_items.append(food_item)

    return result_items


async def _llm_nutrient_estimate(item: FoodItem) -> FoodItem:
    """Fallback: ask Claude to estimate nutrients when IFCT has no match."""
    try:
        llm = get_llm()
        raw = await llm.chat(
            system=(
                "You are a nutrition expert specializing in Indian food. "
                "Reply with ONLY a JSON object, no markdown, no explanation. "
                "Example: {\"calories\": 180, \"protein\": 3.5, \"carbs\": 35, \"fat\": 2, \"fibre\": 1.5}"
            ),
            messages=[{
                "role": "user",
                "content": f"Nutrients for {item.grams}g of {item.name}?",
            }],
            max_tokens=200,
        )

        if not raw or not raw.strip():
            logger.error(f"Empty LLM response for nutrient estimate of {item.name}")
            return item

        # Strip markdown fences if present
        text = raw.strip()
        fence = re.search(r"```(?:json)?\s*\n?(.*?)\n?\s*```", text, re.DOTALL)
        if fence:
            text = fence.group(1).strip()

        # Also try to extract just the JSON object if there's surrounding text
        obj_match = re.search(r"\{[^{}]+\}", text)
        if obj_match:
            text = obj_match.group(0)

        parsed = json.loads(text)

        # Handle both dict and list responses
        est = parsed[0] if isinstance(parsed, list) else parsed

        item.calories = round(float(est.get("calories", 0) or 0), 1)
        item.protein = round(float(est.get("protein", 0) or 0), 1)
        item.carbs = round(float(est.get("carbs", 0) or 0), 1)
        item.fat = round(float(est.get("fat", 0) or 0), 1)
        item.fibre = round(float(est.get("fibre", est.get("fiber", 0)) or 0), 1)

    except Exception as e:
        logger.error(f"LLM nutrient estimate failed for {item.name}: {type(e).__name__}: {e}")

    return item


async def process_meal(
    items_raw: list[dict],
    meal_type: str = "snack",
) -> MealResult:
    """Full pipeline: identified items -> nutrient lookup -> totals."""
    items = await lookup_nutrients(items_raw)

    result = MealResult(items=items)
    for item in items:
        result.total_calories += item.calories
        result.total_protein += item.protein
        result.total_carbs += item.carbs
        result.total_fat += item.fat
        result.total_fibre += item.fibre

    # Round totals
    result.total_calories = round(result.total_calories, 1)
    result.total_protein = round(result.total_protein, 1)
    result.total_carbs = round(result.total_carbs, 1)
    result.total_fat = round(result.total_fat, 1)
    result.total_fibre = round(result.total_fibre, 1)

    # Confidence based on IFCT match rate
    matched = sum(1 for i in items if i.matched)
    if items:
        ratio = matched / len(items)
        result.confidence = "high" if ratio >= 0.8 else "medium" if ratio >= 0.4 else "low"

    return result


def format_meal_reply(result: MealResult) -> str:
    """Format the nutrient breakdown as a Telegram message."""
    lines = ["🍽 *Meal logged*\n"]

    for item in result.items:
        marker = "✅" if item.matched else "🔶"
        lines.append(f"{marker} *{item.name.title()}* ({item.portion})")
        lines.append(f"   {item.calories} kcal | P {item.protein}g | F {item.fat}g | C {item.carbs}g | Fibre {item.fibre}g")

    lines.append("")
    lines.append("━━━━━━━━━━━━━━━")
    lines.append(
        f"*Total:* {result.total_calories} kcal | "
        f"P {result.total_protein}g | F {result.total_fat}g | "
        f"C {result.total_carbs}g | Fibre {result.total_fibre}g"
    )

    if result.confidence != "high":
        lines.append(f"\n_Confidence: {result.confidence} -- reply to correct_")

    return "\n".join(lines)


async def save_meal_log(
    telegram_id: int,
    meal_type: str,
    input_type: str,
    raw_input: str,
    result: MealResult,
) -> None:
    """Persist meal to Supabase."""
    db = get_supabase()

    # Find user
    user_resp = db.table("users").select("id").eq("telegram_id", telegram_id).limit(1).execute()
    if not user_resp.data:
        logger.warning(f"No user found for telegram_id {telegram_id}, skipping save")
        return

    user_id = user_resp.data[0]["id"]

    items_json = [
        {
            "name": item.name,
            "portion": item.portion,
            "grams": item.grams,
            "calories": item.calories,
            "protein": item.protein,
            "carbs": item.carbs,
            "fat": item.fat,
            "fibre": item.fibre,
            "matched": item.matched,
        }
        for item in result.items
    ]

    db.table("meal_logs").insert({
        "user_id": user_id,
        "meal_type": meal_type,
        "input_type": input_type,
        "raw_input": raw_input,
        "items": items_json,
        "total_calories": result.total_calories,
        "total_protein": result.total_protein,
        "total_carbs": result.total_carbs,
        "total_fat": result.total_fat,
        "total_fibre": result.total_fibre,
        "confidence": result.confidence,
    }).execute()

    logger.info(f"Meal logged for user {user_id}: {result.total_calories} kcal")
