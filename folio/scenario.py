"""Single-period conditional changes on an already valued synthetic portfolio."""

import re
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Context, Decimal, localcontext

from .valuation import ALGORITHM_VERSION as VALUATION_VERSION
from .valuation import AMOUNT, ASSETS, SOURCE, decimal_text

ALGORITHM_VERSION = "scenario_v1.1"
EXAMPLE_SHOCKS = {"SPY": "-10", "QQQ": "-15", "NVDA": "-25", "GLD": "5", "BND": "2"}
PERCENT = re.compile(r"[+-]?[0-9]{1,4}(?:\.[0-9]{1,4})?")
TRANSFER = re.compile(r"[0-9]{1,25}(?:\.[0-9]{1,16})?")


def _baseline(report: dict) -> dict[str, Decimal]:
    """Only accept an in-session valuation. No portfolio file import or repricing."""
    if (
        report.get("schema_version") != "portfolio_v1"
        or report.get("algorithm_version") != VALUATION_VERSION
        or report.get("fixture_type") != "synthetic_not_market_data"
        or report.get("source") != SOURCE
        or report.get("currency") != "USD"
        or not report.get("input_fingerprint")
        or not report.get("valuation_date")
    ):
        raise ValueError("请先确认当前合成价格快照并完成估值。")
    if report["missing_prices"] or not report["market_value"]:
        raise ValueError("价格覆盖不完整，请更换价格快照并重新确认。")
    rows = report.get("rows")
    if not isinstance(rows, list) or not rows or len(rows) > len(ASSETS):
        raise ValueError("请重新核对持仓明细。")
    values = {}
    for row in rows:
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("symbol"), str)
            or row["symbol"] not in ASSETS
            or row["symbol"] in values
            or any(
                not isinstance(row.get(k), str) or not AMOUNT.fullmatch(row[k])
                for k in ("quantity", "close")
            )
        ):
            raise ValueError("请重新核对持仓明细与价格。")
        value = Decimal(row["quantity"]) * Decimal(row["close"])
        if row.get("market_value") != decimal_text(value):
            raise ValueError(f"{row['symbol']} 市值与数量、价格不一致，请重新估值。")
        values[row["symbol"]] = value
    if (
        len(values) != report["positions"]
        or len(values) != report["priced_count"]
        or any(v <= 0 for v in values.values())
        or decimal_text(sum(values.values())) != report["market_value"]
    ):
        raise ValueError("已确认快照的持仓与总市值不一致，请重新估值。")
    return values


def can_use_example_transfer(report: dict) -> bool:
    """Never substitute arbitrary holdings when NVDA or QQQ is absent."""
    with localcontext(Context(prec=80, rounding=ROUND_HALF_UP)):
        try:
            values = _baseline(report)
        except ValueError:
            return False
        return "QQQ" in values and values.get("NVDA", 0) >= 6000


def _rates(shocks: dict, values: dict, zero_rest: bool) -> dict[str, Decimal]:
    if not isinstance(shocks, dict) or not shocks.keys() <= values.keys():
        raise ValueError("只能为当前持仓设置冲击。")
    if type(zero_rest) is not bool:
        raise ValueError("请明确选择是否将未填项目按 0% 计算。")
    rates = {}
    for symbol in values:
        text = shocks.get(symbol, "")
        if not isinstance(text, str) or not text.isascii():
            raise ValueError(f"{symbol} 冲击请填写百分数文本。")
        text = text.strip(" \t")
        if not text and zero_rest:
            text = "0"
        if not text:
            raise ValueError(f"请填写 {symbol} 冲击，或明确选择其余按 0%。")
        if not PERCENT.fullmatch(text) or not -100 <= Decimal(text) <= 1000:
            raise ValueError(f"{symbol} 冲击范围为 -100% 至 1000%，小数最多 4 位。")
        rates[symbol] = Decimal(text)
    return rates


