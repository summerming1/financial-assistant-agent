"""Small, point-in-time projection of an isolated synthetic disclosure series."""

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

ASSET = "DEMO-A"
CLOCK = ("2026-10-20T12:03:00Z", "2026-10-20T12:05:00Z", "2026-10-21T09:10:00Z")
REVIEW_TIMES = (*CLOCK[:2], "2026-10-21T09:09:00Z", CLOCK[2])


def _read_evidence():
    path = Path(__file__).resolve().parents[1] / "fixtures" / "demo_documents.json"
    try:
        docs = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return docs if isinstance(docs, dict) else {}


DOCUMENTS = _read_evidence()


@dataclass(frozen=True)
class Fact:
    event_id: str
    revision: int
    period: str
    value: str | None
    document_id: str
    location: str | None
    published_at: str | None
    available_at: str | None
    supersedes: str | None = None
    status: str = "initial"
    asset_id: str = ASSET
    metric: str = "毛利率"
    basis: str = "季度合并口径"
    unit: str = "%"


EVENTS = (
    Fact(
        "DEMO-A-Q2",
        1,
        "2026-Q2",
        "42",
        "SIM-A-2026-Q2-1",
        "2026 第二季度合成报告，第 2 页，合并毛利率表",
        "2026-07-20T12:00:00Z",
        "2026-07-20T12:05:00Z",
    ),
    Fact(
        "DEMO-A-Q3",
        1,
        "2026-Q3",
        "38",
        "SIM-A-2026-Q3-1",
        "2026 第三季度合成报告初稿，第 2 页，合并毛利率表",
        "2026-10-20T12:00:00Z",
        CLOCK[1],
    ),
    Fact(
        "DEMO-A-Q3",
        2,
        "2026-Q3",
        "41",
        "SIM-A-2026-Q3-2",
        "2026 第三季度合成报告更正稿，第 1 页，更正说明第 1 段",
        "2026-10-21T09:00:00Z",
        CLOCK[2],
        supersedes="DEMO-A-Q3@1",
        status="corrected",
    ),
)


def instant(value: str) -> datetime:
    if not isinstance(value, str) or "T" not in value:
        raise ValueError("时点需要日期、时间与时区。")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("时点缺少时区。")
    return parsed.astimezone(UTC)


def _utc(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def _verified(event, documents, visible):
    # Only the three catalogued disclosures are in scope. A same-name company,
    # other metric basis or changed source cannot substitute for this evidence.
    if event not in EVENTS:
        return None
    doc = documents.get(event.document_id)
    if not isinstance(doc, dict) or doc != DOCUMENTS.get(event.document_id):
        return None
    if (
        doc.get("location") != event.location
        or not isinstance(doc.get("text"), str)
        or f"毛利率为 {event.value}%" not in doc["text"]
    ):
        return None
    return {**asdict(event), "visible_at": _utc(visible), "text": doc["text"]}


def snapshot(as_of, *, holdings=(ASSET,), events=EVENTS, documents=DOCUMENTS):
    """Filter before deduplication, reconciliation, summary and download."""
    cutoff = instant(as_of)
    result = {
        "asset_id": ASSET,
        "synthetic": True,
        "as_of": _utc(cutoff),
        "baseline": None,
        "current": None,
        "state": "none",
        "versions": [],
        "quarter_delta": None,
        "revision_delta": None,
    }
    if not isinstance(holdings, (list, tuple, set, frozenset)) or ASSET not in holdings:
        return result
    by_period = {"2026-Q2": {}, "2026-Q3": {}}
    for event in events:
        if event.asset_id != ASSET or event.period not in by_period:
            continue
        try:
            visible = max(instant(event.published_at), instant(event.available_at))
        except (ValueError, OverflowError):
            continue
        if visible > cutoff:
            continue
        versions = by_period[event.period]
        if type(event.revision) is not int:
            versions[0] = None
            continue
        item = _verified(event, documents, visible)
        if event.revision in versions and versions[event.revision] != item:
            item = None
        versions[event.revision] = item

    previous, current = by_period.values()
    if set(previous) == {1}:
        result["baseline"] = previous[1]
    for expected, number in enumerate(sorted(current), 1):
        if number != expected or current[number] is None:
            result["state"] = "unknown"
            return result
        result["versions"].append(current[number])
    if not current:
        return result
    latest = result["versions"][-1]
    # A demo disclosure is too old to evaluate a current condition after 120 days.
    if cutoff - instant(latest["visible_at"]) > timedelta(days=120):
        result["state"] = "expired"
        return result
    result.update(current=latest, state="verified")
    value = Decimal(latest["value"])
    if result["baseline"]:
        result["quarter_delta"] = str(value - Decimal(previous[1]["value"]))
    if len(current) > 1:
        result["revision_delta"] = str(value - Decimal(result["versions"][-2]["value"]))
    return result


def evidence_json(view):
    return json.dumps(view, ensure_ascii=False, indent=2).encode("utf-8")
