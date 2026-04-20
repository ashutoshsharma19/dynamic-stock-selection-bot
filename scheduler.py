import json
import logging

from apscheduler.schedulers.blocking import BlockingScheduler

from bot import DynamicStockBot
from refresh_master_universe import refresh_master_universe

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)
logger = logging.getLogger("stock-bot-scheduler")

scheduler = BlockingScheduler(timezone="Asia/Kolkata")


@scheduler.scheduled_job("cron", day_of_week="sun", hour=7, minute=30)
def weekly_master_refresh() -> None:
    try:
        symbols = refresh_master_universe()
        logger.info("Weekly master universe refresh completed. Count=%d", len(symbols))
    except Exception as exc:
        logger.exception("Weekly master universe refresh failed: %s", exc)


@scheduler.scheduled_job("cron", hour=8, minute=45)
def run_daily_bot() -> None:
    try:
        bot = DynamicStockBot()
        result = bot.run()
        logger.info("Daily bot run completed: %s", json.dumps(result, indent=2))
    except Exception as exc:
        logger.exception("Daily bot run failed: %s", exc)


if __name__ == "__main__":
    print("Starting scheduler...")
    print("Weekly master universe refresh: Sunday 07:30 Asia/Kolkata")
    print("Daily bot run: Every day 08:45 Asia/Kolkata")
    scheduler.start()