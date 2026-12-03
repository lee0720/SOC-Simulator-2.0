"""チュートリアルの調査、提出、結果表示。"""

from time import time

import streamlit as st

from simulator.career_session import sync_profile
from simulator.mission import MISSIONS, grade_mission, load_mission, score_rank
from simulator.monitoring import (
    ACTIVE_ATTEMPT_KEY, EXERCISE_EVENTS_KEY, STATUS_LABELS, find_attempt, mark_investigating,
    record_response, start_exercise,
)
from simulator.player import award_experience
from simulator.title import show_title

ATTEMPT_KEYS = (
    "demo_log_type", "demo_keyword", "demo_period", "demo_evidence",
    "demo_classification", "demo_severity", "demo_responses", "demo_note", ACTIVE_ATTEMPT_KEY,
)


def reset_attempt():
    for key in ATTEMPT_KEYS:
        st.session_state.pop(key, None)


def change_mission():
    reset_attempt()
    st.session_state.selected_exercise = st.session_state.mission_selection


def investigate_active_alert():
    events = st.session_state.get(EXERCISE_EVENTS_KEY, [])
    alert = find_attempt(events, st.session_state.get(ACTIVE_ATTEMPT_KEY))
    if alert is not None:
        mark_investigating(alert)


def show_result(mission, submission):
    st.title("結果と解説")
    result = submission["scores"]
    score = submission["score"]
    score_card, rank_card, evidence_card, response_card = st.columns(4)
    score_card.metric("総合スコア", f"{score} / 100")
    rank_card.metric("評価ランク", score_rank(score))
    evidence_card.metric("調査精度", f'{result["証拠"][0]} / 30')
    response_card.metric("対応の適切性", f'{result["対応"][0]} / 25')
    st.caption(f'{mission["title"]} · +{submission["experience"]} EXP（自己ベストの更新分）')
    retry, home = st.columns(2)
    retry.button("再挑戦する", type="primary", on_click=reset_attempt)
    home.page_link(st.Page(show_title, title="ホーム", default=True), label="ホームに戻る")
    st.table([
        {"項目": label, "得点": f"{points} / {maximum}"}
        for label, (points, maximum) in result.items()
    ])
    for label, field in (("判定", "classification"), ("重大度", "severity")):
        answer = submission[field]
        correct = answer == mission[field]
        st.write(f"{label}：{'正解' if correct else '不正解'}（あなたの回答：{answer}）")
    st.write(f'模範判定: {mission["classification"]} / 重大度: {mission["severity"]}')
    st.write(f'根拠のログ: {", ".join(mission["evidence"])}')
    st.write(mission["explanation"])

    with st.expander("証拠の振り返り"):
        for log in mission["logs"]:
            log_id = log["ID"]
            selected = log_id in submission["evidence"]
            required = log_id in mission["evidence"]
            if required:
                status = "適切な証拠" if selected else "見落とした証拠"
            else:
                status = "今回の根拠には不十分" if selected else "比較用ログ"
            st.write(f'{log_id} · {status}：{mission["log_reasons"][log_id]}')

    with st.expander("対応の振り返り"):
        for action, reason in zip(mission["response_options"], mission["response_reasons"]):
            recommended = action in mission["responses"]
            chosen = action in submission["responses"]
            if recommended:
                status = "適切な対応" if chosen else "追加したい対応"
            else:
                status = "今回選ぶには不十分" if chosen else "優先しない対応"
            st.write(f"{status} · {action}：{reason}")
    st.subheader("次に意識すること")
    advice = {
        "証拠": mission["hint"],
        "判定": "検知のラベルに加え、実際に何が起きたかを複数の記録で確認しましょう。",
        "重大度": mission["explanation"],
        "対応": "確認できた影響範囲をもとに、必要な封じ込めと証拠保全を優先しましょう。",
        "調査メモ": "観測した事実、根拠のログID、残る不確実性を短く記録しましょう。",
    }
    for label, (points, maximum) in result.items():
        if points < maximum:
            st.write(f"{label}：{advice[label]}")
    if score == 100:
        st.write("次は、この判定を変える追加証拠が何かを考えてみましょう。")
    st.caption("調査メモは記入の有無で採点しています。")


