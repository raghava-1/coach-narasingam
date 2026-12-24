"""
Telegram bot handlers.

Phase 0: /start
Phase 1: food logging via photo and text
"""

import logging

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters,
)
from app.config import settings
from app.services.food import (
    identify_food_from_photo,
    identify_food_from_text,
    process_meal,
    format_meal_reply,
    save_meal_log,
)

logger = logging.getLogger(__name__)


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /start -- welcome message + onboarding CTA."""
    user = update.effective_user
    first_name = user.first_name if user else "there"

    keyboard = []
    if settings.MINI_APP_URL:
        keyboard.append(
            [
                InlineKeyboardButton(
                    "Start Onboarding",
                    web_app={"url": settings.MINI_APP_URL},
                )
            ]
        )

    text = (
        f"Yo {first_name}! I'm Coach Narasingam.\n\n"
        "I'll be your trainer, dietitian and accountability partner -- "
        "all in one chat.\n\n"
        "Let's get you set up first."
    )

    reply_markup = InlineKeyboardMarkup(keyboard) if keyboard else None
    await update.message.reply_text(text, reply_markup=reply_markup)


async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle food photo -- identify dishes, compute nutrients, log."""
    await update.message.reply_text("📸 Checking your meal...")

    try:
        # Download the photo (largest resolution)
        photo = update.message.photo[-1]
        file = await context.bot.get_file(photo.file_id)
        image_data = await file.download_as_bytearray()

        # Identify dishes
        items_raw = await identify_food_from_photo(bytes(image_data))

        if not items_raw:
            await update.message.reply_text(
                "Hmm, couldn't identify food in that photo. "
                "Try a clearer shot or just type what you ate."
            )
            return

        # Process nutrients
        result = await process_meal(items_raw)

        # Format and reply
        reply = format_meal_reply(result)
        await update.message.reply_text(reply, parse_mode="Markdown")

        # Save to DB (best effort -- don't crash if user not onboarded)
        try:
            await save_meal_log(
                telegram_id=update.effective_user.id,
                meal_type="meal",
                input_type="photo",
                raw_input=f"photo:{photo.file_id}",
                result=result,
            )
        except Exception as e:
            logger.warning(f"Could not save meal log: {e}")

    except Exception as e:
        logger.error(f"Food photo handler error: {e}", exc_info=True)
        err_type = type(e).__name__
        await update.message.reply_text(
            f"Something went wrong ({err_type}: {str(e)[:120]}). "
            "Try again or type what you ate."
        )


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle text message -- check if it's food logging or general chat."""
    text = update.message.text.strip()

    # Simple heuristic: short messages with food words -> food log
    # Everything else -> echo for now (coach chat in Phase 2)
    food_keywords = [
        "ate", "had", "eaten", "roti", "rice", "dal", "chai",
        "chicken", "egg", "dosa", "idli", "paratha", "biryani",
        "oats", "milk", "bread", "lunch", "dinner", "breakfast",
        "snack", "coffee", "tea", "curd", "paneer", "sabzi",
        "chapati", "naan", "sambar", "upma", "poha", "maggi",
        "banana", "apple", "fruit", "salad", "protein", "shake",
    ]

    text_lower = text.lower()
    is_food = any(kw in text_lower for kw in food_keywords)

    if is_food:
        await _handle_food_text(update, text)
    else:
        # Phase 2: coach chat. For now, echo.
        await update.message.reply_text(
            "Got it. Coach brain coming soon -- for now I'm just making sure the pipes work.\n\n"
            "💡 To log a meal, send a photo or type what you ate (e.g. '2 rotis and dal')."
        )


async def _handle_food_text(update: Update, text: str) -> None:
    """Process a food text message."""
    await update.message.reply_text("🍽 Logging your meal...")

    try:
        items_raw = await identify_food_from_text(text)

        if not items_raw:
            await update.message.reply_text(
                "Couldn't parse that as food. Try something like '2 rotis, dal and rice'."
            )
            return

        result = await process_meal(items_raw)
        reply = format_meal_reply(result)
        await update.message.reply_text(reply, parse_mode="Markdown")

        try:
            await save_meal_log(
                telegram_id=update.effective_user.id,
                meal_type="meal",
                input_type="text",
                raw_input=text,
                result=result,
            )
        except Exception as e:
            logger.warning(f"Could not save meal log: {e}")

    except Exception as e:
        logger.error(f"Food text handler error: {e}", exc_info=True)
        err_type = type(e).__name__
        await update.message.reply_text(
            f"Something went wrong ({err_type}: {str(e)[:100]}). "
            "Try again or send a photo instead."
        )


def setup_handlers(app: Application) -> None:
    """Register all handlers on the bot Application."""
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(MessageHandler(filters.PHOTO, handle_photo))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
