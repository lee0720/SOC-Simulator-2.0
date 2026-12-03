#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SOC Analyst Shift — Streamlit UI（SOC.py のロジックを再利用）"""

from __future__ import annotations

import contextlib
import io
import random
import re
import time
from uuid import uuid4

import streamlit as st

import SOC
from simulator.career_session import sync_profile
from simulator.player import TRAINING_RESULTS_KEY, record_training_result
from simulator.training_monitoring import (
    TRAINING_RECORDS_KEY, TRAINING_SHIFT_KEY, TRAINING_START_TIMES_KEY, TRAINING_THREAT_KEY,
    record_threat_sample, record_training_action, register_training_logs,
)


def _capture_print(fn, *args, **kwargs) -> str:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        fn(*args, **kwargs)
    return buf.getvalue().strip()


def _shift_grade(score: int, reputation: int) -> str:
    if score >= 120 and reputation >= 85:
        return "S — インシデント判断力が際立っています"
    if score >= 60 and reputation >= 55:
        return "A — 安定的なトリアージ"
    if score >= 30 and reputation >= 40:
        return "B — 基礎は押さえている。誤遮断・見逃しに注意"
    return "C — もう一シフトで慣れをつけよう"


def _reset_game() -> None:
    st.session_state.game = SOC.GameState()
    st.session_state.rng = random.Random()
    st.session_state.started = False
    st.session_state.ended = False
    st.session_state.finalized = False
    st.session_state.victory = None
    st.session_state.end_reason = ""
    st.session_state.last_sim_time = time.time()
    st.session_state.feedback = ""
    st.session_state.shift_missed_count = 0
    st.session_state.pop("training_action_history", None)
    st.session_state.pop(TRAINING_SHIFT_KEY, None)


def _ensure_session() -> None:
    if "game" not in st.session_state:
        _reset_game()


def _simulation_step(write_csv: bool) -> None:
    state = st.session_state.game
    if not st.session_state.started or st.session_state.ended:
        return

    now = time.time()
    dt = max(0.0, now - st.session_state.last_sim_time)
    st.session_state.last_sim_time = now

    # 勝敗判定が内部でロックを取得するため、ここでは保持しない。
    if state.shift_ended and not st.session_state.finalized:
        if not write_csv:
            st.session_state.shift_missed_count = SOC.penalize_unhandled_alerts(state)
        victory, reason = SOC.finalize_shift(state)
        st.session_state.victory = victory
        st.session_state.end_reason = reason
        st.session_state.finalized = True
        st.session_state.ended = True
        return

    with state.lock:
        if state.threat >= state.cfg.lose_threat:
            st.session_state.ended = True
            st.session_state.victory = False
            st.session_state.end_reason = "脅威メーターが飽和しました"
            state.running = False
            return

        if not state.shift_ended:
            state.threat = max(0.0, state.threat - state.cfg.threat_decay_per_sec * dt)
            elapsed = now - state.start_time
            if elapsed >= state.cfg.shift_seconds:
                state.shift_ended = True
                return

    ev = SOC.spawn_event(state, st.session_state.rng)
    if write_csv:
        SOC.append_event_csv(ev)

    with state.lock:
        if state.threat >= state.cfg.lose_threat:
            st.session_state.ended = True
            st.session_state.victory = False
            st.session_state.end_reason = "脅威メーターが飽和しました"
            state.running = False


def _metrics_block() -> None:
    state = st.session_state.game
    with state.lock:
        elapsed = time.time() - state.start_time
        left = max(0.0, state.cfg.shift_seconds - elapsed)
        threat = state.threat
        score = state.score
        rep = state.reputation
        n_blocked = len(state.blocked_ips)
        lose = state.cfg.lose_threat
        win_max = state.cfg.win_threat_max

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("脅威メーター", f"{threat:.1f} / {lose}")
    c2.metric("スコア", score)
    c3.metric("評判", rep)
    c4.metric("シフト残り", f"{left:.0f} 秒" if st.session_state.started else "—")

    threat_pct = min(1.0, threat / lose)
    bar_label = "安全圏" if threat < win_max else ("注意" if threat < lose * 0.9 else "危険")
    st.progress(threat_pct, text=f"脅威 {threat:.1f} — {bar_label}（クリア目安: {win_max} 未満）")
    st.caption(f"遮断済み IP: {n_blocked} ｜ クリアライン: 脅威 < {win_max} かつ評判 ≥ 40")


def _sev_badge(sev: str) -> str:
    if sev == "CRITICAL":
        return f"🚨 :red[{sev}]"
    if sev == "HIGH":
        return f"🔥 :red[{sev}]"
    if sev == "MEDIUM":
        return f"⚠️ :orange[{sev}]"
    if sev == "LOW":
        return f"🔵 :blue[{sev}]"
    return f"⚪ {sev}"


