"""
Telegram bot handlers.

Phase 0: /start replies with a welcome message.
Later phases add food logging, workout commands, etc.
"""

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters,
)
from app.config import settings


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


async def echo_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Temporary echo handler -- replaced by coach chat in Phase 2."""
    await update.message.reply_text(
        "Got it. Coach brain coming soon -- for now I'm just making sure the pipes work."
    )


def setup_handlers(app: Application) -> None:
    """Register all handlers on the bot Application."""
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, echo_message))
    app.add_handler(MessageHandler(filters.PHOTO, echo_message))
