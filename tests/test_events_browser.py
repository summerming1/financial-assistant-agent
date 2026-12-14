"""FOLIO_EVENT_E2E=1 python -m pytest -q tests/test_events_browser.py"""

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

import pytest

pytestmark = pytest.mark.skipif(os.getenv("FOLIO_EVENT_E2E") != "1", reason="Opt-in local Chromium test")


@pytest.fixture(scope="module")
def event_url(tmp_path_factory):
    root = Path(__file__).resolve().parents[1]
    script = tmp_path_factory.mktemp("demo") / "app.py"
    script.write_text(
        "from folio.events_ui import render_events\n"
        "import streamlit as st\n"
        "render_events(journal_enabled='facts' not in st.query_params)\n",
        encoding="utf-8",
    )
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        port = server.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            str(script),
            "--server.address=127.0.0.1",
            "--server.headless=true",
            "--browser.gatherUsageStats=false",
            f"--server.port={port}",
        ],
        cwd=root,
        env={**os.environ, "PYTHONPATH": str(root)},
    )
    try:
        for _ in range(100):
            try:
                with urlopen(url + "/_stcore/health", timeout=1) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(0.1)
        else:
            pytest.fail("Local Streamlit failed to start")
        yield url
    finally:
        process.terminate()
        process.wait(timeout=10)


@pytest.mark.parametrize("width", [1440, 390])
def test_event_review_flow(event_url, width):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=os.getenv("FOLIO_CHROMIUM") or None)
        page = browser.new_page(viewport={"width": width, "height": 844})
        page.set_default_timeout(8000)
        page.goto(event_url)
        body = page.locator("body")

        def click(label):
            page.get_by_role("button", name=label, exact=True).click()

        def download(label):
            with page.expect_download() as info:
                click(label)
            return json.loads(info.value.path().read_bytes())

        expect(body).to_contain_text("此时暂无可见变化")
        assert download("下载当时证据")["current"] is None
        click("记录我的判断")
        note = "<script>bad()</script> [恶意链接](https://invalid.invalid)"
        page.get_by_label("为什么关注").fill(note)
        click("保存判断")
        expect(body).to_contain_text("已保存判断")
        expect(body).to_contain_text(note)
        assert page.locator('a[href*="invalid.invalid"]').count() == 0
        click("推进演示时间")
        expect(body).to_contain_text("已触发 · 待复核")
        click("核对原文")
        expect(body).to_contain_text("SIM-A-2026-Q3-1")
        assert download("下载当时证据")["current"]["value"] == "38"
        click("返回变化列表")
        click("重新检查")
        click("重新检查")
        click("继续观察")
        expect(body).to_contain_text("继续观察 · 复查日")
        assert len(download("导出日志 JSON")["history"]) == 1
        click("推进演示时间")
        expect(body).to_contain_text("原事实已更正，条件不再满足")
        assert download("下载当时证据")["current"]["value"] == "41"
        logged = download("导出日志 JSON")
        assert [event["new"] for event in logged["history"]] == ["38", "41"]
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        page.get_by_text("只读回看", exact=True).click()
        expect(body).to_contain_text("历史查看时点")
        page.get_by_role("combobox").click()
        page.get_by_role("option", name="2026-10-21 09:09 UTC").click()
        expect(body).to_contain_text("下降 4 个百分点")
        expect(body).not_to_contain_text("41%")
        assert download("下载当时证据")["current"]["value"] == "38"
        assert page.get_by_text("导出日志 JSON").count() == 0
        page.get_by_text("只读回看", exact=True).click()
        expect(body).to_contain_text("原事实已更正")
        assert logged == download("导出日志 JSON")
        click("导入日志")
        page.locator("input[type=file]").set_input_files(
            {"name": "bad.json", "mimeType": "application/json", "buffer": b"{}"}
        )
        expect(body).to_contain_text("来源核对失败")
        click("取消导入")
        assert logged == download("导出日志 JSON")
        page.reload()
        expect(body).to_contain_text("此时暂无可见变化")
        click("从本地导入日志")
        page.locator("input[type=file]").set_input_files(
            {
                "name": "log.json",
                "mimeType": "application/json",
                "buffer": json.dumps(logged).encode(),
            }
        )
        expect(body).to_contain_text("已重算本地资料")
        click("确认导入日志")
        expect(body).to_contain_text("导入记录")
        assert logged == download("导出日志 JSON")
        click("修改判断")
        page.get_by_label("为什么关注").fill("新判断")
        click("保存判断")
        expect(body).to_contain_text("历史判断 v1")
        assert len(download("导出日志 JSON")["versions"]) == 2
        click("结束跟踪")
        expect(body).to_contain_text("已结束跟踪")
        page.goto(event_url + "?facts=1")
        expect(body).to_contain_text("此时暂无可见变化")
        assert page.get_by_text("记录我的判断").count() == 0
        browser.close()
