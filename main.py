import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

import database as db
from config import settings
from handlers import router
from parsers.steam_parser import check_steam_discounts
from parsers.utility_parser import check_utility_disconnections

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)


async def main() -> None:
    await db.init_db()

    bot = Bot(token=settings.telegram_token)
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)

    scheduler = AsyncIOScheduler(timezone="Asia/Yekaterinburg")
    scheduler.add_job(
        check_utility_disconnections,
        trigger="interval",
        minutes=settings.utility_check_interval_minutes,
        args=[bot],
        id="utility_check",
        replace_existing=True,
    )
    scheduler.add_job(
        check_steam_discounts,
        trigger=CronTrigger(
            hour=settings.steam_digest_hour,
            minute=settings.steam_digest_minute,
        ),
        args=[bot],
        id="steam_daily",
        replace_existing=True,
    )
    scheduler.start()
    logger.info(
        "Utility check every %d min; Steam digest daily at %02d:%02d",
        settings.utility_check_interval_minutes,
        settings.steam_digest_hour,
        settings.steam_digest_minute,
    )

    # Immediate first utility run so notifications are not delayed by the interval.
    scheduler.add_job(
        check_utility_disconnections,
        trigger="date",
        args=[bot],
        id="utility_check_startup",
        replace_existing=True,
    )

    # Send Steam digest on startup if it was not sent today yet.
    scheduler.add_job(
        check_steam_discounts,
        trigger="date",
        args=[bot],
        id="steam_check_startup",
        replace_existing=True,
    )

    try:
        logger.info("Bot started")
        await dp.start_polling(bot)
    finally:
        scheduler.shutdown(wait=False)
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Bot stopped")
