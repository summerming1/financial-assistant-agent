"""Journal state is reconstructed from narrow user actions, never imported verdicts."""

import json

import pytest

from folio.events import CLOCK, EVENTS
from folio.journal import Journal, load_journal

DUE = "2026-10-30"
NOTE = "<script>invalid()</script> **为什么** [链接](https://invalid.invalid)"


def started(limit="40"):
    book = Journal()
    book.save(NOTE, "<", limit, DUE)
    return book


def test_created_before_first_fact_then_repeated_checks_and_reversal():
    book = started()
    assert book.current["reason"] == NOTE
    assert book.current["state"] == "none" and not book.history
    book.advance()
    assert book.current["state"] == "pending"
    for _ in range(3):
        book.check()
        book = load_journal(book.dump())
    assert len(book.history) == 1
    assert book.history[0]["old"] == "42" and book.history[0]["new"] == "38"
    assert book.history[0]["revision"] == 1
    book.advance()
    book.check()
    assert [r["transition"] for r in book.history] == ["triggered", "withdrawn"]
    assert book.history[1]["old"] == "38" and book.history[1]["new"] == "41"
    assert book.current["state"] == "withdrawn"
    assert load_journal(book.dump()).dump() == book.dump()
    with pytest.raises(ValueError):
        book.advance()


def test_no_retroactive_alert_after_initial_disclosure():
    book = Journal()
    book.advance()
    book.save("事后观察", "<", "40", DUE)
    assert not book.history and book.current["state"] == "past"
    book.advance()
    assert [row["transition"] for row in book.history] == ["clear"]


def test_rule_versions_keep_old_decisions_and_manual_resolution():
    book = started()
    book.advance()
    book.respond("继续观察", DUE)
    book.save("新的理由", "<", "45", DUE)
    assert book.versions[0]["reason"] == NOTE
    assert book.current["version"] == 2
    assert book.current["state"] == "past"
    book.advance()
    assert book.current["state"] == "pending"
    assert [x["rule_version"] for x in book.history] == [1, 2]
    book.respond("结束跟踪", DUE)
    after_end = book.dump()
    book.check()
    assert book.dump() == after_end
    assert load_journal(after_end).current["state"] == "closed"


def test_missing_source_does_not_remove_old_alert_and_history_is_readonly():
    book = started()
    book.advance()
    book.check(events=())
    assert book.current["state"] == "unknown"
    assert book.current["pending"] is True
    assert len(book.history) == 1
    book.check()
    assert book.current["state"] == "pending"
    previous = book.dump()
    assert book.review(CLOCK[0])["current"] is None
    assert book.dump() == previous


def test_strict_less_than_and_greater_than():
    book = started("38")
    book.advance()
    assert book.current["state"] == "clear"
    book = Journal()
    book.save("增长", ">", "40", DUE)
    book.advance()
    book.advance()
    assert [x["transition"] for x in book.history] == ["clear", "triggered"]


@pytest.mark.parametrize(
    "reason,operator,threshold,due",
    [
        ("", "<", "40", DUE),
        ("a" * 241, "<", "40", DUE),
        ("x", "eval", "40", DUE),
        ("x", "<", "NaN", DUE),
        ("x", "<", "４０", DUE),
        ("x", "<", True, DUE),
        ("x", "<", "101", DUE),
        ("x", "<", "40", "2001-01-02"),
        ("x", "<", "40", "2026-10-34"),
    ],
)
def test_invalid_rule_does_not_mutate(reason, operator, threshold, due):
    book = started()
    before = book.dump()
    with pytest.raises(ValueError):
        book.save(reason, operator, threshold, due)
    assert before == book.dump()


def test_import_recomputes_derived_records_and_binds_sources():
    book = started()
    book.advance()
    before = book.dump()
    for edit in [
        lambda data: data.update(schema="v99"),
        lambda data: data.update(extra=12),
        lambda data: data["versions"][0].update(version=True),
        lambda data: data["actions"][0].update(at=CLOCK[2]),
        lambda data: data["actions"][0].update(extra="x"),
        lambda data: data["history"][0].update(new="45"),
        lambda data: data["history"][0].update(document_id=EVENTS[0].document_id),
        lambda data: data["history"].append(data["history"][0]),
        lambda data: data["history"].clear(),
    ]:
        data = json.loads(before)
        edit(data)
        with pytest.raises(ValueError):
            load_journal(json.dumps(data).encode())
    assert book.dump() == before


@pytest.mark.parametrize(
    "data",
    [
        b"{}",
        b"null",
        b'{"a":1,"a":2}',
        b"x" * 300000,
        b"[" * 5000,
        b"\xff",
        b'{"bad":NaN}',
    ],
)
def test_no_oversized_files_duplicate_keys_bad_encoding_or_nested_input(data):
    with pytest.raises(ValueError):
        load_journal(data)


def test_acknowledged_alert_is_not_reissued_on_reload_but_correction_is_recorded():
    book = started()
    book.advance()
    book.respond("继续观察", DUE)
    book = load_journal(book.dump())
    book.check()
    assert book.current["state"] == "observing"
    assert not book.current["pending"]
    assert len(book.history) == 1
    book.advance()
    assert book.current["state"] == "withdrawn"


def test_still_true_after_correction_is_not_a_second_trigger():
    book = started("45")
    book.advance()
    book.advance()
    assert [entry["transition"] for entry in book.history] == ["triggered", "confirmed"]
    assert book.current["pending"]


def test_unsupported_dates_rejected_before_rendering():
    with pytest.raises(ValueError):
        Journal().save("超出演示范围", "<", "40", "9999-12-31")


def test_largest_session_roundtrip_and_overflow_are_bounded():
    book = Journal()
    for _ in range(64):
        book.save("🌱" * 240, "<", "100.00", DUE)
    before = book.dump()
    assert load_journal(before).dump() == before
    with pytest.raises(ValueError):
        book.advance()
    assert book.dump() == before


def test_whitespace_control_characters_and_invisible_notes_are_rejected():
    for text in ("\u200b", "\u200b \u200b", "\ufeff", "abc\u202e USD"):
        book = Journal()
        with pytest.raises(ValueError):
            book.save(text, "<", "40", DUE)
        assert book.current is None and not book.actions


def test_exhausted_log_remains_readable_exportable_and_does_not_advance():
    book = started()
    for _ in range(63):
        book.respond("继续观察", DUE)
    assert book.remaining_actions == 0
    before = book.dump()
    with pytest.raises(ValueError):
        book.advance()
    assert before == load_journal(before).dump() == book.dump()