def show_mission():
    selection = st.radio(
        "ミッション", tuple(MISSIONS), horizontal=True,
        index=tuple(MISSIONS).index(st.session_state.get("selected_exercise", next(iter(MISSIONS)))),
        key="mission_selection", on_change=change_mission,
    )
    try:
        mission = load_mission(selection)
    except (OSError, ValueError):
        st.error("シナリオデータを読み込めませんでした。ミッションを選び直してください。")
        return
    events = st.session_state.setdefault(EXERCISE_EVENTS_KEY, [])
    alert = find_attempt(events, st.session_state.get(ACTIVE_ATTEMPT_KEY))
    if alert is None or alert["mission_id"] != mission["id"]:
        alert = start_exercise(events, mission)
        st.session_state[ACTIVE_ATTEMPT_KEY] = alert["id"]
    if "result" in alert:
        show_result(mission, alert["result"])
        return

    logs = [
        {key: value for key, value in row.items() if key != "観測値"}
        for row in alert.get("logs", mission["logs"])
    ]
    st.title(mission["title"])
    st.caption(f'{mission["id"]} / 架空のシナリオ · JST')
    st.subheader("1. アラートを確認する")
    alert_text = f'{alert["id"]}｜検知優先度：{mission["alert_severity"]}｜{mission["alert"]}'
    alert_box = {"高": st.error, "中": st.warning}
    alert_box[mission["alert_severity"]](alert_text)
    st.caption(f'アラートの状態：{STATUS_LABELS[alert["status"]]}')
    st.caption(mission["hint"])
    st.subheader("2. ログを調べて判断する")
    with st.expander("ログ検索・絞り込み"):
        log_types = tuple(dict.fromkeys(row["種別"] for row in logs))
        type_column, search_column = st.columns(2)
        log_type = type_column.selectbox("ログ種別", ("すべて", *log_types), key="demo_log_type", on_change=investigate_active_alert)
        keyword = search_column.text_input(
            "IP・キーワード", max_chars=100, key="demo_keyword", on_change=investigate_active_alert,
        ).strip().casefold()
        timestamps = sorted({row["時刻"] for row in logs})
        first, last = st.select_slider(
            "時刻範囲（JST）", options=timestamps, value=(timestamps[0], timestamps[-1]),
            key="demo_period", on_change=investigate_active_alert,
        )
    rows = [
        row for row in logs
        if (log_type == "すべて" or row["種別"] == log_type)
        and first <= row["時刻"] <= last
        and keyword in " ".join(row.values()).casefold()
    ]
    st.caption(f'{len(rows)} / {len(logs)} 件')
    if rows:
        st.dataframe(rows, hide_index=True, width="stretch")
    else:
        st.info("条件に一致するログがありません。")

    st.subheader("3. 判定と模擬対応を提出する")
    with st.form("demo_investigation"):
        evidence = st.multiselect(
            "根拠のログID", [row["ID"] for row in logs], key="demo_evidence",
        )
        verdict, priority = st.columns(2)
        classification = verdict.selectbox(
            "インシデント判定", mission["classification_options"], index=None, key="demo_classification",
        )
        severity = priority.selectbox(
            "重大度", ("低", "中", "高", "重大"), index=None, key="demo_severity",
        )
        responses = st.multiselect("模擬対応", mission["response_options"], key="demo_responses")
        note = st.text_area("調査メモ", max_chars=500, key="demo_note")
        st.caption("メモは記入の有無を採点します。対応はすべてゲーム内の模擬操作です。")
        submitted = st.form_submit_button("提出して結果を見る", type="primary")

    if submitted:
        mark_investigating(alert)
        if not all((evidence, classification, severity, responses)):
            st.error("証拠・判定・重大度・対応をすべて選んでください。")
        else:
            scores = grade_mission(mission, evidence, classification, severity, responses, note)
            score = sum(points for points, _ in scores.values())
            experience = award_experience(events, mission["id"], score)
            record_response(alert, mission, responses)
            alert["result"] = {
                "score": score,
                "experience": experience,
                "finished_at": time(),
                "scores": scores,
                "evidence": evidence,
                "classification": classification,
                "severity": severity,
                "responses": responses,
            }
            sync_profile()
            st.rerun()


show_mission()
