"""Local Streamlit views. Only the session and explicit downloads hold user notes."""

from datetime import date

import streamlit as st

from .events import CLOCK, REVIEW_TIMES, evidence_json, instant, snapshot
from .journal import MAX_DUE, OPERATORS, Journal, load_journal

_STATES = {
    "none": "暂无新事实，等待披露",
    "past": "该事实在建档时已可见，仅供回看",
    "unknown": "证据不足，无法复核",
    "clear": "条件未满足",
    "pending": "已触发 · 待复核",
    "observing": "已复核 · 继续观察",
    "withdrawn": "原事实已更正，条件不再满足",
    "closed": "已结束跟踪",
    "superseded": "已另存新版本",
}


def _time(iso):
    return instant(iso).strftime("%Y-%m-%d %H:%M UTC")


def _buttons():
    return st.container(horizontal=True, vertical_alignment="center", gap="small")


def _panel(name):
    st.session_state["demo_panel"] = name


def _advance():
    try:
        st.session_state["demo_book"].advance()
    except ValueError as exc:
        st.session_state["demo_notice"] = str(exc)


def _source(item):
    st.text(item["text"])
    st.caption(f"{item['location']} · {item['document_id']} · 版本 {item['revision']}")
    st.caption(f"发布于 {_time(item['published_at'])} · 可见于 {_time(item['visible_at'])}")


def _facts(view, detail):
    fact = view["current"]
    with st.container(border=True, key="demo_facts"):
        st.subheader("甲公司 · 单项事实" if detail else "虚构持仓的变化")
        if fact:
            changed = fact["status"] == "corrected"
            label = "已更正" if changed else "初稿"
            # This card contains only values from the fixed, verified local series.
            changes = []
            if (delta := view["quarter_delta"]) is not None:
                changes.append(
                    f"上季 {view['baseline']['value']}% → 本季 {fact['value']}%，下降 {delta.lstrip('-')} 个百分点。"
                )
            if (revision := view["revision_delta"]) is not None:
                changes.append(
                    f"本季初稿 {view['versions'][0]['value']}% → 更正 {fact['value']}%，上调 {revision} 个百分点。"
                )
            st.html(
                f'<div class="fl"><div class="hero card"><div>'
                f"<small>甲公司 · 2026 年第三季度合并毛利率 · {label}</small>"
                f'<div class="big">{fact["value"]}%</div></div>'
                f"<div>{'<br>'.join(changes)}</div></div></div>"
            )
            if detail:
                _source(fact)
                for old in reversed(view["versions"][:-1]):
                    with st.expander(f"修订历史 · 版本 {old['revision']}"):
                        _source(old)
            else:
                st.caption(f"可见于 {_time(fact['visible_at'])}")
        elif view["state"] == "none":
            st.write("此时暂无可见变化。")
            if view["baseline"]:
                st.html(
                    f'<div class="fl"><div class="hero card"><div>'
                    f"<small>上季合并毛利率 · 2026 年第二季度</small>"
                    f'<div class="big">{view["baseline"]["value"]}%</div></div>'
                    "<div>第三季度尚无可核对的披露。</div></div></div>"
                )
        else:
            st.warning(
                "证据过期，暂不判断。" if view["state"] == "expired" else "来源或口径待核实，暂不判断。"
            )
        if (detail or not fact) and view["baseline"]:
            with st.expander("上季度原文"):
                _source(view["baseline"])
        with _buttons():
            if detail:
                st.button("返回变化列表", on_click=_panel, args=("home",))
            elif fact:
                st.button("核对原文", on_click=_panel, args=("detail",))
            st.download_button(
                "下载当时证据",
                evidence_json(view),
                "demo_a_evidence.json",
                "application/json",
                on_click="ignore",
            )


