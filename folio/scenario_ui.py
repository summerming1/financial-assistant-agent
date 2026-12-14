"""A comparison is immutable until the user explicitly returns to editing."""

import streamlit as st

from .display import comparison, fmt
from .scenario import (
    ALGORITHM_VERSION,
    EXAMPLE_SHOCKS,
    can_use_example_transfer,
    compare,
)
from .valuation import export_json

s = st.session_state


def _review():
    s.pop("scenario_result", None)


def _edited():
    s.example_loaded = False


def _form(report):
    symbols = [row["symbol"] for row in report["rows"]]
    values = {r["symbol"]: r["market_value"] for r in report["rows"]}
    draft = s.setdefault("scenario_form", {})
    possible = can_use_example_transfer(report)
    if st.button("加载示例假设"):
        draft.clear()
        draft.update({f"shock_{k}": EXAMPLE_SHOCKS[k] for k in symbols})
        draft.update(
            move=possible,
            src="NVDA" if possible else None,
            dst="QQQ" if possible else None,
            transfer="6000" if possible else "0",
            zero=False,
        )
        for k, v in draft.items():
            s[f"sc_{k}"] = v
        s.example_loaded = True
    if not possible:
        st.caption(
            "示例只填入已持有资产的冲击。未同时持有 NVDA、QQQ 或转出资金不足，不自动代换资产。"
        )

    def widget(render, key, label, default, **kwargs):
        name = f"sc_{key}"
        if name not in s:
            s[name] = draft.get(key, default)
        value = render(label, key=name, on_change=_edited, **kwargs)
        draft[key] = value
        return value

    with st.container(border=True):
        st.subheader("1　设定价格冲击")
        st.caption("输入 -10 表示下跌 10%。允许 −100% 到 +1000%，最多 4 位小数。")
        cols = st.columns(len(symbols))
        shocks = {}
        for col, symbol in zip(cols, symbols):
            with col:
                shocks[symbol] = widget(
                    st.text_input,
                    "shock_" + symbol,
                    symbol + " (%)",
                    "",
                    max_chars=12,
                    placeholder="待填",
                )
        zero = widget(st.checkbox, "zero", "其余按 0%", False)
    with st.container(border=True):
        st.subheader("2　调整方案 B")
        st.caption(
            "A 保留当前持仓。B 只在已持有的两项资产之间转移等额市值，两边总资本相同。"
        )
        src, dst, amount = None, None, "0"
        if len(symbols) >= 2 and widget(st.toggle, "move", "转移部分市值", False):
            left, center, right = st.columns(3)
            with left:
                src = widget(
                    st.selectbox,
                    "src",
                    "转出",
                    None,
                    options=symbols,
                    index=None,
                    placeholder="选择资产",
                )
            with center:
                dst = widget(
                    st.selectbox,
                    "dst",
                    "转入",
                    None,
                    options=symbols,
                    index=None,
                    placeholder="选择资产",
                )
            with right:
                amount = widget(
                    st.text_input, "transfer", "转移金额 (USD)", "0", max_chars=42
                )
            if src and dst:
                st.caption(
                    f"转出前 {src} 市值 {fmt(values[src])}　·　转入前 {dst} 市值 {fmt(values[dst])}"
                )
        else:
            st.caption("当前不转移，方案 B 与 A 的持仓相同。")
    if st.button("比较两个方案", type="primary"):
        try:
            if draft.get("move") and not (src and dst):
                raise ValueError("请明确选择转出和转入的资产。")
            source = "example" if s.get("example_loaded") else "user_assumptions"
            s.scenario_result = compare(
                report, shocks, src, dst, amount, source=source, zero_rest=zero
            )
        except ValueError as error:
            st.error(str(error))
        else:
            st.rerun()


def render_scenario(report, on_return):
    st.title("情景试算")
    st.caption(
        f"自定假设　·　{report['valuation_date']}　·　合成快照 {report['source']}　·　当前资本 {fmt(report['market_value'])} USD"
    )
    if report["missing_prices"]:
        st.warning(
            "缺 "
            + "、".join(report["missing_prices"])
            + " 价格，暂时无法比较。请返回持仓更换快照。"
        )
    else:
        result = s.get("scenario_result")
        if result and (
            result["base_fingerprint"] != report["input_fingerprint"]
            or result["algorithm_version"] != ALGORITHM_VERSION
        ):
            _review()
            result = None
        if result is None:
            _form(report)
        else:
            origin = "示例假设" if result["source"] == "example" else "用户自定假设"
            move = (
                f"{result['from_symbol']} → {result['to_symbol']} · {fmt(result['amount'])} USD"
                if result["from_symbol"]
                else "持仓未调整"
            )
            st.write(move)
            st.html(comparison(result))
            st.caption(
                f"{origin}　·　{result['created_at']}　·　{result['algorithm_version']}"
            )
            with st.container(horizontal=True):
                st.button("修改假设", type="primary", on_click=_review)
                st.download_button(
                    "导出试算 JSON",
                    export_json(result),
                    "scenario.json",
                    "application/json",
                    on_click="ignore",
                )
    st.caption(
        "只在你给出的假设下成立。单期静态试算，忽略税费、交易摩擦与后续价格路径，不会修改原持仓。"
    )
    st.button("返回持仓", on_click=on_return)