def _log_panel() -> None:
    state = st.session_state.game
    with state.lock:
        logs = tuple(state.log_by_id.values())
        items = list(state.logs)[-20:]
        blocked = set(state.blocked_ips)
        dismissed = set(state.dismissed_ids)
        escalated = set(state.escalated_ids)

    st.subheader("ライブログ")
    st.caption("🔍 詳細 ｜ 🚫 遮断 ｜ ✓ クローズ（誤検知向け） ｜ ⬆ Tier2 へ")

    hdr = st.columns([0.7, 1.1, 1.6, 3.2, 0.9, 0.5, 0.5, 0.5, 0.5])
    for col, label in zip(
        hdr,
        ["ID", "緊急度", "Source IP", "Message", "MITRE", "詳細", "遮断", "Close", "Esc"],
    ):
        col.markdown(f"**{label}**")
    st.divider()

    if not items:
        st.info("シフト開始後、ログが流れます。")
        return

    for ev in reversed(items):
        c1, c2, c3, c4, c5, c6, c7, c8, c9 = st.columns([0.7, 1.1, 1.6, 3.2, 0.9, 0.5, 0.5, 0.5, 0.5])

        tags = []
        if ev.log_id in dismissed:
            tags.append(":gray[dismissed]")
        if ev.log_id in escalated:
            tags.append(":blue[escalated]")
        if ev.src_ip in blocked:
            tags.append(":orange[blocked]")

        c1.write(f"{ev.log_id:04d}")
        c2.write(_sev_badge(ev.severity))
        c3.write(ev.src_ip)
        msg = ev.message
        if tags:
            msg += "  " + " ".join(tags)
        c4.write(msg)
        c5.write(f"`{ev.mitre}`")

        if c6.button("🔍", key=f"ins_{ev.log_id}", help="ログ詳細"):
            st.session_state.feedback = _capture_print(SOC.cmd_inspect, state, ev.log_id)
            st.rerun()

        ip_blocked = ev.src_ip in blocked
        if c7.button("🚫", key=f"blk_{ev.log_id}", disabled=ip_blocked, help="IP をファイアウォール遮断"):
            st.session_state.feedback = _capture_print(SOC.cmd_block, state, ev.src_ip)
            st.rerun()

        already_dismissed = ev.log_id in dismissed
        if c8.button(
            "✓",
            key=f"dis_{ev.log_id}",
            disabled=already_dismissed,
            help="誤検知としてクローズ（scheduled_vuln_scan 等）",
        ):
            st.session_state.feedback = _capture_print(SOC.cmd_dismiss, state, ev.log_id)
            st.rerun()

        already_esc = ev.log_id in escalated
        if c9.button(
            "⬆",
            key=f"esc_{ev.log_id}",
            disabled=already_esc,
            help="HIGH/CRITICAL を Tier2 へエスカレーション",
        ):
            st.session_state.feedback = _capture_print(SOC.cmd_escalate, state, ev.log_id)
            st.rerun()


TRAINING_ROW_STYLE = """
<style>
@media (max-width: 900px) {
  [class*="st-key-training_row_"] [data-testid="stHorizontalBlock"] {
    flex-wrap: wrap;
  }
  [class*="st-key-training_row_"] [data-testid="stColumn"] {
    flex: 1 1 100% !important;
    min-width: 0 !important;
  }
  [class*="st-key-training_row_"] [data-testid="stColumn"]:nth-child(n+3) {
    flex-basis: 40% !important;
  }
}
[class*="st-key-training_row_"] [data-testid="stButton"] button,
[class*="st-key-training_row_"] [data-testid="stText"] {
  white-space: normal;
  overflow-wrap: anywhere;
}
</style>
"""


