import logging
import os
import time

from apscheduler.schedulers.background import BackgroundScheduler
from dotenv import load_dotenv

from vista_watch import create_app
from vista_watch.jobs import run_poll_once


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def _job(app):
    with app.app_context():
        try:
            stats = run_poll_once()
            logging.info("poll_complete stats=%s", stats)
        except Exception:
            logging.exception("poll_failed")


def main():
    load_dotenv()
    app = create_app()

    interval_seconds = int(os.environ.get("POLL_INTERVAL_SECONDS", "1800"))

    scheduler = BackgroundScheduler(daemon=True)
    scheduler.add_job(lambda: _job(app), "interval", seconds=interval_seconds, max_instances=1)
    scheduler.start()

    logging.info("worker_started interval_seconds=%s", interval_seconds)

    while True:
        time.sleep(60)


if __name__ == "__main__":
    main()
