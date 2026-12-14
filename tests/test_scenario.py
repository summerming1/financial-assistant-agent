"""Scenario values are conditional arithmetic, never historical returns."""

import copy
import json
from datetime import datetime
from decimal import Decimal, localcontext
from fractions import Fraction
from random import Random

import pytest

from folio.scenario import EXAMPLE_SHOCKS, can_use_example_transfer, compare
from folio.valuation import evaluate, export_json, fixture

RATES = {"SPY": "-10", "QQQ": "-15", "NVDA": "-25", "GLD": "5", "BND": "2"}
HEADER = b"symbol,asset_type,quantity,average_cost,currency,market\n"


@pytest.fixture
def report():
    return evaluate(fixture("positions_demo.csv"), fixture("prices_demo.csv"))


def test_example_report(report):
    before = copy.deepcopy(report)
    assert can_use_example_transfer(report)
    result = compare(report, EXAMPLE_SHOCKS, "NVDA", "QQQ", "6000", source="example")
    assert report == before
    assert result["base_fingerprint"] == report["input_fingerprint"]
    assert (
        result["algorithm_version"]
        and result["created_at"]
        and result["source"] == "example"
    )
    assert result["a"]["impact"] == "-10200"
    assert result["b"]["impact"] == "-9600"
    assert result["a"]["rate"] == "-0.102"
    assert result["b"]["rate"] == "-0.096"
    assert result["a"]["end_value"] == "89800"
    assert result["b"]["end_value"] == "90400"
    assert result["difference"] == "600"
    assert set(result["a"]["worst_symbols"]) == {"QQQ", "NVDA"}
    assert result["b"]["worst_symbols"] == ["QQQ"]
    expected = {
        "SPY": ("-3500", "-3500", "0"),
        "QQQ": ("-3750", "-4650", "-900"),
        "NVDA": ("-3750", "-2250", "1500"),
        "GLD": ("500", "500", "0"),
        "BND": ("300", "300", "0"),
    }
    for row in result["rows"]:
        assert row["shock_pct"] == RATES[row["symbol"]]
        assert (row["impact_a"], row["impact_b"], row["difference"]) == expected[
            row["symbol"]
        ]
    assert sum(Decimal(row["value_b"]) for row in result["rows"]) == 100000
    assert json.loads(export_json(result)) == result


def test_cost_not_required_for_scenario():
    report = evaluate(
        fixture("positions_missing_bnd_cost.csv"), fixture("prices_demo.csv")
    )
    assert compare(report, RATES)["a"]["end_value"] == "89800"


def test_missing_price_blocks_scenario():
    report = evaluate(fixture("positions_demo.csv"), fixture("prices_missing_bnd.csv"))
    assert not can_use_example_transfer(report)
    with pytest.raises(ValueError, match="价格"):
        compare(report, RATES)


@pytest.mark.parametrize(
    "rows",
    [
        b"SPY,ETF,50,650,USD,US\nGLD,ETF,40,230,USD,US",
        b"NVDA,stock,39,140,USD,US\nQQQ,ETF,1,480,USD,US",
        b"NVDA,stock,100,140,USD,US\nSPY,ETF,50,650,USD,US",
    ],
)
def test_no_silent_replacement_when_example_transfer_unavailable(rows):
    report = evaluate(HEADER + rows, fixture("prices_demo.csv"))
    assert not can_use_example_transfer(report)
    a, b = [row["symbol"] for row in report["rows"]]
    with pytest.raises(ValueError):
        compare(report, {a: RATES[a], b: RATES[b]}, a, b, "6000", source="example")


def test_origin_of_modified_example_must_be_user(report):
    with pytest.raises(ValueError):
        compare(report, {**RATES, "BND": "0"}, source="example")
    result = compare(report, {**RATES, "BND": "0"})
    assert result["source"] == "user_assumptions"


def test_no_transfer_single_asset_and_full_loss():
    report = evaluate(HEADER + b"GLD,ETF,1.1,,USD,US", fixture("prices_demo.csv"))
    result = compare(report, {"GLD": "-100"})
    assert result["a"] == result["b"]
    assert result["a"]["rate"] == "-1"
    assert result["a"]["end_value"] == result["difference"] == "0"


