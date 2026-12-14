"""Small, script-free views. All calculation inputs stay outside HTML."""

from decimal import ROUND_HALF_UP, Context, Decimal, localcontext
from html import escape

COLORS = {
    "SPY": "#085749",
    "QQQ": "#439a82",
    "NVDA": "#86c7aa",
    "BND": "#e1aa57",
    "GLD": "#95aac5",
}


def fmt(v, *, pct=False, sign=False):
    if v is None:
        return "—"
    with localcontext(Context(prec=96, rounding=ROUND_HALF_UP)):
        x = Decimal(v) * (100 if pct else 1)
        if x and abs(x) < Decimal("0.005"):
            return (
                ("−" if x < 0 else "+" if sign else "") + "<0.01" + ("%" if pct else "")
            )
        return (f"{x:+,.2f}" if sign and x else f"{x:,.2f}") + ("%" if pct else "")


def signed(v, *, pct=False):
    color = "" if v is None or Decimal(v) == 0 else "gain" if Decimal(v) > 0 else "loss"
    return f'<span class="{color}">{escape(fmt(v, sign=True, pct=pct))}</span>'


def preview_rows(r):
    blocks = []
    for row in r["rows"]:
        blocks.append(f"""<div><b>{escape(row["symbol"])} · {escape(row["asset_type"])}</b>
        数量　{escape(row["quantity"])}<br>成本　{escape(row["average_cost"] or "缺失")}<br>
        单价　{escape(row["close"] or "缺价")}<br><small>{escape(row["market"])} / {escape(row["currency"])}</small></div>""")
    return (
        '<div class="fl card"><div class="head">核对持仓<small>尚未计算 · USD</small></div><div class="preview">'
        + "".join(blocks)
        + "</div></div>"
    )


def allocation(r):
    if r["missing_prices"]:
        return f"""<div class="head">持仓权重</div><p>缺少 {escape("、".join(r["missing_prices"]))} 价格</p>
        <small>无法计算完整市值和权重。请切换到完整价格，重新确认持仓。</small>"""
    with localcontext(Context(prec=96)):
        rows = sorted(
            r["rows"], key=lambda row: (-Decimal(row["market_value"]), row["symbol"])
        )
        segments, legend, start = [], [], Decimal(0)
        for row in rows:
            symbol = row["symbol"]
            color = COLORS[symbol]
            end = start + Decimal(row["weight"]) * 100
            segments.append(f"{color} {start:.8f}% {end:.8f}%")
            start = end
            legend.append(f"""<div><i class="dot" style="background:{color}"></i>{escape(symbol)}
                <b>{escape(fmt(row["weight"], pct=True))}</b></div>""")
    return f"""<div class="head">持仓权重<small>按市值排序</small></div><div class="mix">
        <div class="ring" aria-hidden="true" style="background:conic-gradient({",".join(segments)})">
        <span>{len(rows)}<small>项持仓</small></span></div><div class="legend">{"".join(legend)}</div></div>"""


def overview(r):
    partial = bool(r["missing_prices"])
    title = (
        ("已定价小计" if r["priced_count"] else "暂无可用价格") if partial else "总市值"
    )
    val = r["priced_market_value"] if partial else r["market_value"]
    cost_label = "已知成本小计" if r["missing_costs"] else "总成本"
    profit = r["unrealized_pnl"]
    msg = "未实现盈亏　" + signed(profit)
    if profit is None:
        msg += "　价格或成本不完整"
    elif r["unrealized_pnl_over_cost"] is not None:
        msg += (
            "（"
            + signed(r["unrealized_pnl_over_cost"], pct=True)
            + "）<small>／成本</small>"
        )
    else:
        msg += "　成本为零，比例未知"
    alerts = "".join(
        '<div class="note">' + escape(v) + "</div>" for v in r["limitations"][2:]
    )
    summary = f"""<div class="fl">{alerts}<div class="pair"><div class="card hero">
        <div><small>{title} · USD</small><div class="big">{escape(fmt(val))}</div><div>{msg}</div></div>
        <div class="trail"><div><small>{cost_label}</small><b>{escape(fmt(r["known_cost_basis"]))}</b></div>
        <div><small>前三大权重</small><b>{escape(fmt(r["top_3_weight"], pct=True))}</b></div>
        <div><small>价格覆盖</small><b>{r["priced_count"]} / {r["positions"]}</b></div></div>
        </div><div class="card">{allocation(r)}</div></div>"""
    details = []
    for row in r["rows"]:
        sym = row["symbol"]
        unit = escape(row["average_cost"] or "缺失")
        price = escape(row["close"] or "缺失")
        cost = escape(row["cost_basis"] or "未知")
        qty = escape(row["quantity"])
        asset = escape(row["asset_type"])
        details.append(f"""<details><summary class="line">
        <span class="symbol"><i class="dot" style="background:{COLORS[sym]}"></i><b>{escape(sym)}</b><small>{asset}</small></span>
        <span>{qty}</span><span>{unit}</span><span>{price}</span>
        <b>{escape(fmt(row["market_value"]))}</b><span>{escape(fmt(row["weight"], pct=True))}</span>
        {signed(row["unrealized_pnl"])}</summary>
        <div class="info">{asset} · US / USD　数量 {qty}　单位成本 {unit}　总成本 {cost}　合成价格 {price}</div></details>""")
    return (
        summary
        + """<div class="card"><div class="head">持仓明细<small>展开查看原始精度 · USD</small></div>
        <div class="line labels"><span>资产</span><span>数量</span><span>单位成本</span><span>合成价格</span>
        <span>市值</span><span>权重</span><span>未实现盈亏</span></div>"""
        + "".join(details)
        + "</div></div>"
    )


