"""Known examples are calculated independently of Folio's implementation."""

import json
from decimal import Decimal, localcontext
from pathlib import Path

import pytest

from folio.valuation import evaluate, export_json, fingerprint, fixture, preview

HEADER = "symbol,asset_type,quantity,average_cost,currency,market\n"


def holdings(*rows):
    return (HEADER + "\n".join(rows)).encode()


@pytest.fixture
def positions():
    return fixture("positions_demo.csv")


@pytest.fixture
def prices():
    return fixture("prices_demo.csv")


def test_preview_has_no_computed_amounts(positions, prices):
    draft = preview(positions, prices)
    assert draft["positions"] == draft["priced_count"] == 5
    assert draft["source"] == "SYNTHETIC_FIXTURE"
    assert draft["valuation_date"] == "2026-12-10"
    assert draft["missing_prices"] == draft["missing_costs"] == []
    assert draft["rows"][0] == {
        "symbol": "SPY",
        "asset_type": "ETF",
        "quantity": "50",
        "average_cost": "650",
        "currency": "USD",
        "market": "US",
        "close": "700",
    }
    assert "market_value" not in draft
    assert all("weight" not in row for row in draft["rows"])
    assert draft["input_fingerprint"] == fingerprint(positions, prices)
    assert draft["input_fingerprint"] != fingerprint(positions, prices + b" ")
    assert draft["input_fingerprint"] != fingerprint(positions + b" ", prices)
    assert draft["input_fingerprint"] != fingerprint(
        positions, fixture("prices_missing_bnd.csv")
    )


def test_complete_export(positions, prices):
    result = evaluate(positions, prices)
    payload = export_json(result)
    assert json.loads(payload) == result
    assert payload == export_json(evaluate(positions, prices))
    expected = json.loads(
        (Path(__file__).parents[1] / "fixtures/expected_demo.json").read_text(),
        parse_float=Decimal,
    )
    assert result["input_fingerprint"] == fingerprint(positions, prices)
    assert result["schema_version"] == "portfolio_v1"
    assert result["algorithm_version"]
    for key in (
        "currency",
        "fixture_type",
        "valuation_date",
        "positions",
        "historical_actual_portfolio_return",
    ):
        assert result[key] == expected[key]
    assert result["market_value"] == result["priced_market_value"] == "100000"
    assert result["known_cost_basis"] == result["total_cost_basis"] == "95000"
    assert result["unrealized_pnl"] == "5000"
    assert result["top_3_weight"] == "0.75"
    assert abs(Decimal(result["unrealized_pnl_over_cost"]) - Decimal(1) / 19) < Decimal(
        "1e-20"
    )
    assert "scenario_for_v0_2_only" not in result
    assert result["limitations"]
    values = {
        "SPY": ("35000", "32500", "2500"),
        "QQQ": ("25000", "24000", "1000"),
        "NVDA": ("15000", "14000", "1000"),
        "GLD": ("10000", "9200", "800"),
        "BND": ("15000", "15300", "-300"),
    }
    assert {row["symbol"] for row in result["rows"]} == values.keys()
    for row in result["rows"]:
        assert (
            row["market_value"],
            row["cost_basis"],
            row["unrealized_pnl"],
        ) == values[row["symbol"]]
        assert Decimal(row["weight"]) == expected["weights"][row["symbol"]]


def test_reordered_bom_and_fractional_quantity(prices):
    data = (
        "\ufeffmarket,symbol,asset_type,average_cost,quantity,currency\r\n"
        ' us ," nVdA ",STOCK, 120.005 ,0.5, usd \r\n'
    ).encode()
    result = evaluate(data, prices)
    assert result["market_value"] == "75"
    assert result["total_cost_basis"] == "60.0025"
    assert result["unrealized_pnl"] == "14.9975"
    assert result["top_3_weight"] == result["rows"][0]["weight"] == "1"
    assert result["rows"][0]["symbol"] == "NVDA"


def test_exact_even_under_short_decimal_context(prices):
    data = holdings("SPY,ETF,999999999999.99999999,999999999999.99999999,USD,US")
    with localcontext() as ctx:
        ctx.prec = 5
        result = evaluate(data, prices)
    assert result["market_value"] == "699999999999999.999993"
    assert result["total_cost_basis"] == "999999999999999999980000.0000000000000001"
    assert result["unrealized_pnl"] == "-999999999299999999980000.0000070000000001"


def test_missing_price_is_not_zero(positions):
    result = evaluate(positions, fixture("prices_missing_bnd.csv"))
    assert result["priced_count"] == 4
    assert result["priced_market_value"] == "85000"
    assert result["total_cost_basis"] == "95000"
    assert result["missing_prices"] == ["BND"]
    for key in (
        "market_value",
        "top_3_weight",
        "unrealized_pnl",
        "unrealized_pnl_over_cost",
    ):
        assert result[key] is None
    assert all(row["weight"] is None for row in result["rows"])
    assert result["rows"][-1]["cost_basis"] == "15300"
    assert result["rows"][-1]["unrealized_pnl"] is None


