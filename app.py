"""Run locally with python -m streamlit run app.py."""

import os
from pathlib import Path

import streamlit as st

from folio.display import overview, preview_rows
from folio.valuation import (
    ALGORITHM_VERSION,
    evaluate,
    export_json,
    fingerprint,
    fixture,
    preview,
)

st.set_page_config(page_title="Folio · 我的持仓", layout="wide")
st.html(Path(__file__).parent / "folio" / "style.css")
s = st.session_state
s.setdefault("section", "我的持仓")
s.setdefault("upload_epoch", 0)
s.setdefault("pricing", "完整价格")
s.setdefault("positions_data", None)


def navigate(name="我的持仓"):
    s.section = name


def invalidate():
    for key in ("valuation", "scenario_result", "scenario_form", "example_loaded"):
        s.pop(key, None)
    navigate()


def change_input(data, label, *, replace_widget=False):
    invalidate()
    s.positions_data = data
    s.input_label = label
    if replace_widget:
        s.upload_epoch += 1


def upload_changed(key):
    upload = s.get(key)
    change_input(upload.getvalue() if upload is not None else None, "本地 CSV")


def snapshot_changed():
    invalidate()
    s.pricing = s.snapshot_select


def clear_portfolio():
    change_input(None, "", replace_widget=True)
    s.pricing = "完整价格"
    s.pop("snapshot_select", None)


def review_again():
    invalidate()
    s.upload_epoch += 1


def choose_example():
    change_input(fixture("positions_demo.csv"), "示例持仓", replace_widget=True)


def show_source(report):
    st.caption(
        f"{report['valuation_date']}　·　合成价格演示　·　{report['source']}　·　"
        f"价格覆盖 {report['priced_count']} / {report['positions']}　·　USD"
    )


def preview_screen(prices):
    st.title("我的持仓")
    st.caption(
        "导入持仓，用固定的合成价格核对市值和未实现盈亏。仅在本机会话处理，请勿上传账户凭据。"
    )
    key = f"upload_{s.upload_epoch}"
    with st.container(border=True):
        st.file_uploader(
            "选择本地 CSV", type=["csv"], key=key, on_change=upload_changed, args=(key,)
        )
        with st.container(horizontal=True, vertical_alignment="center"):
            st.button("使用示例持仓", on_click=choose_example)
            for name, label in [
                ("positions_demo.csv", "下载示例 CSV"),
                ("positions_missing_bnd_cost.csv", "下载缺成本示例"),
            ]:
                st.download_button(
                    label,
                    fixture(name),
                    name,
                    "text/csv",
                    type="tertiary",
                    on_click="ignore",
                )
        st.caption(
            "US / USD　·　支持 SPY、QQQ、NVDA、GLD 和 BND。上传文件需为 UTF-8，最多 1 MiB。"
        )
    if s.positions_data is None:
        with st.expander("CSV 需要哪些列？"):
            st.code(
                "symbol,asset_type,quantity,average_cost,currency,market\nSPY,ETF,50,605.42,USD,US",
                language=None,
            )
            st.write(
                "每项资产一行。单位成本未知时留空，不能用 0 代替。NVDA 的类型填 stock，其他四项填 ETF。"
            )
        return
    if "snapshot_select" not in s:
        s.snapshot_select = s.pricing
    st.radio(
        "价格快照",
        ["完整价格", "缺 BND 价格"],
        horizontal=True,
        key="snapshot_select",
        on_change=snapshot_changed,
    )
    try:
        draft = preview(s.positions_data, prices)
    except ValueError as error:
        st.error(str(error))
        st.button("清空", on_click=clear_portfolio)
        return
    st.caption(f"当前输入为{s.input_label}　·　合成价格演示，不代表当日真实市场。")
    show_source(draft)
    st.html(preview_rows(draft))
    if draft["missing_prices"]:
        st.warning(
            "缺 "
            + "、".join(draft["missing_prices"])
            + " 价格，仅能显示已定价部分，完整市值和权重未知。"
        )
    if draft["missing_costs"]:
        st.warning(
            "缺 " + "、".join(draft["missing_costs"]) + " 成本，无法计算完整盈亏。"
        )
    with st.container(horizontal=True):
        if st.button("确认并计算", type="primary"):
            s.valuation = evaluate(s.positions_data, prices)
            st.rerun()
        st.button("取消并清空", on_click=clear_portfolio)


def positions_screen(report):
    with st.container(horizontal=True, vertical_alignment="center"):
        st.title("我的持仓", width="stretch")
        st.download_button(
            "导出 JSON",
            export_json(report),
            "portfolio.json",
            "application/json",
            on_click="ignore",
        )
        st.button("导入持仓", type="primary", on_click=review_again)
    show_source(report)
    st.html(overview(report))
    with st.container(horizontal=True, vertical_alignment="center"):
        st.button("更换价格快照", on_click=review_again)
        st.button("清空持仓", type="tertiary", on_click=clear_portfolio)
    with st.expander("计算方式与使用限制"):
        st.write(
            "市值为数量乘合成单价，未实现盈亏为市值减持仓成本，盈亏率以完整成本为分母。"
            "前三大按市值排序，同额按代码升序。显示值独立四舍五入，下载保留精度。"
        )
        for note in report["limitations"]:
            st.write(note)
        st.caption(
            f"估值算法 {report['algorithm_version']} · 输入指纹 {report['input_fingerprint']}"
        )


def main():
    prices = fixture(
        "prices_demo.csv" if s.pricing == "完整价格" else "prices_missing_bnd.csv"
    )
    report = s.get("valuation")
    if report and (
        s.positions_data is None
        or report["algorithm_version"] != ALGORITHM_VERSION
        or report["input_fingerprint"] != fingerprint(s.positions_data, prices)
    ):
        invalidate()
        report = None
    pages = ["我的持仓"]
    if report and os.getenv("FOLIO_SCENARIOS", "1") != "0":
        pages.append("情景试算")
    journal_enabled = os.getenv("FOLIO_JOURNAL", "1") != "0"
    if os.getenv("FOLIO_EVENTS", "1") != "0":
        pages.append("投资日志" if journal_enabled else "事件事实")
    if s.section not in pages:
        navigate()
    with st.container(horizontal=True, vertical_alignment="center", key="mast"):
        st.html(
            '<div class="fl logo"><span class="glyph"><i></i><i></i><i></i></span>'
            "Folio <small>本地工作区</small></div>",
            width="stretch",
        )
        if report:
            with st.container(horizontal=True, width="content", key="tools", gap="xsmall"):
                for name in pages:
                    st.button(
                        name,
                        type="primary" if name == s.section else "tertiary",
                        on_click=navigate,
                        args=(name,),
                    )
    if s.section in ("投资日志", "事件事实"):
        from folio.events_ui import render_events

        st.title(s.section)
        render_events(journal_enabled=journal_enabled, on_return=navigate)
    elif report is None:
        preview_screen(prices)
        if len(pages) > 1:
            st.button(
                "切换至虚构企业演示",
                type="tertiary",
                on_click=navigate,
                args=(pages[-1],),
            )
    elif s.section == "情景试算":
        from folio.scenario_ui import render_scenario

        render_scenario(report, navigate)
    else:
        positions_screen(report)
    st.divider()
    st.caption(
        "仅供本地演示，使用合成数据。内容保留在当前会话中，刷新或断开连接可能丢失，请及时下载。"
    )


main()
