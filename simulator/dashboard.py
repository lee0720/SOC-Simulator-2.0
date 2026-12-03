"""架空の監視スナップショットを表示するダッシュボード。"""

from datetime import datetime, timedelta, timezone

import altair as alt
import pandas as pd
import streamlit as st

from simulator.career_session import sync_profile
from simulator.monitoring import (
    ALERT_ACTIONS, DASHBOARD_OVERRIDES_KEY, STATUS_LABELS, alert_action_allowed, apply_alert_action,
    severity_counts, summarize,
)
from simulator.event_adapters import JST
from simulator.title import show_profile
from simulator.training_analysis import (
    RESPONSE_LABELS, summarize_training, training_timeline,
)

# 色だけに頼らず、英語の重大度と日本語を併記する。
SEVERITY_LABELS = {
    "CRITICAL": "CRITICAL · 重大",
    "HIGH": "HIGH · 高",
    "MEDIUM": "MEDIUM · 中",
    "LOW": "LOW · 低",
}
SEVERITY_COLORS = ["#F87171", "#FBBF24", "#38BDF8", "#4ADE80"]
SEVERITY_MARKERS = dict(zip(SEVERITY_LABELS, ("🔴", "🟡", "🔵", "🟢")))


def show_trend(buckets, fields, labels, colors, unit):
    # 色と凡例に加え、点とツールチップで値を確認できるようにする。
    rows = pd.DataFrame(buckets).rename(columns=fields)
    rows = rows.melt(id_vars="time", value_vars=labels, var_name="系列", value_name="値")
    chart = alt.Chart(rows).mark_line(point=True).encode(
        x=alt.X("time:O", title="時刻 (JST)", axis=alt.Axis(labelAngle=0)),
        y=alt.Y("値:Q", title=unit),
        color=alt.Color("系列:N", scale=alt.Scale(domain=labels, range=colors), legend=alt.Legend(orient="top")),
        strokeDash=alt.StrokeDash("系列:N", legend=None),
        tooltip=[alt.Tooltip("time:O", title="時刻 (JST)"), "系列:N", "値:Q"],
    ).properties(height=190)
    st.altair_chart(chart, width="stretch")


def show_dashboard(snapshot, training=None, threat_history=None, start_times=None):
    st.title("監視ダッシュボード")
    st.caption("SOC監視コンソール · 検知と対応状況を確認 / 固定データ＋演習観測 · JST")
    st.caption("上部のKPIと監視グラフは固定観測とMISSIONの集計です。")
    totals = summarize(snapshot)
    metrics = [
        ("監視イベント総数", "events"),
        ("未対応アラート", "open"),
        ("重大インシデント", "critical"),
        ("対応済みインシデント", "resolved"),
        ("誤検知", "false_positive"),
        ("調査中アラート", "investigating"),
    ]
    for column, (label, key) in zip(st.columns(len(metrics)), metrics):
        column.metric(label, f"{totals[key]:,}", border=True)

    alerts_tab, trends_tab, player_tab, training_tab = st.tabs((
        "最新アラート", "監視グラフ", "プレイヤー", "TRAINING分析",
    ))
    with alerts_tab:
        source = st.selectbox("データ出所", ("すべて", "MISSION", "TRAINING", "FIXED"))
        if source != "TRAINING":
            show_alerts(snapshot, source)
        if source in {"すべて", "TRAINING"}:
            show_training_events(training or {})
    with trends_tab:
        show_charts(snapshot)
    with player_tab:
        show_profile()
    with training_tab:
        show_training_analysis(training or {}, threat_history or {}, start_times or {})