def _draft(
    values: dict, src: str | None, dst: str | None, amount: str
) -> tuple[dict, Decimal]:
    if not isinstance(amount, str) or not TRANSFER.fullmatch(amount.strip(" \t")):
        raise ValueError("转移金额请输入非负十进制数，整数最多 25 位，小数最多 16 位。")
    moved = Decimal(amount.strip(" \t"))
    draft = values.copy()
    if src is None and dst is None and moved == 0:
        return draft, moved
    if src not in values or dst not in values:
        raise ValueError("转出与转入均需选择当前持仓。")
    if src == dst:
        raise ValueError("转出与转入请选不同资产。")
    if moved > values[src]:
        raise ValueError(f"转移金额超过 {src} 持仓市值。")
    draft[src] -= moved
    draft[dst] += moved
    return draft, moved


def _summary(changes: dict[str, Decimal], capital: Decimal) -> dict:
    impact = sum(changes.values())
    worst = min(changes.values())
    return {
        "impact": decimal_text(impact),
        "rate": decimal_text(impact / capital),
        "end_value": decimal_text(capital + impact),
        "worst_symbols": sorted(
            key for key, value in changes.items() if value == worst
        ),
    }


def compare(
    report: dict,
    shocks: dict[str, str],
    from_symbol: str | None = None,
    to_symbol: str | None = None,
    amount: str = "0",
    *,
    source: str = "user_assumptions",
    zero_rest: bool = False,
    created_at: datetime | None = None,
) -> dict:
    """A is unchanged. B redistributes dollars, with identical shocks on both sides.

    Input rates are percentages, e.g. '-10'. Only the rate returned in the A/B
    summaries is a ratio. The creation timestamp is distinct from the price date.
    """
    if source not in ("example", "user_assumptions"):
        raise ValueError("请注明假设来自示例或用户输入。")
    when = datetime.now(UTC) if created_at is None else created_at
    if not isinstance(when, datetime) or when.utcoffset() is None:
        raise ValueError("试算时间必须包含时区。")

    with localcontext(Context(prec=80, rounding=ROUND_HALF_UP)):
        values = _baseline(report)
        rates = _rates(shocks, values, zero_rest)
        draft, moved = _draft(values, from_symbol, to_symbol, amount)
        if source == "example":
            exact_rates = all(
                rate == Decimal(EXAMPLE_SHOCKS[key]) for key, rate in rates.items()
            )
            exact_move = moved == 0 or (
                from_symbol == "NVDA" and to_symbol == "QQQ" and moved == 6000
            )
            if not exact_rates or not exact_move:
                raise ValueError("已修改示例，请将假设来源改为用户输入。")

        capital = sum(values.values())
        rows, a, b = [], {}, {}
        for symbol, value in values.items():
            ratio = rates[symbol] / 100
            a[symbol] = value * ratio
            b[symbol] = draft[symbol] * ratio
            rows.append(
                {
                    "symbol": symbol,
                    "shock_pct": decimal_text(rates[symbol]),
                    "value_a": decimal_text(value),
                    "value_b": decimal_text(draft[symbol]),
                    "impact_a": decimal_text(a[symbol]),
                    "impact_b": decimal_text(b[symbol]),
                    "difference": decimal_text((draft[symbol] - value) * ratio),
                }
            )
        difference = sum(b.values()) - sum(a.values())
        if capital != sum(draft.values()) or difference != sum(
            Decimal(r["difference"]) for r in rows
        ):
            raise ValueError("两方案的总资本或分项差额不一致，请重新检查。")
        return {
            "schema_version": "scenario_v1",
            "algorithm_version": ALGORITHM_VERSION,
            "base_fingerprint": report["input_fingerprint"],
            "base_algorithm_version": report["algorithm_version"],
            "valuation_date": report["valuation_date"],
            "price_source": report["source"],
            "fixture_type": report["fixture_type"],
            "currency": report["currency"],
            "source": source,
            "created_at": when.astimezone(UTC).isoformat(timespec="seconds"),
            "zero_rest": zero_rest,
            "capital": decimal_text(capital),
            "zero_filled_symbols": sorted(
                k for k in values if not shocks.get(k, "").strip(" \t")
            ),
            "from_symbol": from_symbol if moved else None,
            "to_symbol": to_symbol if moved else None,
            "amount": decimal_text(moved),
            "a": _summary(a, capital),
            "b": _summary(b, capital),
            "difference": decimal_text(difference),
            "rows": rows,
            "limitations": [
                "只在你给出的假设下成立。使用同一合成价格快照和总资本。",
                "未计手续费、税及交易执行影响。试算不代表实际回报或预测。",
            ],
        }
