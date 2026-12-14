"""Offline disclosure cutoffs and independent expected values."""

import json
from dataclasses import replace

import pytest

from folio.events import DOCUMENTS, EVENTS, evidence_json, snapshot

BEFORE = "2026-10-20T12:03:00Z"
FIRST = "2026-10-20T12:05:00Z"
LAST = "2026-10-21T09:10:00Z"
prior, first, correction = EVENTS


@pytest.mark.parametrize(
    "at,value,quarter,revision",
    [
        (BEFORE, None, None, None),
        (FIRST, "38", "-4", None),
        ("2026-10-21T09:09:59Z", "38", "-4", None),
        (LAST, "41", "-1", "3"),
        ("2026-10-21T17:10:00+08:00", "41", "-1", "3"),
    ],
)
def test_as_of_before_all_views_and_exports(at, value, quarter, revision):
    result = snapshot(at)
    assert result["baseline"]["value"] == "42"
    assert (result["current"] or {}).get("value") == value
    assert result["quarter_delta"] == quarter
    assert result["revision_delta"] == revision
    raw = evidence_json(result).decode()
    assert json.loads(raw) == result
    if value is None:
        assert "38" not in raw and "DEMO-A-Q3" not in raw
    if revision is None:
        assert "41" not in raw and correction.document_id not in raw and "更正" not in raw
    else:
        assert [x["value"] for x in result["versions"]] == ["38", "41"]
        assert "毛利率为 41%" in result["current"]["text"]


def test_no_name_or_etf_inference_and_time_must_be_known():
    assert snapshot(LAST, holdings=["甲公司", "QQQ", "DEMO-B"])["current"] is None
    for event in (
        replace(first, asset_id="DEMO-B"),
        replace(first, available_at=None),
        replace(first, published_at=None),
        replace(first, available_at="2026-10-19"),
        replace(first, published_at="2026-10-21T09:15:00Z"),
    ):
        assert snapshot(LAST, events=(prior, event))["current"] is None


@pytest.mark.parametrize("at", [None, "", "2026-10-20", "2026-10-20T12:05:00"])
def test_naive_times_refused(at):
    with pytest.raises(ValueError):
        snapshot(at)


def test_source_missing_or_wrong_or_revisions_in_conflict():
    for bad in (
        replace(first, location=None),
        replace(first, value=None),
        replace(first, basis="单体"),
        replace(first, document_id=prior.document_id),
        replace(first, unit="元"),
        replace(first, metric="净利率"),
    ):
        view = snapshot(LAST, events=(prior, bad))
        assert view["state"] == "unknown"
        assert view["current"] is None and view["quarter_delta"] is None
    assert snapshot(LAST, documents={})["state"] == "unknown"
    assert (
        snapshot(
            LAST,
            documents={k: v for k, v in DOCUMENTS.items() if k != prior.document_id},
        )["quarter_delta"]
        is None
    )
    assert snapshot(LAST, events=(prior, correction))["current"] is None
    assert snapshot(LAST, events=EVENTS + (replace(first, value="45"),))["current"] is None
    assert snapshot(LAST, events=(prior, first, replace(correction, supersedes="wrong")))["current"] is None


def test_out_of_order_exact_duplicates_and_expiration():
    assert snapshot(LAST, events=(correction, first, correction, prior, first)) == snapshot(LAST)
    assert snapshot("2027-10-21T09:10:00Z")["state"] == "expired"
    assert snapshot(LAST, events=())["state"] == "none"


def test_a_substring_is_not_a_holding_and_boolean_is_not_a_revision():
    assert snapshot(LAST, holdings="SIM-DEMO-A-ETF")["current"] is None
    assert snapshot(LAST, events=(prior, replace(first, revision=True)))["current"] is None
    assert snapshot(LAST, events=(prior, first, replace(correction, revision="2")))["state"] == "unknown"