def _run_training_action(state, event, label, command, target, records):
    # 既存コマンドの実行前後を比較し、実際に変化したログだけを更新する。
    action = {
        SOC.cmd_inspect: "detail", SOC.cmd_block: "block",
        SOC.cmd_dismiss: "close", SOC.cmd_escalate: "escalate",
    }[command]
    score_before = state.score
    before = {}
    if action == "block":
        with state.lock:
            before = {
                log.log_id: log.contained for log in state.log_by_id.values()
                if log.src_ip == event.src_ip
            }

    result = re.sub(r"\x1b\[[0-9;]*m", "", _capture_print(command, state, target))
    feedback = f"ログ {event.log_id:04d} · {label}：{result}"
    st.session_state.feedback = feedback
    st.session_state.training_action_history.append(feedback)

    record = records[event.log_id]
    status = record.status
    if action == "block":
        with state.lock:
            contained_ids = {
                log_id for log_id, contained in before.items()
                if not contained and state.log_by_id[log_id].contained
            }
        for log_id in contained_ids - {event.log_id}:
            record_training_action(records[log_id], action, "resolved", feedback)
        if event.log_id in contained_ids:
            status = "resolved"
    elif action == "close":
        if status != "resolved" and event.log_id in state.dismissed_ids:
            status = "false_positive"
    elif status == "open" and (action == "detail" or state.score > score_before):
        status = "investigating"
    record_training_action(record, action, status, feedback)
    _observe_training_threat(state)
    sync_profile()
    st.rerun()


def _compact_log_panel() -> None:
    state = st.session_state.game
    with state.lock:
        logs = tuple(state.log_by_id.values())
        items = list(state.logs)[-20:]
        blocked = set(state.blocked_ips)
        dismissed = set(state.dismissed_ids)
        escalated = set(state.escalated_ids)
        can_respond = not (state.shift_ended or st.session_state.ended)

    st.subheader("ライブログと対応操作")
    if st.session_state.feedback:
        st.info(st.session_state.feedback)
    if not items:
        st.info("「シフト開始」を押すと、各ログの行に対応ボタンが表示されます。")
        return

    if TRAINING_SHIFT_KEY not in st.session_state:
        st.session_state[TRAINING_SHIFT_KEY] = uuid4().hex
    shift_id = st.session_state[TRAINING_SHIFT_KEY]
    shifts = st.session_state.setdefault(TRAINING_RECORDS_KEY, {})
    records = shifts.setdefault(shift_id, {})
    register_training_logs(records, logs, shift_id)

    history = st.session_state.setdefault("training_action_history", [])
    if history:
        with st.expander("このシフトの操作履歴"):
            for entry in reversed(history):
                st.text(entry)

    st.html(TRAINING_ROW_STYLE)
    for event in reversed(items):
        log_id = event.log_id
        actions = (
            ("詳細", "🔍", SOC.cmd_inspect, log_id, False),
            ("遮断（模擬）", "🚫", SOC.cmd_block, event.src_ip,
             not can_respond or event.src_ip in blocked),
            ("クローズ", ":material/check:", SOC.cmd_dismiss, log_id,
             not can_respond or log_id in dismissed),
            ("エスカレーション", ":material/arrow_upward:", SOC.cmd_escalate, log_id,
             not can_respond or log_id in escalated),
        )
        with st.container(key=f"training_row_{log_id}", border=True):
            identity, message, *buttons = st.columns(
                [1.5, 3, 0.85, 1.15, 1.05, 1.55], vertical_alignment="center",
            )
            identity.markdown(f"**ログ {log_id:04d}** · {_sev_badge(event.severity)}")
            identity.caption(f"{event.src_ip} · ATT&CK {event.mitre}")
            message.text(event.message)
            for column, (label, icon, command, target, disabled) in zip(buttons, actions):
                if column.button(
                    label, icon=icon, key=f"shift_action_{log_id}_{label}",
                    help=f"ログ {log_id:04d}：{label}", disabled=disabled, width="stretch",
                ):
                    _run_training_action(state, event, label, command, target, records)


def _observe_training_threat(state, *, at=None):
    if TRAINING_SHIFT_KEY not in st.session_state:
        st.session_state[TRAINING_SHIFT_KEY] = uuid4().hex
    shift_id = st.session_state[TRAINING_SHIFT_KEY]
    histories = st.session_state.setdefault(TRAINING_THREAT_KEY, {})
    samples = histories.setdefault(shift_id, [])
    with state.lock:
        now = time.time() if at is None else at
        started_at = state.start_time
        elapsed = min(now - started_at, state.cfg.shift_seconds)
        threat = state.threat
    st.session_state.setdefault(TRAINING_START_TIMES_KEY, {}).setdefault(shift_id, started_at)
    record_threat_sample(samples, elapsed, threat)


@st.fragment(run_every=1.0)
def _live_dashboard(write_csv: bool) -> None:
    was_ended = st.session_state.ended
    _simulation_step(write_csv)
    if not write_csv and st.session_state.started and not was_ended:
        _observe_training_threat(st.session_state.game)
    if st.session_state.ended and not was_ended:
        st.rerun()
    _metrics_block()
    if write_csv:
        _log_panel()
    else:
        _compact_log_panel()