def show_charts(snapshot):
    traffic, authentication = st.columns(2)
    with traffic:
        st.subheader("ネットワークトラフィック")
        show_trend(snapshot["buckets"], {"inbound": "受信", "outbound": "送信"},
                   ["受信", "送信"], ["#38BDF8", "#4ADE80"], "MB / 5分")
    with authentication:
        st.subheader("認証成功・失敗")
        show_trend(snapshot["buckets"], {"auth_ok": "成功", "auth_fail": "失敗"},
                   ["成功", "失敗"], ["#4ADE80", "#FBBF24"], "件 / 5分")

    st.subheader("アラートの重大度別件数")
    st.caption("CRITICAL 重大（赤） / HIGH 高（黄） / MEDIUM 中（青） / LOW 低（緑）。色と文字の両方で区別します。")
    counts = severity_counts(snapshot["alerts"])
    labels = [SEVERITY_LABELS[severity] for severity in counts]
    chart_data = pd.DataFrame({"重大度": labels, "件数": list(counts.values())})
    chart = alt.Chart(chart_data).mark_bar().encode(
        x=alt.X("件数:Q", axis=alt.Axis(tickMinStep=1)),
        y=alt.Y("重大度:N", sort=labels),
        color=alt.Color(
            "重大度:N",
            scale=alt.Scale(domain=labels, range=SEVERITY_COLORS),
            legend=None,
        ),
        tooltip=["重大度:N", "件数:Q"],
    ).properties(height=160)
    st.altair_chart(chart, width="stretch")



ALERT_ROW_STYLE = """
<style>
@media (max-width: 900px) {
  [class*="st-key-alert_row_"] [data-testid="stHorizontalBlock"] {
    flex-wrap: wrap;
  }
  [class*="st-key-alert_row_"] [data-testid="stColumn"] {
    flex: 1 1 11rem !important;
    min-width: 0 !important;
  }
  [class*="st-key-alert_row_"] [data-testid="stColumn"]:nth-child(n+4) {
    flex-basis: 40% !important;
  }
}
[class*="st-key-alert_row_"] [data-testid="stButton"] button,
[class*="st-key-alert_row_"] [data-testid="stText"] {
  white-space: normal;
  overflow-wrap: anywhere;
}
</style>
"""
ACTION_ICONS = {
    "detail": "🔍", "block": "🚫", "close": ":material/check:",
    "escalate": ":material/arrow_upward:",
}


def handle_alert_action(alert, action):
    if alert.get("origin", "固定") == "固定":
        overrides = st.session_state.setdefault(DASHBOARD_OVERRIDES_KEY, {})
        alert = overrides.setdefault(alert["id"], dict(alert))

    timestamp = datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d %H:%M:%S")
    changed = apply_alert_action(alert, action, timestamp)
    if changed:
        sync_profile()
    if action == "detail":
        st.session_state.dashboard_detail = alert["id"]
    elif changed:
        st.session_state.dashboard_alert_feedback = (
            f'{alert["id"]}：{ALERT_ACTIONS[action]}を記録しました。'
            f'状態：{STATUS_LABELS[alert["status"]]}'
        )


def show_alert_details(alert):
    st.markdown(f'**{alert["id"]} の詳細と操作履歴**')
    logs = [
        {key: value for key, value in row.items() if key != "観測値"}
        for row in alert.get("logs", ())
    ]
    if logs:
        st.dataframe(logs, hide_index=True, width="stretch")
    else:
        st.caption("固定の監視データです。検知概要と送信元・宛先を表示しています。")
        st.text(f'{alert["time"]} JST · {alert["category"]} · {alert["source"]} → {alert["destination"]}')
    for entry in reversed(alert.get("history", ())):
        st.text(
            f'{entry["at"]} JST · {ALERT_ACTIONS[entry["action"]]} · '
            f'{STATUS_LABELS[entry["before"]]} → {STATUS_LABELS[entry["after"]]}'
        )
    st.button(
        "詳細を閉じる", key=f'alert_hide_{alert["id"]}',
        on_click=st.session_state.pop, args=("dashboard_detail", None),
    )


