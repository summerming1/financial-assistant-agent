"""Session-local simulation. File imports replay actions against the local source catalogue."""

import hashlib
import json
import re
import unicodedata
from datetime import date
from decimal import Decimal

from .events import ASSET, CLOCK, EVENTS, instant, snapshot

SCHEMA = "folio.demo.journal.v1"
MAX_FILE_BYTES = 256 * 1024
MAX_ACTIONS = 64
MAX_DUE = date(2036, 10, 21)
OPERATORS = {"<": "低于", ">": "高于"}


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode("utf-8")


def _date(value, at):
    if not isinstance(value, str) or not re.fullmatch("[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("请选择复查日期。")
    if date.fromisoformat(value) > MAX_DUE:
        raise ValueError("复查日超出演示日历范围。")
    if date.fromisoformat(value) < instant(at).date():
        raise ValueError("复查日不能早于当前演示日期。")
    return value


def _validate(reason, operator, threshold):
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 240:
        raise ValueError("请用 1 至 240 字说明关注原因。")
    if not any(unicodedata.category(c)[0] in "LNPS" for c in reason):
        raise ValueError("请填写可以阅读的关注原因。")
    if any((unicodedata.category(c) in {"Cc", "Cs"} and c != "\n")
           or unicodedata.bidirectional(c) in {"LRO", "RLO", "LRE", "RLE", "PDF", "RLI", "LRI", "FSI", "PDI"}
           for c in reason):
        raise ValueError("关注原因包含控制字符。")
    if not isinstance(operator, str) or operator not in OPERATORS:
        raise ValueError("请选择低于或高于。")
    if not isinstance(threshold, str) or not re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,2})?", threshold):
        raise ValueError("阈值请用十进制百分数，最多两位小数。")
    if Decimal(threshold) > 100:
        raise ValueError("阈值应为 0 到 100。")


