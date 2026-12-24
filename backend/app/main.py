"""
Coach Narasingam -- FastAPI server.

One process runs:
  - Telegram bot (webhook mode)
  - REST API (for Mini App)
  - APScheduler (for nudges)
"""

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from telegram import Update
from telegram.ext import Application

from app.config import settings
from app.bot.handlers import setup_handlers
from app.scheduler.jobs import start_scheduler, stop_scheduler

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# --- Telegram bot application (built once, reused) ---
ptb_app: Application | None = None


async def _build_bot() -> Application:
    """Build and initialize the python-telegram-bot Application."""
    app = (
        Application.builder()
        .token(settings.TELEGRAM_BOT_TOKEN)
        .updater(None)  # webhook mode -- no polling
        .build()
    )
    setup_handlers(app)
    await app.initialize()
    return app


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup / shutdown lifecycle."""
    global ptb_app

    # --- start bot ---
    ptb_app = await _build_bot()
    await ptb_app.start()
    logger.info("Telegram bot started")

    # --- set webhook (skip if URL not configured yet) ---
    if settings.WEBHOOK_URL:
        webhook_url = f"{settings.WEBHOOK_URL}/webhook"
        await ptb_app.bot.set_webhook(url=webhook_url)
        logger.info(f"Webhook set to {webhook_url}")
    else:
        logger.warning("WEBHOOK_URL not set -- skipping webhook registration")

    # --- start scheduler ---
    start_scheduler()
    logger.info("Scheduler started")

    yield

    # --- shutdown ---
    stop_scheduler()
    if ptb_app:
        await ptb_app.stop()
        await ptb_app.shutdown()
    logger.info("Shut down cleanly")


# --- FastAPI app ---
app = FastAPI(title="Coach Narasingam", lifespan=lifespan)


@app.post("/webhook")
async def telegram_webhook(request: Request) -> Response:
    """Receive Telegram updates via webhook.

    Returns 200 immediately so Telegram doesn't retry.
    Processing runs in the background.
    """
    data = await request.json()
    update = Update.de_json(data, ptb_app.bot)
    asyncio.create_task(_process_update_safe(update))
    return Response(status_code=200)


async def _process_update_safe(update: Update) -> None:
    """Process update with error logging (background task)."""
    try:
        await ptb_app.process_update(update)
    except Exception:
        logger.error("Error processing update", exc_info=True)


@app.get("/health")
async def health():
    return {"status": "ok", "bot": ptb_app is not None}


# --- Mini App API routes (Phase 3+) ---

@app.get("/api/ping")
async def ping():
    """Mini App connectivity check."""
    return {"pong": True}