def test_positive_and_explicit_zero(report):
    result = compare(report, {"SPY": "+10", "BND": " "}, zero_rest=True)
    assert result["a"]["impact"] == "3500"
    assert result["a"]["end_value"] == "103500"
    assert result["a"]["rate"] == "0.035"
    assert result["a"] == result["b"]
    assert result["rows"][-1]["shock_pct"] == "0"


@pytest.mark.parametrize(
    "bad",
    [
        "",
        " ",
        "NaN",
        "Inf",
        "-100.01",
        "1000.1",
        "1e-5",
        "0.00001",
        "１０",
        None,
        1,
        1.1,
        True,
    ],
)
def test_bad_assumption(report, bad):
    with pytest.raises(ValueError, match="BND"):
        compare(report, {**RATES, "BND": bad})


def test_missing_or_extra_symbols(report):
    with pytest.raises(ValueError):
        compare(report, {"SPY": "-10"})
    with pytest.raises(ValueError):
        compare(report, {**RATES, "UNKNOWN": "0"}, zero_rest=True)


@pytest.mark.parametrize(
    ("src", "dst", "amount"),
    [
        ("NVDA", "QQQ", "15000.0000000000000001"),
        ("NVDA", "NVDA", "1"),
        ("NVDA", "OTHER", "1"),
        ("OTHER", "QQQ", "1"),
        (None, None, "1"),
        ("SPY", None, "0"),
        ("SPY", "BND", "-1"),
        ("SPY", "QQQ", "Not a number"),
        ("SPY", "QQQ", "1e2"),
        ("SPY", "QQQ", 1.2),
        ("SPY", "BND", "１"),
    ],
)
def test_invalid_transfer(report, src, dst, amount):
    with pytest.raises(ValueError):
        compare(report, RATES, src, dst, amount)


def test_allow_exact_full_transfer_of_fractional_position():
    data = HEADER + b"SPY,ETF,0.00000001,,USD,US\nQQQ,ETF,1,,USD,US"
    report = evaluate(data, fixture("prices_demo.csv"))
    with localcontext() as ctx:
        ctx.prec = 4
        result = compare(
            report, {"SPY": "-10.0001", "QQQ": "0"}, "SPY", "QQQ", "0.000007"
        )
    assert result["rows"][0]["value_b"] == "0"
    assert result["rows"][1]["value_b"] == "500.000007"
    assert result["a"]["impact"] == "-0.000000700007"
    assert result["difference"] == "0.000000700007"


def test_reject_inconsistent_baseline(report):
    report["rows"][0]["market_value"] = "35001"
    with pytest.raises(ValueError):
        compare(report, RATES)


def test_repeatable_utc_export_and_zero_policy(report):
    when = datetime.fromisoformat("2026-12-14T12:00:00+08:00")
    first = compare(report, {}, zero_rest=True, created_at=when)
    again = compare(report, {}, zero_rest=True, created_at=when)
    assert first["created_at"] == "2026-12-14T04:00:00+00:00"
    assert first["valuation_date"] == "2026-12-10"
    assert export_json(first) == export_json(again)
    assert first["a"]["rate"] == "0"
    assert first["a"]["end_value"] == "100000"
    assert first["b"]["worst_symbols"] == sorted(RATES)
    with pytest.raises(ValueError):
        compare(report, {}, zero_rest="False")
    with pytest.raises(ValueError):
        compare(report, RATES, created_at=when.replace(tzinfo=None))


@pytest.mark.parametrize(
    ("p", "q", "out"),
    [
        ("-100", "1000", "35000"),
        ("0.0013", "-0.0037", "0.0000000000000001"),
        ("-15.22", "-15.22", "1"),
        ("13.55", "-80", "1965.03"),
    ],
)
def test_difference_matches_rational_calculation(report, p, q, out):
    result = compare(report, {"SPY": p, "QQQ": q}, "SPY", "QQQ", out, zero_rest=True)
    expected = Fraction(out) * (Fraction(q) - Fraction(p)) / 100
    assert Fraction(result["difference"]) == expected
    assert (
        Fraction(result["b"]["end_value"]) - Fraction(result["a"]["end_value"])
        == expected
    )