def show_alerts(snapshot, source="すべて"):
    st.subheader("最新アラート")
    st.caption("各行の操作は模擬対応です。演習の採点やEXPはデモ演習の提出時に計算します。")
    st.html(ALERT_ROW_STYLE)
    feedback = st.session_state.pop("dashboard_alert_feedback", None)
    if feedback:
        st.success(feedback)
    for alert in snapshot["alerts"]:
        origin = "MISSION" if alert.get("origin") == "演習" else "FIXED"
        if source != "すべて" and origin != source:
            continue
        alert_id = alert["id"]
        severity = alert["severity"]
        with st.container(key=f"alert_row_{alert_id}", border=True):
            identity, address, status, *buttons = st.columns(
                [2.0, 1.55, 1.45, 0.85, 0.85, 1.05, 1.55], vertical_alignment="center",
            )
            identity.markdown(f'**{alert_id}** · {alert["time"]} JST')
            identity.text(alert["category"])
            address.caption("送信元 → 宛先")
            address.markdown(f'`{alert["source"]}` → `{alert["destination"]}`')
            status.markdown(f"**{SEVERITY_MARKERS[severity]} {SEVERITY_LABELS[severity]}**")
            status.caption(f'{STATUS_LABELS[alert["status"]]} · {origin}')
            for column, (action, label) in zip(buttons, ALERT_ACTIONS.items()):
                column.button(
                    label, icon=ACTION_ICONS[action], key=f"alert_{alert_id}_{action}",
                    help=f"{alert_id}：{label}", width="stretch",
                    disabled=not alert_action_allowed(alert, action),
                    on_click=handle_alert_action, args=(alert, action),
                )
            if st.session_state.get("dashboard_detail") == alert_id:
                show_alert_details(alert)


def show_training_events(shifts):
    st.subheader("TRAININGの監視イベント")
    records = [record for shift in shifts.values() for record in shift.values()]
    if not records:
        st.info("このセッションで記録したTRAININGイベントはまだありません。")
        return

    counts = st.columns(5)
    counts[0].metric("TRAININGイベント数", len(records))
    for column, (status, label) in zip(counts[1:], STATUS_LABELS.items()):
        column.metric(label, sum(record.status == status for record in records))

    rows = []
    for shift_number, records_in_shift in reversed(list(enumerate(shifts.values(), start=1))):
        for log_id, record in reversed(list(records_in_shift.items())):
            event = record.event
            rows.append({
                "シフト": shift_number,
                "ログID": log_id,
                "出所": "TRAINING",
                "時刻 (JST)": event.occurred_at.astimezone(JST).strftime("%H:%M:%S") if event.occurred_at else "—",
                "種別": event.event_type,
                "重大度": event.severity,
                "送信元IP": event.source_ip,
                "宛先IP": event.destination_ip,
                "状態": STATUS_LABELS[record.status],
                "記録": event.message,
                "操作件数": len(record.history),
            })
    st.dataframe(rows, hide_index=True, width="stretch")
    with st.expander("TRAININGの操作履歴"):
        entries = [
            (shift_number, log_id, entry)
            for shift_number, records_in_shift in enumerate(shifts.values(), start=1)
            for log_id, record in records_in_shift.items()
            for entry in record.history
        ]
        if not entries:
            st.caption("操作履歴はまだありません。")
        for shift_number, log_id, entry in sorted(
            entries, key=lambda row: row[2].occurred_at, reverse=True,
        ):
            timestamp = entry.occurred_at.astimezone(JST).strftime("%H:%M:%S")
            st.caption(
                f"シフト {shift_number} · ログ {log_id:04d} · {timestamp} JST · "
                f"{STATUS_LABELS[entry.before]} → {STATUS_LABELS[entry.after]}"
            )
            st.text(entry.result)


def show_training_timeline(shifts, threat_history, start_times, labels):
    st.markdown("**時系列イベント発生数（件 / 10秒）**")
    if not labels:
        st.caption("シフトを開始すると経過時間ごとの発生数を確認できます。")
        return

    selected = st.selectbox(
        "時系列グラフのシフト", tuple(labels), format_func=labels.__getitem__,
        index=len(labels) - 1, key="training_timeline_shift",
    )
    started_at = start_times.get(selected)
    if started_at is None:
        st.caption("このシフトには開始時刻の記録がありません。新しいシフトを開始してください。")
        return

    samples = threat_history.get(selected, ())
    elapsed = samples[-1].elapsed_seconds if samples else 0
    rows = training_timeline(shifts.get(selected, {}).values(), started_at, elapsed)
    height = 200
    intervals = alt.Chart(pd.DataFrame(rows)).encode(
        x=alt.X(
            "開始秒:Q", title="シフト開始からの経過時間（分:秒）",
            axis=alt.Axis(
                values=[row["開始秒"] for row in rows],
                labelExpr="format(floor(datum.value / 60), '02d') + ':' + format(datum.value % 60, '02d')",
                labelOverlap="greedy", grid=False,
            ),
            scale=alt.Scale(domain=[0, rows[-1]["終了秒"]], nice=False),
        ),
        x2="終了秒:Q",
    )
    bars = intervals.mark_bar(color="#38BDF8").encode(
        y=alt.Y("件数:Q", title="件 / 10秒", axis=alt.Axis(tickMinStep=1)),
    )
    # 棒の高さが0でも、区間内でツールチップを確認できるようにする。
    hover = intervals.mark_rect(opacity=0).encode(
        y=alt.value(0), y2=alt.value(height),
        tooltip=[
            alt.Tooltip("経過時間:N", title="区間開始（分:秒）"),
            "実際の発生時刻 (JST):N", "件数:Q",
        ],
    )
    st.altair_chart((bars + hover).properties(height=height), width="stretch")


