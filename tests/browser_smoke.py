"""End-to-end browser smoke against the real FastAPI app with a simulated Claude API."""
import os
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import threading
import time
from unittest.mock import patch

import uvicorn
from playwright.sync_api import sync_playwright

os.environ.update(ANTHROPIC_API_KEY="mock", CLAUDE_DEMO_ACCESS_CODE="browser-fixture-code-only-123456", ENABLE_MODEL="0")
from app import app


def fake_summary(question, sources, overview, batch_labels=False):
    if not sources:
        return ([], [], []) if batch_labels else ([], [])
    claims = [{"text": "The feedback identifies a product concern.", "citations": [sources[0]["id"]]}]
    actions = [{"title": "Review workflow", "action": "Reproduce the issue", "measure": "Success rate", "owner": "Product", "citations": [sources[0]["id"]]}]
    labels = [{"id": row["id"], "sentiment": "neutral"} for row in sources]
    return (claims, actions, labels) if batch_labels else (claims, actions)


def main():
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8127, log_level="error"))
    worker = threading.Thread(target=server.run, daemon=True)
    worker.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(.05)
    else:
        raise RuntimeError("Server did not start")
    try:
        with patch("app.summarize_with_claude", side_effect=fake_summary), sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto("http://127.0.0.1:8127")
            page.wait_for_function("document.querySelector('#analytics-total').textContent.trim() === '20'")
            page.wait_for_function("document.querySelector('#ticket-count').textContent.trim() === '20'")
            page.locator("#theme-toggle").click()
            assert page.locator("html").get_attribute("data-theme") == "dark"
            page.locator("#csv-file").set_input_files({"name":"custom.csv","mimeType":"text/csv",
                "buffer":b"Customer,Category,Comment\na,billing,Payment failed\nb,reporting,CSV works great"})
            page.wait_for_function("document.querySelector('#analytics-total').textContent.trim() === '2'")
            page.wait_for_function("document.querySelector('#answer-headline').textContent.startsWith('2 records')")
            page.locator("#question").fill("What do customers dislike?")
            page.locator("#ask .primary").click()
            page.wait_for_function("document.querySelector('#answer-headline').textContent.startsWith('1 of 2 records')")
            page.locator("#question").fill("kitne rows h")
            page.locator("#claude-panel summary").click()
            page.locator("#run-claude").click()
            page.wait_for_function("document.querySelector('#answer-headline').textContent === 'There are 2 rows of feedback.'")
            assert "without Claude" in page.locator("#status").inner_text()
            assert page.locator("#question").input_value() == "kitne rows h"
            page.locator("#change-columns").click()
            page.locator("#mapping-form").wait_for()
            page.locator("#mapping-form button[type=submit]").click()
            page.wait_for_function("document.querySelector('#answer-headline').textContent.startsWith('2 records')")
            page.wait_for_function("!document.querySelector('#save-snapshot').disabled")
            page.locator("#save-snapshot").click()
            page.locator("#full-mode").click()
            page.locator("#claude-consent").check()
            page.locator("#claude-code").fill("browser-fixture-code-only-123456")
            page.locator("#session-login").click()
            page.locator("#session-logout").wait_for()
            page.locator("#run-claude").click()
            page.locator("#ai-sentiment-panel").wait_for()
            assert "2" in page.locator("#ai-sentiment-coverage").inner_text()
            assert "Suggested owner: Product" in page.locator("#insights").inner_text()
            for selector, suffix in (("#export-xlsx", ".xlsx"), ("#export-pdf", ".pdf"), ("#download-report", ".md"), ("#download-csv", ".csv"), ("#download-actions", ".csv")):
                with page.expect_download() as download:
                    page.locator(selector).click()
                assert download.value.suggested_filename.endswith(suffix)
                if selector == "#download-actions":
                    text = download.value.path().read_text(encoding="utf-8-sig")
                    assert '"suggested_owner","cited_users","source_ids","method"' in text
                    assert '"Product","1",' in text
            page.locator("#followup-input").fill("What next?")
            page.locator("#followup-mode").select_option("claude")
            page.locator("#followup-submit").click()
            page.wait_for_function("document.querySelector('#conversation').children.length >= 4")
            page.locator("#session-logout").click()
            page.locator("#session-login").wait_for()
            page.set_viewport_size({"width":390,"height":844})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
            assert not errors, errors
            browser.close()
            print("Browser smoke passed.")
    finally:
        server.should_exit = True
        worker.join(timeout=5)


if __name__ == "__main__":
    main()
