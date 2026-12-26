"""Captures screenshots of the running UI into docs/screenshots/ for the README.

Usage (stack running on http://localhost:8201):
  pip install playwright && python -m playwright install chromium
  python scripts/take_screenshots.py
"""

from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://localhost:8201"
OUT = Path(__file__).resolve().parents[1] / "docs" / "screenshots"


def sign_in(page, user_id: str) -> None:
    page.select_option("select[aria-label='demo identity']", user_id)
    page.wait_for_selector(".signin .chip:not(.warn)", timeout=15000)
    page.wait_for_timeout(400)


def nav(page, label: str) -> None:
    page.get_by_role("button", name=label, exact=False).first.click()
    page.wait_for_timeout(800)


def run_investigation(page, claim_id: str) -> None:
    page.select_option("select[aria-label='claim']", claim_id)
    page.get_by_role("button", name="Run investigation").click()
    page.wait_for_selector(".verdict", timeout=30000)
    page.wait_for_timeout(1500)


def shot(page, name: str) -> None:
    page.wait_for_timeout(900)
    page.screenshot(path=str(OUT / name), full_page=True)
    print("saved", name)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(BASE)
        sign_in(page, "an-patel")

        nav(page, "Investigate a claim")
        run_investigation(page, "CLM-2601")
        shot(page, "01-investigate-covered.png")

        run_investigation(page, "CLM-2604")
        shot(page, "02-investigate-conflict.png")

        nav(page, "Claims")
        shot(page, "03-claims.png")

        nav(page, "Run trace")
        page.wait_for_timeout(600)
        shot(page, "04-run-trace.png")

        sign_in(page, "cp-okafor")
        nav(page, "Human review")
        shot(page, "05-human-review.png")

        nav(page, "Agent registry")
        shot(page, "06-agent-registry.png")

        sign_in(page, "aud-lin")
        nav(page, "Audit trail")
        shot(page, "07-audit-trail.png")

        sign_in(page, "op-chen")
        nav(page, "Ingestion pipeline")
        page.get_by_role("button", name="Run ingestion").click()
        page.wait_for_timeout(2500)
        shot(page, "08-ingestion.png")

        nav(page, "API reference")
        shot(page, "09-api-reference.png")

        nav(page, "About this Project")
        shot(page, "10-kb-about.png")

        nav(page, "Term Glossary")
        shot(page, "11-kb-glossary.png")

        nav(page, "Tools & Frameworks")
        shot(page, "12-kb-tools.png")

        nav(page, "Explain the Code")
        shot(page, "13-kb-code.png")

        nav(page, "Check My Understanding")
        shot(page, "14-check-understanding.png")
        browser.close()


if __name__ == "__main__":
    main()