def comparison(result):
    d = Decimal(result["difference"])
    a, b = [Decimal(result[k]["impact"]) for k in ("a", "b")]
    absolute = d.copy_abs()
    amt = escape(format(absolute, "f") if 0 < absolute < Decimal("0.01") else fmt(absolute))
    if not d:
        verdict = "两方案期末值相同，差额为 0 美元"
    elif max(a, b) < 0:
        verdict = f"B 比 A {'少' if d > 0 else '多'}损失 {amt} 美元，两者均为亏损"
    else:
        verdict = f"B 的期末值比 A {'高' if d > 0 else '低'} {amt} 美元"
    notes = []
    if not result["from_symbol"]:
        notes.append("持仓未调整，A 与 B 的市值分配相同。")
    elif not d:
        notes.append("转出和转入的两项冲击相同，转移市值不改变期末总额。")
    else:
        rates = {r["symbol"]: r["shock_pct"] for r in result["rows"]}
        src, dst = result["from_symbol"], result["to_symbol"]
        notes.append(f"差额 = {result['amount']} ×（{dst} 的 {rates[dst]}% − {src} 的 {rates[src]}%）。")
    if filled := result.get("zero_filled_symbols"):
        notes.append("未填按 0% 计算的资产为 " + "、".join(filled) + "。")
    notes.append("差额按未舍入金额计算，页面金额通常显示到分。")
    explanation = "<br>".join(escape(note) for note in notes)
    blocks, effects = [], []
    for key, name in (("a", "A · 当前持仓"), ("b", "B · 调整草案")):
        s = result[key]
        floor = min(Decimal(row["impact_" + key]) for row in result["rows"])
        lowest = ("损失最大　" + "、".join(s["worst_symbols"])) if floor < 0 else "没有单项出现损失"
        blocks.append(f"""<div class="card"><small>{name}</small><div class="score">{signed(s["impact"])}
        <small>（{signed(s["rate"], pct=True)}）</small></div>期末值　<b>{escape(fmt(s["end_value"]))}</b>
        <br><small>{escape(lowest)}</small></div>""")
    for row in result["rows"]:
        effects.append(f"""<div class="effect"><span>{escape(row["symbol"])}</span>
        <span><small>冲击</small>{escape(row["shock_pct"])}%</span>
        <span><small>A 市值</small>{escape(fmt(row["value_a"]))}</span><span><small>B 市值</small>{escape(fmt(row["value_b"]))}</span>
        <span><small>A 影响</small>{signed(row["impact_a"])}</span><span><small>B 影响</small>{signed(row["impact_b"])}</span>
        <span><small>差额贡献</small><b>{signed(row["difference"])}</b></span></div>""")
    return f"""<div class="fl"><div class="head">在这些假设下，{verdict}</div>
    <div class="pair twins">{"".join(blocks)}</div><div class="card"><div class="head">差额从哪里来<small>USD · B − A</small></div>
    <p>{explanation}</p>{"".join(effects)}</div></div>"""
