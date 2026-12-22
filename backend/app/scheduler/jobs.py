"""
Scheduler -- APScheduler running inside the FastAPI process.

Phase 0: skeleton only.
Phase 4 adds morning nudge + plan message jobs.
"""

from apscheduler.schedulers.asyncio import AsyncIOScheduler

scheduler = AsyncIOScheduler()


def start_scheduler() -> None:
    """Start the scheduler. Add jobs in later phases."""
    if not scheduler.running:
        scheduler.start()


def stop_scheduler() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
