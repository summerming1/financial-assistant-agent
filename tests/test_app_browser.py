"""Click the real application and independently download its evidence."""

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(os.getenv("FOLIO_E2E") != "1", reason="opt-in Chromium")


@pytest.fixture(scope="module")
def app():
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    proc = subprocess.Popen(
        [sys.executable, "-m", "streamlit", "run", "app.py", f"--server.port={port}"],
        cwd=ROOT,
        env={
            **os.environ,
            "FOLIO_EVENTS": "1",
            "FOLIO_JOURNAL": "1",
            "FOLIO_SCENARIOS": "1",
        },
    )
    try:
        for _ in range(120):
            try:
                with urlopen(url + "/_stcore/health", timeout=1) as res:
                    if res.status == 200:
                        break
            except OSError:
                time.sleep(0.1)
        else:
            pytest.fail("Local app did not start")
        yield url
    finally:
        proc.terminate()
        proc.wait(timeout=12)


@pytest.mark.parametrize("width", [1440, 390])
def test_confirm_compare_download_and_invalidate(app, width, tmp_path):
    from playwright.sync_api import expect, sync_playwright

    out = Path(os.getenv("FOLIO_OUTPUT", tmp_path)) / str(width)
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as driver:
        browser = driver.chromium.launch(
            executable_path=os.getenv("FOLIO_CHROMIUM") or None
        )
        page = browser.new_page(
            viewport={"width": width, "height": 900 if width > 760 else 844}
        )
        page.set_default_timeout(12000)
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.goto(app)
        body = page.locator("body")

        def button(name):
            return page.get_by_role("button", name=name, exact=True)

        def click(name):
            button(name).click()

        def download(label, name):
            with page.expect_download() as response:
                click(label)
            dest = out / (name + ".json")
            response.value.save_as(dest)
            return json.loads(dest.read_text(encoding="utf-8"))

        def capture(name):
            page.locator('[data-testid="stMain"]').evaluate("el => el.scrollTop=0")
            page.mouse.move(1, 1)
            page.wait_for_timeout(400)
            assert page.locator('[data-testid="stMain"]').evaluate(
                "el => el.scrollWidth <= el.clientWidth+1"
            )
            assert not page.locator('[data-testid="stException"]').count()
            page.screenshot(path=out / (name + ".png"))

        def upload(raw):
            page.locator("input[type=file]").first.set_input_files(
                {"name": "positions.csv", "mimeType": "text/csv", "buffer": raw}
            )

        try:
            expect(button("使用示例持仓")).to_be_visible()
            expect(button("导出 JSON")).to_have_count(0)
            click("切换至虚构企业演示")
            expect(body).to_contain_text("此时暂无可见变化")
            click("返回原组合")
            click("使用示例持仓")
            expect(body).to_contain_text("尚未计算")
            expect(button("导出 JSON")).to_have_count(0)
            capture("preview")
            click("确认并计算")
            expect(body).to_contain_text("100,000.00")
            capture("overview")
            if width == 1440:
                page.set_viewport_size({"width": 760, "height": 900})
                capture("at760")
                assert (
                    page.locator(".fl .pair").evaluate(
                        "el=>getComputedStyle(el).gridTemplateColumns.split(' ').length"
                    )
                    == 1
                )
                page.set_viewport_size({"width": 1440, "height": 900})
            first = page.locator(".fl summary").first
            first.focus()
            page.keyboard.press("Enter")
            expect(page.locator(".fl details[open]")).to_have_count(1)
            assert download("导出 JSON", "full")["market_value"] == "100000"
            click("比较持仓调整前后")
            click("加载示例假设")
            expect(page.get_by_label("转移金额 (USD)")).to_have_value("6000")
            click("比较两个方案")
            expect(body).to_contain_text("少损失 600.00")
            expect(body).to_contain_text("QQQ 的 -15% − NVDA 的 -25%")
            capture("scenario")
            if width == 390:
                page.set_viewport_size({"width": 320, "height": 700})
                capture("scenario320")
                page.set_viewport_size({"width": 390, "height": 844})
            result = download("导出试算 JSON", "scenario")
            assert (
                result["a"]["end_value"],
                result["b"]["end_value"],
                result["difference"],
            ) == ("89800", "90400", "600")
            click("修改假设")
            expect(button("导出试算 JSON")).to_have_count(0)
            page.get_by_label("转移金额 (USD)").fill("0")
            click("比较两个方案")
            expect(body).to_contain_text("差额为 0")
            expect(body).to_contain_text("持仓未调整")
            assert download("导出试算 JSON", "zero")["difference"] == "0"
            click("返回持仓")
            click("投资日志")
            expect(body).to_contain_text("虚构企业 · DEMO-A")
            click("推进演示时间")
            expect(body).to_contain_text("38%")
            capture("events")
            click("返回原组合")
            expect(body).to_contain_text("100,000.00")
            click("更换价格快照")
            page.get_by_text("缺 BND 价格", exact=True).click()
            expect(body).to_contain_text("价格覆盖 4 / 5")
            expect(button("导出 JSON")).to_have_count(0)
            click("确认并计算")
            expect(body).to_contain_text("85,000.00")
            capture("partial")
            part = download("导出 JSON", "missing_price")
            assert (
                part["market_value"] is None and part["priced_market_value"] == "85000"
            )
            click("情景试算")
            expect(body).to_contain_text("暂时无法比较")
            expect(button("导出试算 JSON")).to_have_count(0)
            click("返回持仓")
            click("导入持仓")
            page.get_by_text("完整价格", exact=True).click()
            expect(body).to_contain_text("价格覆盖 5 / 5")
            upload((ROOT / "fixtures" / "positions_missing_bnd_cost.csv").read_bytes())
            expect(body).to_contain_text("缺 BND 成本")
            click("确认并计算")
            expect(body).to_contain_text("79,700.00")
            missing = download("导出 JSON", "missing_cost")
            assert missing["unrealized_pnl"] is None
            click("导入持仓")
            upload((ROOT / "fixtures" / "positions_demo.csv").read_bytes())
            expect(body).not_to_contain_text("缺 BND 成本")
            upload(b"bad,headers\ninvalid,csv")
            expect(page.locator('[data-testid="stAlert"]')).to_be_visible()
            expect(button("确认并计算")).to_have_count(0)
            expect(page.get_by_text("CSV 需要哪些列？", exact=True)).to_be_visible()
            expect(button("导出 JSON")).to_have_count(0)
            click("清空")
            expect(button("清空")).to_have_count(0)
            expect(page.get_by_text("CSV 需要哪些列？", exact=True)).to_be_visible()
            expect(button("确认并计算")).to_have_count(0)
            upload(
                b"symbol,asset_type,quantity,average_cost,currency,market\nBND,ETF,1,30,USD,US\n"
            )
            expect(body).to_contain_text("价格覆盖 1 / 1")
            page.get_by_text("缺 BND 价格", exact=True).click()
            expect(body).to_contain_text("价格覆盖 0 / 1")
            click("确认并计算")
            expect(body).to_contain_text("暂无可用价格")
            assert download("导出 JSON", "unpriced")["priced_market_value"] is None
            click("清空持仓")
            expect(button("导出 JSON")).to_have_count(0)
            assert not errors
        except Exception:
            print(body.inner_text()[:1200])
            page.screenshot(path=out / "failure.png")
            raise
        finally:
            browser.close()