def test_wrong_source_cannot_label_assumptions_as_quotes(report):
    with pytest.raises(ValueError):
        compare(report, RATES, source="SYNTHETIC_FIXTURE")


def test_generated_portfolios_against_exact_fractions():
    """A reproducible independent oracle for both valuation and scenario results."""
    rng = Random(20261214)
    prices = fixture("prices_demo.csv")
    close = {"SPY": 700, "QQQ": 500, "NVDA": 150, "GLD": 250, "BND": 75}

    def hundredths(value):
        return f"{value // 100}.{value % 100:02d}"

    for trial in range(1000):
        symbols = rng.sample(list(close), rng.randrange(2, 6))
        units = {key: hundredths(rng.randrange(1, 10**14)) for key in symbols}
        costs = {key: hundredths(rng.randrange(0, 10**14)) for key in symbols}
        rows = []
        for key in symbols:
            kind = "stock" if key == "NVDA" else "ETF"
            rows.append(f"{key},{kind},{units[key]},{costs[key]},USD,US")
        data = evaluate(HEADER + "\n".join(rows).encode(), prices)
        values = {key: Fraction(units[key]) * close[key] for key in symbols}
        capital = sum(values.values())
        basis = sum(Fraction(units[key]) * Fraction(costs[key]) for key in symbols)
        top = sum(sorted(values.values(), reverse=True)[:3]) / capital
        assert Fraction(data["market_value"]) == capital, trial
        assert Fraction(data["unrealized_pnl"]) == capital - basis, trial
        assert abs(Fraction(data["top_3_weight"]) - top) < Fraction(1, 10**77), trial

        src, dst = rng.sample(symbols, 2)
        shift = hundredths(rng.randint(0, int(values[src] * 100)))
        rates = {key: str(rng.randint(-100, 1000)) for key in symbols}
        result = compare(data, rates, src, dst, shift)
        delta = Fraction(shift) * (Fraction(rates[dst]) - Fraction(rates[src])) / 100
        initial = capital + sum(
            Fraction(rates[key]) * values[key] / 100 for key in symbols
        )
        assert Fraction(result["a"]["end_value"]) == initial, trial
        assert Fraction(result["b"]["end_value"]) == initial + delta, trial
        assert Fraction(result["difference"]) == delta, trial


def test_offsetting_row_errors_do_not_pass_just_because_capital_matches(report):
    report["rows"][0]["market_value"] = "34000"
    report["rows"][1]["market_value"] = "26000"
    with pytest.raises(ValueError, match="市值"):
        compare(report, RATES)


def test_explicit_zero_distinct_from_filled_zero_and_zero_move(report):
    result = compare(
        report, {"SPY": "0", "QQQ": " "}, "SPY", "BND", "0.00", zero_rest=True
    )
    assert result["zero_filled_symbols"] == ["BND", "GLD", "NVDA", "QQQ"]
    assert result["from_symbol"] is None and result["to_symbol"] is None
    assert result["a"] == result["b"]
    from folio.display import comparison

    assert "持仓未调整" in comparison(result)
    assert "未填按 0%" in comparison(result)


def test_equal_shocks_with_nonzero_transfer_are_explained(report):
    from folio.display import comparison

    result = compare(
        report, {"SPY": "-10", "BND": "-10"}, "SPY", "BND", "100", zero_rest=True
    )
    assert "两项冲击相同" in comparison(result)
    assert result["difference"] == "0"


def test_tiny_difference_is_computed_before_display_rounding(report):
    from folio.display import comparison

    result = compare(report, {"SPY": "-1"}, "SPY", "BND", "0.01", zero_rest=True)
    assert result["difference"] == "0.0001"
    assert "0.0001 美元" in comparison(result)
