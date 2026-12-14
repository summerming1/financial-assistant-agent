"""Parse a synthetic snapshot, preview it, then value it only after confirmation."""

import csv
import hashlib
import io
import json
import re
from collections.abc import Iterator
from datetime import date
from decimal import ROUND_HALF_UP, Context, Decimal, localcontext
from pathlib import Path

ALGORITHM_VERSION = "valuation_v1"
ASSETS = {"SPY": "ETF", "QQQ": "ETF", "GLD": "ETF", "BND": "ETF", "NVDA": "stock"}
POSITION_FIELDS = (
    "symbol",
    "asset_type",
    "quantity",
    "average_cost",
    "currency",
    "market",
)
PRICE_FIELDS = ("symbol", "close", "currency", "effective_date", "source")
FIXTURES = frozenset(
    {
        "positions_demo.csv",
        "positions_missing_bnd_cost.csv",
        "prices_demo.csv",
        "prices_missing_bnd.csv",
    }
)
AMOUNT = re.compile(r"[0-9]{1,12}(?:\.[0-9]{1,8})?")
SOURCE = "SYNTHETIC_FIXTURE"


def fixture(name: str) -> bytes:
    """The expected report is intentionally outside the runtime allowlist."""
    if name not in FIXTURES:
        raise ValueError("仅可加载内置持仓和价格示例。")
    try:
        return (Path(__file__).resolve().parents[1] / "fixtures" / name).read_bytes()
    except OSError:
        raise ValueError("本机缺少示例文件，请检查安装。") from None


def fingerprint(positions_bytes: bytes, prices_bytes: bytes) -> str:
    """Identity changes even when a differently encoded upload has the same name."""
    digest = hashlib.sha256(ALGORITHM_VERSION.encode("ascii"))
    for content in (positions_bytes, prices_bytes):
        digest.update(hashlib.sha256(content).digest())
    return digest.hexdigest()


def export_json(report: dict) -> bytes:
    return json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2).encode(
        "utf-8"
    )


def decimal_text(value: Decimal | None) -> str | None:
    """Non-exponential strings, without context-dependent normalize() rounding."""
    if value is None:
        return None
    if value.is_zero():
        return "0"
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _records(
    raw: bytes, fields: tuple[str, ...], label: str
) -> Iterator[tuple[int, dict]]:
    if not isinstance(raw, bytes) or not raw:
        raise ValueError(f"{label}文件为空，请选择 UTF-8 CSV。")
    if len(raw) > 1024 * 1024:
        raise ValueError(f"{label}文件不能超过 1 MiB。")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError(f"{label}文件编码有误，请另存为 UTF-8 CSV。") from None
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        header = [item.strip(" \t") for item in next(reader, [])]
        if len(header) != len(fields) or set(header) != set(fields):
            raise ValueError(
                f"{label}第 1 行表头错误，每列必须恰好出现一次。应有 {', '.join(fields)}。"
            )
        found = False
        for line, cells in enumerate(reader, 2):
            if line > 1001:
                raise ValueError(f"{label}最多支持 1000 行数据。")
            if len(cells) != len(fields):
                raise ValueError(
                    f"{label}第 {line} 行列数有误，应有 {len(fields)} 列。"
                )
            for key, cell in zip(header, cells, strict=True):
                # Validate before Unicode case folding (e.g. U+017F uppercases to S).
                if not cell.isascii() or not cell.strip(" \t").isprintable():
                    raise ValueError(
                        f"{label}第 {line} 行 {key} 只能使用半角英文、数字或规定符号。"
                    )
            found = True
            yield line, dict(zip(header, (v.strip(" \t") for v in cells), strict=True))
        if not found:
            raise ValueError(f"{label}只有表头，请至少填写一行。")
    except csv.Error:
        raise ValueError(
            f"{label}第 {reader.line_num} 行 CSV 格式有误，请核对引号和字段长度。"
        ) from None


def _number(raw: str, location: str, *, allow_zero: bool = False) -> str:
    if not AMOUNT.fullmatch(raw):
        raise ValueError(
            f"{location} 请输入非负十进制数，整数最多 12 位，小数最多 8 位。"
        )
    if not allow_zero and Decimal(raw).is_zero():
        raise ValueError(f"{location} 必须大于零。")
    return raw


def _assets(
    raw: bytes, fields: tuple[str, ...], label: str
) -> Iterator[tuple[str, dict]]:
    seen = {}
    for line, row in _records(raw, fields, label):
        location = f"{label}第 {line} 行"
        symbol = row["symbol"].upper()
        if symbol not in ASSETS:
            raise ValueError(
                f"{location} symbol 当前演示未覆盖，请使用 SPY、QQQ、NVDA、GLD 或 BND。"
            )
        if symbol in seen:
            raise ValueError(
                f"{location} symbol 与第 {seen[symbol]} 行重复，请合并后再导入。"
            )
        if row["currency"].upper() != "USD":
            raise ValueError(f"{location} currency 仅支持 USD。")
        row.update(symbol=symbol, currency="USD")
        seen[symbol] = line
        yield location, row