def show_training_analysis(shifts, threat_history, start_times):
    st.subheader("TRAINING分析")
    st.caption("現在のセッションに記録されたシフトを対象に集計しています。")
    shift_ids = tuple(dict.fromkeys((*shifts, *threat_history)))
    labels = {shift_id: f"シフト {index}" for index, shift_id in enumerate(shift_ids, 1)}
    show_training_timeline(shifts, threat_history, start_times, labels)

    _, severities, responses, total = summarize_training([
        record for shift in shifts.values() for record in shift.values()
    ])
    if total == 0:
        st.info("TRAININGイベントはまだありません。シフトを開始すると集計されます。")
    else:
        severity_column, response_column = st.columns(2)
        with severity_column:
            st.markdown("**重大度別イベント数（件）**")
            if total > sum(severities.values()):
                st.caption(f"INFO・その他の重大度 {total - sum(severities.values())} 件はこのグラフの対象外です。")
            severity_rows = pd.DataFrame({"重大度": list(severities), "件数": list(severities.values())})
            st.altair_chart(
                alt.Chart(severity_rows).mark_bar().encode(
                    y=alt.Y("重大度:N", sort=list(severities), title=None),
                    x=alt.X("件数:Q", axis=alt.Axis(tickMinStep=1)),
                    color=alt.Color(
                        "重大度:N", scale=alt.Scale(domain=list(severities), range=SEVERITY_COLORS),
                        legend=None,
                    ),
                    tooltip=["重大度:N", "件数:Q"],
                ).properties(height=150),
                width="stretch",
            )
        with response_column:
            st.markdown("**対応状況（件）**")
            st.caption("各イベントを最後の対応操作で1件に分類します。詳細確認だけの場合は未対応です。")
            response_rows = pd.DataFrame([
                {"対応": RESPONSE_LABELS[action], "件数": count} for action, count in responses.items()
            ])
            st.altair_chart(
                alt.Chart(response_rows).mark_bar(color="#38BDF8").encode(
                    y=alt.Y("対応:N", sort=list(RESPONSE_LABELS.values()), title=None),
                    x=alt.X("件数:Q", axis=alt.Axis(tickMinStep=1)),
                    tooltip=["対応:N", "件数:Q"],
                ).properties(height=150),
                width="stretch",
            )

    st.markdown("**脅威レベルの推移（ポイント）**")
    if not threat_history:
        st.caption("記録された脅威レベルはまだありません。")
        return
    selected = st.selectbox(
        "脅威グラフのシフト", tuple(threat_history), format_func=labels.__getitem__,
        index=len(threat_history) - 1,
    )
    samples = threat_history[selected]
    threat_rows = pd.DataFrame([
        {"秒": sample.elapsed_seconds, "脅威": sample.threat, "順序": index}
        for index, sample in enumerate(samples)
    ])
    st.altair_chart(
        alt.Chart(threat_rows).mark_line(point=True, color="#F87171").encode(
            x=alt.X("秒:Q", title="シフト開始からの経過時間（秒）"),
            y=alt.Y("脅威:Q", title="脅威レベル（ポイント）", scale=alt.Scale(domain=[0, 100])),
            order=alt.Order("順序:Q"),
            tooltip=["秒:Q", "脅威:Q"],
        ).properties(height=190),
        width="stretch",
    )
