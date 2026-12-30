"""Optional Chromium browser smoke test."""
import tempfile
import threading
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
from http.server import ThreadingHTTPServer
from deployvalidator.server import ValidatorServer
from deployvalidator.store import Store
from deployvalidator.checks import context
from tests.test_validator import Fixture


def main():
    with tempfile.TemporaryDirectory(prefix="deploy-test-",dir=Path.cwd()) as directory:
        store=Store(directory)
        with ValidatorServer(("127.0.0.1",0),store,context()) as server, ThreadingHTTPServer(("127.0.0.1",0),Fixture) as target:
            target.code=200;target.delay=0;target.requests=[]
            threads=[threading.Thread(target=s.serve_forever,daemon=True) for s in (server,target)]
            for t in threads:t.start()
            try:
                with sync_playwright() as pw:
                    browser=pw.chromium.launch()
                    page=browser.new_page(viewport={"width":1440,"height":1000},accept_downloads=True)
                    errors=[];page.on("pageerror",lambda err:errors.append(str(err)))
                    page.goto(f"http://127.0.0.1:{server.server_port}/")
                    expect(page.locator("#total")).to_have_text("0")
                    page.locator("#demo").click()
                    expect(page.locator("#decision")).to_have_text("Failed")
                    expect(page.locator("#checks-failed")).to_have_text("1")
                    expect(page.locator("#post")).to_be_disabled()
                    with page.expect_download() as download:page.locator("#export-html").click()
                    assert download.value.suggested_filename.endswith(".html")
                    page.locator("#new-top").click()
                    page.locator("#cid").fill("CHG-BROWSER")
                    page.locator("#env").fill("Local")
                    page.locator("#name").fill("Synthetic HTTP test")
                    page.locator('[data-field="name"]').fill("Node 1")
                    page.locator('[data-field="url"]').fill(f"http://127.0.0.1:{target.server_port}/health")
                    page.locator("#authorized").check()
                    page.locator("#capture").click()
                    expect(page.locator("#decision")).to_have_text("Baseline saved")
                    page.locator("#post").click()
                    page.locator("#post-authorized").check()
                    page.locator("#run-post").click()
                    expect(page.locator("#decision")).to_have_text("Passed")
                    page.locator("#fail-only").check()
                    expect(page.locator("#evidence")).to_contain_text("No failed checks")
                    page.set_viewport_size({"width":390,"height":844})
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"),"Mobile layout overflows"
                    assert not errors, errors
                    browser.close()
            finally:
                for s in (server,target):s.shutdown()
                for t in threads:t.join()
    print("Browser smoke test passed")


if __name__=="__main__": main()