def _editor(book):
    previous = book.current or {}
    with st.container(border=True):
        st.subheader("另存新判断" if previous else "记录我的判断")
        reason = st.text_area(
            "为什么关注",
            value=previous.get("reason", ""),
            max_chars=240,
            placeholder="例如，关注毛利率能否维持在 40% 以上。",
            key="demo_reason",
        )
        st.caption("DEMO-A · 2026 年第三季度 · 合并口径毛利率 · 单位 %")
        left, right = st.columns(2)
        operator = left.selectbox(
            "比较方式",
            list(OPERATORS),
            format_func=OPERATORS.get,
            index=int(previous.get("operator") == ">"),
            key="demo_op",
        )
        threshold = right.text_input(
            "阈值（%）",
            value=previous.get("threshold", "40"),
            max_chars=6,
            key="demo_limit",
        )
        st.text(f"当季度合并毛利率{OPERATORS[operator]} {threshold}% 时，提醒我复核。")
        due = st.date_input(
            "复查日",
            value=max(
                instant(book.now).date(),
                date.fromisoformat(previous.get("due", "2026-10-30")),
            ),
            min_value=instant(book.now).date(),
            max_value=MAX_DUE,
            key="demo_due",
        )
        st.caption(f"创建并生效于 {_time(book.now)}（演示）。只检查此后可见的事实。")
        with _buttons():
            save = st.button("保存判断", type="primary")
            st.button("取消", on_click=_panel, args=("home",))
        if save:
            try:
                book.save(reason, operator, threshold, due.isoformat() if due else None)
            except ValueError as exc:
                st.error(str(exc))
            else:
                _panel("home")
                st.session_state["demo_notice"] = f"已保存判断 v{book.current['version']}，请及时导出日志。"
                st.rerun()


def _importer():
    with st.container(border=True):
        st.subheader("从本地导入日志")
        file = st.file_uploader("日志 JSON · 最大 256 KiB", type=["json"], key="demo_import")
        if file is not None:
            try:
                incoming = load_journal(file.getvalue())
            except ValueError as exc:
                st.error(str(exc))
            else:
                st.write(
                    f"DEMO-A · 日志格式 v1 · {len(incoming.versions)} 个判断版本 · {len(incoming.history)} 次检查记录"
                )
                st.caption(
                    f"演示时点 {_time(incoming.now)} · 已重算本地资料。时间和理由均为用户自述，无法验证真实性。"
                )
                st.warning("确认导入会替换本会话的日志与演示时钟，请先导出原日志。")
                if st.button("确认导入日志", type="primary"):
                    st.session_state["demo_book"] = incoming
                    st.session_state["demo_imported"] = True
                    _panel("home")
                    st.rerun()
        st.button("取消导入", on_click=_panel, args=("home",))


def _version_detail(book, rule):
    st.markdown("**我当时的判断**")
    st.text(rule["reason"])
    st.caption(f"判断 v{rule['version']} · 生效于 {_time(rule['effective_at'])}")
    st.write(f"2026 年第三季度合并毛利率{OPERATORS[rule['operator']]} {rule['threshold']}% 时复核。")
    view = book.review(rule["effective_at"])
    available = view["current"] or view["baseline"]
    if available:
        with st.expander(f"当时可见的证据 · {available['period']} · {available['value']}%"):
            _source(available)
    else:
        st.caption("建档时暂无可核实的依据。")
    st.markdown("**后续变化**")
    records = [row for row in book.history if row["rule_version"] == rule["version"]]
    if not records:
        st.caption("暂无生效后的复核记录。")
    for row in records:
        old = row["old"] + "%" if row["old"] is not None else "未知"
        st.write(f"{old} → {row['new']}%　{_STATES[row['state']]}")
        st.caption(f"{_time(row['checked_at'])} · {row['condition']} · 事实版本 {row['revision']}")
        versions = book.review(row["checked_at"])["versions"]
        with st.expander(f"当次原文 · {row['document_id']}"):
            _source(next(item for item in versions if item["document_id"] == row["document_id"]))
    st.markdown("**我的处理**")
    for entry in book.actions:
        if entry["kind"] == "respond" and entry["version"] == rule["version"]:
            suffix = "" if entry["response"] == "结束跟踪" else f" · 复查日 {entry['due']}"
            st.caption(f"{_time(entry['at'])} · {entry['response']}{suffix}")


