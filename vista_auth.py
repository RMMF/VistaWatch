import os
import sys


def main() -> int:
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        print("Playwright is not installed. Add it to your environment and retry.")
        return 2

    out_path = (os.environ.get("VISTAAUCTION_STORAGE_STATE") or "instance/vistaauction_storage_state.json").strip()
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()
        page.goto("https://vistaauction.com/", wait_until="domcontentloaded")

        print("A browser window has opened.")
        print("1) Log into VistaAuction in the browser window.")
        print("2) After you confirm you can access Browse search while logged in, come back here.")
        input("Press Enter to save session cookies and close the browser... ")

        context.storage_state(path=out_path)
        browser.close()

    print(f"Saved VistaAuction session to {out_path}")
    print("Restart worker.py so scans can use Browse?FullTextQuery pages.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