def _portfolio_sidebar(write_csv: bool) -> None:
    with st.sidebar:
        st.header("シフト演習について")
        st.markdown(
            """
**SOC Analyst Shift** — Tier1 向けインシデントトリアージ体験。

- Python / 標準ライブラリ + Streamlit
- MITRE ATT&CK タグ付き合成ログ
- 遮断・クローズ・エスカレーションのトレードオフ
"""
        )
        if write_csv:
            st.caption("この起動方法ではログを soc_access.csv に出力します。")
        st.code("pip install -r requirements.txt\nstreamlit run soc_app.py", language="bash")
        st.markdown("CLI 版: `python SOC.py`")


def main(configure_page: bool = True, write_csv: bool = True) -> None:
    if configure_page:
        st.set_page_config(
            page_title="SOC Analyst Shift",
            page_icon="🛡️",
            layout="wide",
            initial_sidebar_state="expanded",
        )
    if write_csv:
        SOC.init_csv()
    _ensure_session()
    _portfolio_sidebar(write_csv)
    state = st.session_state.game

    st.title("🛡️ SOC Analyst Shift")
    st.markdown(
        "セキュリティオペレーションセンター（SOC）の **Tier1 アナリスト** を体験する "
        "インタラクティブ・シミュレータ。ログを読み、誤検知と真の脅威を見極めてシフトを乗り切ろう。"
    )

    with st.expander("ブリーフィング / プレイのコツ", expanded=not st.session_state.started):
        st.markdown(
            """
| 操作 | いつ使うか |
|------|------------|
| **🔍 詳細** | HIGH/CRITICAL の内容確認 |
| **🚫 遮断** | 外部からの SQLi・C2 など明確な攻撃 IP |
| **✓ クローズ** | `scheduled_vuln_scan` やノイズ（安易な遮断は評判ダウン） |
| **⬆ エスカレ** | HIGH/CRITICAL の本番インシデント |

- シフト **3 分**、約 1 秒ごとにイベントが発生します。
- **脅威 100** でゲームオーバー。**85 未満** ＋ 評判でクリア傾向。
"""
        )

    if not write_csv:
        st.caption("終了時に未対応の HIGH / CRITICAL が残ると、スコアと評判が下がり、脅威が上がります。")

    col_a, col_b = st.columns([1, 2])
    with col_a:
        if st.button(
            "▶ シフト開始",
            type="primary",
            disabled=st.session_state.started and not st.session_state.ended,
            use_container_width=True,
        ):
            st.session_state.started = True
            st.session_state.ended = False
            st.session_state.finalized = False
            st.session_state.shift_missed_count = 0
            st.session_state.pop("training_action_history", None)
            st.session_state.pop(TRAINING_SHIFT_KEY, None)
            st.session_state.game = SOC.GameState()
            if not write_csv:
                state = st.session_state.game
                _observe_training_threat(state, at=state.start_time)
            st.session_state.rng = random.Random()
            st.session_state.last_sim_time = time.time()
            st.session_state.feedback = "シフトを開始しました。ログを監視してください。"
            st.rerun()
        if st.button("リセット", use_container_width=True):
            _reset_game()
            st.session_state.feedback = "リセットしました。"
            st.rerun()

    with col_b:
        if write_csv and st.session_state.feedback:
            st.info(st.session_state.feedback)

    if st.session_state.ended:
        vic = st.session_state.victory
        reason = st.session_state.end_reason
        with state.lock:
            sc, rep, th = state.score, state.reputation, state.threat
        grade = _shift_grade(sc, rep)
        if not write_csv and st.session_state.started and TRAINING_SHIFT_KEY in st.session_state:
            results = st.session_state.setdefault(TRAINING_RESULTS_KEY, {})
            result = record_training_result(
                results, st.session_state[TRAINING_SHIFT_KEY], score=sc,
                grade=grade.split()[0], victory=vic, finished_at=time.time(),
            )
            sync_profile()
            st.caption(f'このシフトの獲得EXP　+{result["experience"]}')

        if vic is True:
            st.success(f"★ シフト終了 — {reason}")
        elif vic is False:
            st.error(f"ゲームオーバー / 不十分 — {reason}")
        else:
            st.warning(reason)

        m1, m2, m3 = st.columns(3)
        m1.metric("最終スコア", sc)
        m2.metric("最終評判", rep)
        m3.metric("最終脅威", f"{th:.1f}")
        st.markdown(f"**デブリーフ評価:** {grade}")
        missed = st.session_state.get("shift_missed_count", 0)
        if missed:
            st.warning(f"未対応の重大ログ {missed} 件：スコア −{5 * missed}、評判 −{2 * missed}、脅威 +{missed}（上限100）")

    _live_dashboard(write_csv)


if __name__ == "__main__":
    main()
