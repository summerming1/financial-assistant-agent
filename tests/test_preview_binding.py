"""Use an isolated session and stand-in fixture reader; never change checked-in data."""

from pathlib import Path

from streamlit.testing.v1 import AppTest

from folio import valuation

APP = Path(__file__).resolve().parents[1] / "app.py"


def click(page, label):
    next(b for b in page.button if b.label == label).click().run()
    assert not page.exception


def test_confirm_after_local_quote_change_requires_a_second_look(monkeypatch):
    page = AppTest.from_file(str(APP)).run()
    click(page, "使用示例持仓")
    fixture = valuation.fixture

    def replacement(name):
        raw = fixture(name)
        return (
            raw.replace(b"SPY,700,", b"SPY,701,") if name == "prices_demo.csv" else raw
        )

    monkeypatch.setattr(valuation, "fixture", replacement)
    click(page, "确认并计算")
    assert "valuation" not in page.session_state
    assert any("重新核对" in msg.value for msg in page.warning)
    click(page, "确认并计算")
    assert page.session_state["valuation"]["market_value"] == "100050"


def test_missing_price_file_shows_recovery_instead_of_previous_valuation(monkeypatch):
    page = AppTest.from_file(str(APP)).run()
    click(page, "使用示例持仓")
    click(page, "确认并计算")
    assert "valuation" in page.session_state
    fixture = valuation.fixture

    def absent(name):
        if name.startswith("prices_"):
            raise ValueError("本机缺少示例文件，请检查安装。")
        return fixture(name)

    monkeypatch.setattr(valuation, "fixture", absent)
    page.run()
    assert not page.exception and "valuation" not in page.session_state
    assert any("缺少示例文件" in msg.value for msg in page.error)
    monkeypatch.setattr(valuation, "fixture", fixture)
    page.run()
    assert "valuation" not in page.session_state
    click(page, "确认并计算")
    assert page.session_state["valuation"]["market_value"] == "100000"


def test_portfolio_remains_independent_of_optional_modules(monkeypatch):
    monkeypatch.setenv("FOLIO_SCENARIOS", "0")
    monkeypatch.setenv("FOLIO_EVENTS", "0")
    page = AppTest.from_file(str(APP)).run()
    click(page, "使用示例持仓")
    click(page, "确认并计算")
    assert page.session_state["valuation"]["market_value"] == "100000"
    assert not {"比较持仓调整前后", "情景试算", "投资日志"}.intersection(
        b.label for b in page.button
    )


def test_exhausted_journal_can_be_downloaded_but_no_edits_or_advances():
    from folio.journal import MAX_ACTIONS, Journal

    book = Journal()
    for _ in range(MAX_ACTIONS):
        book.save("关注成本变化", "<", "40", "2026-10-20")
    page = AppTest.from_file(str(APP)).run()
    page.session_state["demo_book"] = book
    click(page, "切换至虚构企业演示")
    assert any("日志已满" in msg.value for msg in page.warning)
    assert any("已到复查日" in msg.value for msg in page.warning)
    assert not {"修改判断", "推进演示时间", "结束跟踪"}.intersection(
        b.label for b in page.button
    )
    assert "导出日志 JSON" in [b.label for b in page.get("download_button")]
