
import asyncio
import logging
import os
from typing import Dict, List
import yaml
from urllib.parse import urljoin
from telegram import Bot
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from .storage import Storage
from .scraper import fetch, parse_listing, parse_post
from .utils import sleep_safely

def setup_logging(data_dir: str, level: str = "INFO"):
    os.makedirs(data_dir, exist_ok=True)
    logfile = os.path.join(data_dir, "bot.log")
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(logfile, encoding="utf-8"),
            logging.StreamHandler()
        ]
    )

def load_config(path: str) -> Dict:
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)

async def run_once(cfg: Dict):
    base_url = cfg["scraper"]["base_url"].rstrip("/")
    max_pages = int(cfg["scraper"]["max_pages_per_category"])
    delay = float(cfg["scraper"]["request_delay_seconds"])
    timeout = int(cfg["scraper"]["http_timeout_seconds"])
    preferred_hosts = [h.lower() for h in cfg["scraper"]["preferred_hosts"]]
    include_all_mirrors = bool(cfg["scraper"]["include_all_mirrors"])
    max_preview_images = int(cfg["scraper"]["max_preview_images"])

    storage = Storage(cfg["storage"]["sqlite_path"])
    bot = Bot(token=cfg["telegram"]["bot_token"])

    from .poster import post_to_channel

    for cat in cfg["scraper"]["categories"]:
        for page in range(1, max_pages+1):
            list_url = urljoin(base_url, cat)
            if page > 1:
                list_url = list_url.rstrip("/") + f"/page/{page}/"
            logging.info(f"Listing: {list_url}")
            try:
                html = fetch(list_url, timeout)
            except Exception as e:
                logging.error(f"Failed to fetch listing {list_url}: {e}")
                continue
            items = parse_listing(base_url, list_url, html)
            logging.info(f"Found {len(items)} posts on listing page")
            for post_url, title, date_text in items:
                if storage.seen(post_url):
                    logging.debug(f"Already seen {post_url}")
                    continue
                # Fetch and parse post
                try:
                    p_html = fetch(post_url, timeout)
                    payload = parse_post(base_url, post_url, p_html, preferred_hosts, max_preview_images=max_preview_images)
                    storage.add_post(post_url, payload.get("title") or title, payload.get("date") or date_text, cat, payload, posted=0)
                except Exception as e:
                    logging.exception(f"Failed to parse post {post_url}: {e}")
                sleep_safely(delay)

    # Post unposted items
    for url, payload in storage.get_unposted(limit=20):
        try:
            await post_to_channel(bot, cfg["telegram"]["channel_id"], payload, pin=bool(cfg["telegram"]["pin_post"]))
            storage.mark_posted(url)
            logging.info(f"Posted to Telegram: {payload.get('title')}")
            sleep_safely(1.5)
        except Exception as e:
            logging.exception(f"Failed to post {url}: {e}")

async def scheduler_mode(cfg: Dict):
    scheduler = AsyncIOScheduler()
    cron = cfg["runtime"]["schedule_cron"]
    scheduler.add_job(lambda: asyncio.create_task(run_once(cfg)), "cron",
                      **dict(zip(["minute","hour","day","month","day_of_week"], cron.split())))
    scheduler.start()
    logging.info("Scheduler started. Press Ctrl+C to exit.")
    try:
        while True:
            await asyncio.sleep(60)
    except (KeyboardInterrupt, SystemExit):
        pass

def main():
    cfg = load_config(os.path.join(os.path.dirname(__file__), "..", "config.yaml"))
    data_dir = cfg["storage"]["data_dir"]
    setup_logging(data_dir, cfg["runtime"]["log_level"])
    if cfg["runtime"]["enable_scheduler"]:
        asyncio.run(scheduler_mode(cfg))
    else:
        asyncio.run(run_once(cfg))

if __name__ == "__main__":
    main()
