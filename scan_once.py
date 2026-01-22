import json

from dotenv import load_dotenv

from vista_watch import create_app
from vista_watch.jobs import run_poll_once


def main() -> int:
    load_dotenv()

    app = create_app()
    with app.app_context():
        stats = run_poll_once()

    print(json.dumps(stats, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