def _prices(raw: bytes) -> tuple[str, dict[str, str]]:
    as_of = None
    quotes = {}
    for location, row in _assets(raw, PRICE_FIELDS, "价格"):
        day = row["effective_date"]
        try:
            if date.fromisoformat(day).isoformat() != day:
                raise ValueError
        except ValueError:
            raise ValueError(
                f"{location} effective_date 请填有效日期，格式为 YYYY-MM-DD。"
            ) from None
        if as_of is not None and day != as_of:
            raise ValueError(f"{location} effective_date 与快照其他报价日期不一致。")
        if row["source"] != SOURCE:
            raise ValueError(f"{location} source 仅支持内置合成价格来源 {SOURCE}。")
        as_of = day
        quotes[row["symbol"]] = _number(row["close"], f"{location} close")
    return as_of, quotes


def preview(positions_bytes: bytes, prices_bytes: bytes) -> dict:
    """Parse and join inputs. No account totals, weights or P&L exist at this stage."""
    as_of, quotes = _prices(prices_bytes)
    rows = []
    for location, row in _assets(positions_bytes, POSITION_FIELDS, "持仓"):
        symbol = row["symbol"]
        if row["market"].upper() != "US":
            raise ValueError(f"{location} market 仅支持 US。")
        if row["asset_type"].upper() != ASSETS[symbol].upper():
            raise ValueError(
                f"{location} asset_type 当前演示未覆盖该类型，{symbol} 应填 {ASSETS[symbol]}。"
            )
        cost = row["average_cost"]
        rows.append(
            {
                "symbol": symbol,
                "market": "US",
                "currency": "USD",
                "asset_type": ASSETS[symbol],
                "quantity": _number(row["quantity"], f"{location} quantity"),
                "average_cost": _number(
                    cost, f"{location} average_cost", allow_zero=True
                )
                if cost
                else None,
                "close": quotes.get(symbol),
            }
        )
    missing_prices = sorted(row["symbol"] for row in rows if row["close"] is None)
    missing_costs = sorted(row["symbol"] for row in rows if row["average_cost"] is None)
    return {
        "input_fingerprint": fingerprint(positions_bytes, prices_bytes),
        "algorithm_version": ALGORITHM_VERSION,
        "currency": "USD",
        "valuation_date": as_of,
        "source": SOURCE,
        "positions": len(rows),
        "priced_count": len(rows) - len(missing_prices),
        "missing_prices": missing_prices,
        "missing_costs": missing_costs,
        "rows": rows,
    }


def _limitations(report: dict, total_cost: Decimal | None) -> list[str]:
    reasons = [
        "合成价格演示，不代表当日真实市场。",
        "没有交易流水，无法计算实际历史回报。",
    ]
    if report["missing_prices"]:
        symbols = "、".join(report["missing_prices"])
        reasons.append(f"缺 {symbols} 价格，无法计算总市值、持仓权重和完整盈亏。")
    if report["missing_costs"]:
        symbols = "、".join(report["missing_costs"])
        reasons.append(f"缺 {symbols} 成本，无法计算完整成本和完整盈亏。")
    if total_cost == 0:
        reasons.append("完整成本为零，无法计算按成本计的盈亏率。")
    return reasons


def evaluate(positions_bytes: bytes, prices_bytes: bytes) -> dict:
    """Use the exact submitted inputs, never a mutable or rounded preview object."""
    report = preview(positions_bytes, prices_bytes)
    values, costs = {}, []
    # Two 20-digit operands, five holdings and a final division. Never inherit
    # an application's short global Decimal precision or round the intermediate sums.
    with localcontext(Context(prec=80, rounding=ROUND_HALF_UP)):
        for row in report["rows"]:
            quantity = Decimal(row["quantity"])
            value = cost = pnl = None
            if row["close"] is not None:
                value = quantity * Decimal(row["close"])
                values[row["symbol"]] = value
            if row["average_cost"] is not None:
                cost = quantity * Decimal(row["average_cost"])
                costs.append(cost)
            if value is not None and cost is not None:
                pnl = value - cost
            row.update(
                market_value=decimal_text(value),
                cost_basis=decimal_text(cost),
                unrealized_pnl=decimal_text(pnl),
                weight=None,
            )
        priced = sum(values.values()) if values else None
        known = sum(costs) if costs else None
        total = None if report["missing_prices"] else priced
        basis = None if report["missing_costs"] else known
        profit = total - basis if total is not None and basis is not None else None
        rate = profit / basis if profit is not None and basis > 0 else None
        top_three = None
        if total is not None:
            for row in report["rows"]:
                row["weight"] = decimal_text(values[row["symbol"]] / total)
            leaders = sorted(values, key=lambda symbol: (-values[symbol], symbol))[:3]
            top_three = sum(values[symbol] for symbol in leaders) / total
        return {
            **report,
            "schema_version": "portfolio_v1",
            "fixture_type": "synthetic_not_market_data",
            "market_value": decimal_text(total),
            "priced_market_value": decimal_text(priced),
            "known_cost_basis": decimal_text(known),
            "total_cost_basis": decimal_text(basis),
            "unrealized_pnl": decimal_text(profit),
            "unrealized_pnl_over_cost": decimal_text(rate),
            "top_3_weight": decimal_text(top_three),
            "historical_actual_portfolio_return": None,
            "limitations": _limitations(report, basis),
        }