def test_missing_cost_preserves_weight(prices):
    result = evaluate(fixture("positions_missing_bnd_cost.csv"), prices)
    assert result["known_cost_basis"] == "79700"
    assert result["missing_costs"] == ["BND"]
    assert result["rows"][-1]["weight"] == "0.15"
    assert result["market_value"] == "100000"
    assert result["top_3_weight"] == "0.75"
    assert result["total_cost_basis"] is result["unrealized_pnl"] is None
    assert result["unrealized_pnl_over_cost"] is None


def test_all_missing_and_zero_are_distinct(prices):
    result = evaluate(holdings("BND,ETF,1,,USD,US"), fixture("prices_missing_bnd.csv"))
    assert result["priced_count"] == 0
    assert result["priced_market_value"] is result["known_cost_basis"] is None
    assert result["missing_costs"] == result["missing_prices"] == ["BND"]
    result = evaluate(holdings("BND,ETF,1,0,USD,US"), prices)
    assert result["known_cost_basis"] == result["total_cost_basis"] == "0"
    assert result["unrealized_pnl"] == "75"
    assert result["unrealized_pnl_over_cost"] is None
    assert any("零" in reason for reason in result["limitations"])


def test_nonoverlapping_missing_values():
    result = evaluate(
        holdings("SPY,ETF,0.01,,USD,US", "BND,ETF,1,80,USD,US"),
        fixture("prices_missing_bnd.csv"),
    )
    assert result["known_cost_basis"] == "80"
    assert result["priced_market_value"] == "7"
    assert result["total_cost_basis"] is result["market_value"] is None
    assert result["missing_prices"] == ["BND"]
    assert result["missing_costs"] == ["SPY"]


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"\xff",
        HEADER.encode(),
        b"symbol,symbol\nSPY,SPY",
        b"x,asset_type,quantity,average_cost,currency,market\nSPY,ETF,2,1,USD,US",
        (HEADER.rstrip() + ",x\nSPY,ETF,2,1,USD,US,extra").encode(),
        holdings("SPY,ETF,2,1,USD"),
        holdings("SPY,ETF,2,1,USD,US,extra"),
        holdings('"SPY,ETF,2,1,USD,US'),
        holdings('SPY,ETF,"2"x,1,USD,US'),
        holdings("SPY,ETF,0,1,USD,US"),
        holdings("SPY,ETF,-2,1,USD,US"),
        holdings("SPY,ETF,2,-1,USD,US"),
        holdings("SPY,ETF,2,1,EUR,US"),
        holdings("SPY,ETF,2,1,USD,CA"),
        holdings("SPY,stock,2,1,USD,US"),
        holdings("X,ETF,2,1,USD,US"),
        holdings("ſpy,ETF,2,1,USD,US"),
        holdings("SPY,ETF,２,1,USD,US"),
        holdings("SPY,ETF,2,1,UſD,US"),
        holdings("NVDA,ſtock,1,1,USD,US"),
        holdings("SPY,ETF,2,1,USD,Uſ"),
        holdings("SPY,ETF,1234567890123,1,USD,US"),
        holdings("SPY,ETF,1,0.000000001,USD,US"),
        holdings("SPY,ETF,,1,USD,US"),
        holdings("SPY,ETF,NaN,1,USD,US"),
        holdings("SPY,ETF,1,Inf,USD,US"),
        holdings("SPY,ETF,1e9,1,USD,US"),
        holdings("SPY,ETF,1,2_000,USD,US"),
        holdings("SPY,ETF,1,1,USD,US\x00"),
    ],
)
def test_reject_invalid_input(data, prices):
    with pytest.raises(ValueError):
        preview(data, prices)


def test_upload_limit(prices):
    with pytest.raises(ValueError, match="1 MiB"):
        preview(b" " * (1024 * 1024 + 1), prices)


def test_error_mentions_line_and_field(prices):
    with pytest.raises(ValueError, match=r"2.*quantity"):
        preview(holdings("SPY,ETF,0,2,USD,US"), prices)
    with pytest.raises(ValueError) as exc:
        preview(holdings("SPY,ETF,2,2,USD,US", " spy ,EtF,1,1,USD,US"), prices)
    assert all(item in str(exc.value) for item in ["2", "3", "symbol"])


@pytest.mark.parametrize(
    ("old", "bad"),
    [
        (b"BND,", b"spy,"),
        (b"75,", b"-3,"),
        (b"75,", b"0,"),
        (b"75,", b"NaN,"),
        (b"75,", b"1e5,"),
        (b"75,", b","),
        (b"USD", b"EUR"),
        (b"2026-12-10", b"2026-12-11"),
        (b"2026-12-10", b"2026-02-29"),
        (b"2026-12-10", b"20261210"),
        (b"SYNTHETIC_FIXTURE", b""),
        (b"SYNTHETIC_FIXTURE", b"OTHER"),
    ],
)
def test_invalid_snapshot_rejected_even_for_unheld_instrument(prices, old, bad):
    with pytest.raises(ValueError):
        preview(holdings("QQQ,ETF,1,,USD,US"), prices.replace(old, bad, 1))


def test_read_only_fixture_names():
    for name in ("../README.md", "expected_demo.json", "prices_unknown.csv"):
        with pytest.raises(ValueError):
            fixture(name)