def _log(book):
    rule = book.current
    with st.container(border=True, key="demo_log"):
        st.subheader("我的复核记录")
        status = _STATES[rule["state"]]
        if rule["state"] == "unknown" and rule["pending"]:
            status += "，此前提醒仍待复核"
        tag = "note" if rule["pending"] else "round"
        st.html(
            f'<div class="fl"><div class="{tag}"><strong>{status}</strong>　·　判断 v{rule["version"]}</div></div>'
        )
        if rule["state"] != "closed" and date.fromisoformat(rule["due"]) <= instant(book.now).date():
            st.warning("已到复查日，请核对判断。日期到期与条件触发分开记录。")
        st.caption(f"上次检查 {_time(rule['checked_at'])} · 复查日 {rule['due']}")
        if st.session_state.get("demo_imported"):
            st.caption("导入记录 · 用户自述，文件不证明记录时间或作者。")
        with _buttons():
            if rule["state"] != "closed" and st.button("重新检查"):
                book.check()
                st.toast("已按当前演示时点检查。")
            st.download_button(
                "导出日志 JSON",
                book.dump(),
                "demo_a_journal.json",
                "application/json",
                on_click="ignore",
            )
            st.button("导入日志", on_click=_panel, args=("import",))
        _version_detail(book, rule)
        if not book.remaining_actions:
            st.caption("本次日志已达上限，仍可回看、下载或导入其他日志。")
        elif rule["state"] != "closed":
            start = instant(book.now).date()
            due = st.date_input(
                "更新复查日",
                value=max(start, date.fromisoformat(rule["due"])),
                min_value=start,
                max_value=MAX_DUE,
                key=f"demo_follow_{rule['version']}",
            )
            with _buttons():
                watch = st.button("继续观察")
                st.button("修改判断", on_click=_panel, args=("edit",))
                stop = st.button("结束跟踪")
            if watch or stop:
                try:
                    book.respond(
                        "继续观察" if watch else "结束跟踪",
                        due.isoformat() if due else None,
                    )
                except ValueError as exc:
                    st.error(str(exc))
                else:
                    st.rerun()
        else:
            st.button("记录新的判断", on_click=_panel, args=("edit",))
        for old in reversed(book.versions[:-1]):
            with st.expander(f"历史判断 v{old['version']} · {_STATES[old['state']]}"):
                _version_detail(book, old)


def render_events(journal_enabled=True, *, on_return=None):
    """Use a callback to return to the caller's original portfolio navigation."""
    book = st.session_state.setdefault("demo_book", Journal())
    panel = st.session_state.get("demo_panel", "home")
    if not journal_enabled and panel in ("edit", "import"):
        panel = "home"
    st.html("<style>.st-key-demo_log,.st-key-demo_facts,.st-key-demo_start{background:white}</style>")
    if journal_enabled and not book.remaining_actions and panel == "edit":
        panel = "home"
    with _buttons():
        st.markdown("**虚构企业 · DEMO-A**　甲公司 · 独立演示持仓 1 项")
        readonly = st.toggle("只读回看", key="demo_past")
        if on_return:
            st.button("返回原组合", on_click=on_return)
    st.caption("仅用合成资料，与原组合及价格变化无关联。")
    if readonly:
        options = [at for at in REVIEW_TIMES if at <= book.now]
        at = st.selectbox(
            "历史查看时点",
            options,
            index=len(options) - 1,
            format_func=_time,
            key="demo_cutoff",
        )
        st.caption("只展示当时可见的事实。回看不会写入日志。")
    else:
        at = book.now
        with _buttons():
            st.markdown(f"当前演示时点　**{_time(at)}**", width="content")
            if book.now != CLOCK[-1] and panel not in ("edit", "import") and book.remaining_actions:
                st.button("推进演示时间", on_click=_advance)
                st.caption(f"下一个时点　{_time(CLOCK[CLOCK.index(book.now) + 1])}")
    if readonly:
        _facts(book.review(at), panel == "detail")
        return
    if notice := st.session_state.pop("demo_notice", ""):
        st.info(notice)
    if journal_enabled and book.remaining_actions <= 3:
        if not book.remaining_actions:
            st.warning("日志已满。当前记录只读，请先导出日志。新建会话可重新体验。")
        else:
            st.caption(f"本次演示还可记录 {book.remaining_actions} 次操作，包括推进时钟。请及时导出。")
    if book.now == CLOCK[-1]:
        st.caption("已到最后一个演示时点。只读回看可核对历史，另开会话可从头体验。")
    if not journal_enabled:
        _facts(snapshot(book.now), panel == "detail")
        return
    book.check()
    facts, journal = st.columns([1, 1.1], gap="medium")
    with facts:
        _facts(snapshot(book.now), panel == "detail")
    with journal:
        if panel == "edit":
            _editor(book)
        elif panel == "import":
            _importer()
        elif book.current:
            _log(book)
        else:
            with st.container(border=True, key="demo_start"):
                st.subheader("我的复核记录")
                if book.now == CLOCK[0]:
                    st.write("先记录关注的条件，再推进演示时间，核对下一次披露是否触发复查。")
                else:
                    st.write("新判断从现在生效。此前已可见的资料仅供回看。")
                with _buttons():
                    st.button("记录我的判断", type="primary", on_click=_panel, args=("edit",))
                    st.button("从本地导入日志", on_click=_panel, args=("import",))
        st.caption("仅打开页面或手动检查时更新，不会后台推送。刷新或关闭会话可能丢失记录，请主动导出。")