class Journal:
    """One active thesis for the demo asset, with append-only version history."""

    def __init__(self):
        self.now = CLOCK[0]
        self.versions = []
        self.history = []
        self.actions = []

    @property
    def current(self):
        return self.versions[-1] if self.versions else None

    @property
    def remaining_actions(self):
        return MAX_ACTIONS - len(self.actions)

    def _record(self, kind, **fields):
        if len(self.actions) >= MAX_ACTIONS:
            raise ValueError("已达演示操作上限，请导出日志后另开会话。")
        self.actions.append(dict(kind=kind, at=self.now, **fields))

    def save(self, reason, operator, threshold, due):
        _validate(reason, operator, threshold)
        _date(due, self.now)
        version = len(self.versions) + 1
        self._record(
            "save",
            reason=reason,
            operator=operator,
            threshold=threshold,
            due=due,
            version=version,
        )
        if self.current and self.current["state"] != "closed":
            self.current.update(state="superseded", pending=False, ended_at=self.now)
        self.versions.append(
            {
                "asset_id": ASSET,
                "metric": "毛利率",
                "basis": "季度合并口径",
                "period": "2026-Q3",
                "unit": "%",
                "version": version,
                "reason": reason,
                "operator": operator,
                "threshold": threshold,
                "due": due,
                "created_at": self.now,
                "effective_at": self.now,
                "pending": False,
                "state": "none",
            }
        )
        self.check()

    def respond(self, response, due):
        if not self.current or self.current["state"] == "closed" or response not in ("继续观察", "结束跟踪"):
            raise ValueError("该判断不可处理。")
        _date(due, self.now)
        self._record("respond", response=response, version=self.current["version"], due=due)
        self.current.update(due=due, response=response)
        if response == "结束跟踪":
            self.current.update(state="closed", pending=False, ended_at=self.now)
        elif self.current["state"] == "pending":
            self.current.update(state="observing", pending=False)

    def advance(self):
        index = CLOCK.index(self.now) + 1
        if index == len(CLOCK):
            raise ValueError("已到最后一个演示时点。")
        self._record("advance")
        self.now = CLOCK[index]
        self.check()

    def review(self, as_of):
        if instant(as_of) > instant(self.now):
            raise ValueError("回看不能超过当前演示时点。")
        return snapshot(as_of)

    def check(self, *, events=EVENTS):
        rule = self.current
        if not rule or rule["state"] == "closed":
            return
        rule["checked_at"] = self.now
        view = snapshot(self.now, events=events)
        fact = view["current"]
        if not fact:
            rule["state"] = "none" if view["state"] == "none" and self.now == CLOCK[0] else "unknown"
            return
        if instant(fact["visible_at"]) <= instant(rule["effective_at"]):
            rule["state"] = "past"
            return
        previous = next(
            (r for r in reversed(self.history) if r["rule_version"] == rule["version"]),
            None,
        )
        if previous and previous["revision"] >= fact["revision"]:
            if previous["revision"] != fact["revision"]:
                rule["state"] = "unknown"
            elif previous["matched"] and not rule["pending"]:
                rule["state"] = "observing"
            else:
                rule["state"] = previous["state"]
            return
        value, threshold = Decimal(fact["value"]), Decimal(rule["threshold"])
        triggered = value < threshold if rule["operator"] == "<" else value > threshold
        if triggered and previous and previous["matched"]:
            state, transition = ("pending" if rule["pending"] else "observing"), "confirmed"
        elif triggered:
            state, transition = "pending", "triggered"
        elif previous and previous["matched"]:
            state, transition = "withdrawn", "withdrawn"
        else:
            state, transition = "clear", "clear"
        old = view["versions"][-2] if len(view["versions"]) > 1 else view["baseline"]
        rule.update(pending=state == "pending", state=state)
        self.history.append(
            {
                "rule_version": rule["version"],
                "event_id": fact["event_id"],
                "revision": fact["revision"],
                "document_id": fact["document_id"],
                "old": old["value"] if old else None,
                "new": fact["value"],
                "checked_at": self.now,
                "visible_at": fact["visible_at"],
                "state": state,
                "transition": transition,
                "condition": f"毛利率{OPERATORS[rule['operator']]} {rule['threshold']}%",
                "matched": triggered,
            }
        )

    def dump(self):
        # A digest detects a changed local document set. It is not a signature.
        digest = hashlib.sha256(_json(snapshot(self.now))).hexdigest()
        return _json(
            {
                "schema": SCHEMA,
                "source": "DEMO-A / synthetic",
                "evidence_sha256": digest,
                "now": self.now,
                "versions": self.versions,
                "actions": self.actions,
                "history": self.history,
            }
        )


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("文件存在重名字段。")
        result[key] = value
    return result


def load_journal(raw: bytes) -> Journal:
    """Return a new, fully checked object. Caller explicitly decides whether to replace its session."""
    if not isinstance(raw, bytes) or len(raw) > MAX_FILE_BYTES:
        raise ValueError("请选择不超过 256 KiB 的日志 JSON。")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        if not isinstance(data, dict) or data.get("schema") != SCHEMA:
            raise ValueError
        actions = data["actions"]
        if not isinstance(actions, list) or len(actions) > MAX_ACTIONS:
            raise ValueError
        result = Journal()
        for entry in actions:
            if entry["at"] != result.now:
                raise ValueError
            if entry["kind"] == "save":
                result.save(entry["reason"], entry["operator"], entry["threshold"], entry["due"])
            elif entry["kind"] == "respond":
                result.respond(entry["response"], entry["due"])
            elif entry["kind"] == "advance":
                result.advance()
            else:
                raise ValueError
        # Canonical bytes also reject unknown/missing keys, type coercions (True vs 1),
        # invalid references, forged verdicts and duplicate transitions.
        if not result.versions or result.dump() != _json(data):
            raise ValueError
        return result
    except (ValueError, TypeError, KeyError, RecursionError, OverflowError) as exc:
        raise ValueError("日志版本、内容或本地来源核对失败。原日志未改变。") from exc
