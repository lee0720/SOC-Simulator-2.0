"""Streamlitの演習状態と永続プロフィールを接続する。"""

import os
import sqlite3
from datetime import datetime, timezone
from uuid import uuid4

import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError

from simulator.monitoring import DASHBOARD_OVERRIDES_KEY, EXERCISE_EVENTS_KEY
from simulator.player import TRAINING_RESULTS_KEY
from simulator.storage import (
    SessionRevoked, create_player, database_path, load_actions, load_profile, restore_player,
    rotate_code, save_progress, validate_session,
)
from simulator.training_monitoring import TRAINING_RECORDS_KEY

PLAYER_KEY = "career_player_id"
CODE_KEY = "career_recovery_code"
SAVED_KEY = "career_saved_results"
ERROR_KEY = "career_storage_error"
REVOKED_KEY = "career_session_revoked"
STORAGE_ERRORS = (OSError, sqlite3.Error)
SAVE_ERROR = "成績を保存できませんでした。このセッションの記録を保持し、次の操作時に再試行します。"


def storage_mode():
    """公開環境の推測を避け、環境変数またはStreamlit Secretsで明示する。"""
    mode = os.environ.get("SOC_STORAGE_MODE")
    if mode is None:
        try:
            mode = st.secrets.get("SOC_STORAGE_MODE", "sqlite")
        except StreamlitSecretNotFoundError:
            mode = "sqlite"
    if mode not in ("sqlite", "session"):
        raise ValueError("SOC_STORAGE_MODE には sqlite または session を指定してください。")
    return mode


def _revoke_session():
    st.session_state.clear()
    st.session_state[REVOKED_KEY] = True


def check_profile_access():
    state = st.session_state
    if state.get(REVOKED_KEY):
        return False
    try:
        validate_session(database_path(), state[PLAYER_KEY], state.get(CODE_KEY, ""))
    except SessionRevoked:
        _revoke_session()
        return False
    except STORAGE_ERRORS:
        state[ERROR_KEY] = "プロフィールを確認できませんでした。画面を再読み込みしてください。"
        return False
    return True


@st.fragment(run_every=5)
def watch_profile_access():
    if not check_profile_access():
        st.rerun()


def initialize_profile():
    if storage_mode() == "session":
        return
    state = st.session_state
    if state.get(REVOKED_KEY):
        return
    if PLAYER_KEY not in state:
        try:
            state[PLAYER_KEY], state[CODE_KEY] = create_player(database_path())
        except STORAGE_ERRORS:
            state[ERROR_KEY] = SAVE_ERROR
            return
    sync_profile()


def sync_profile():
    state = st.session_state
    if PLAYER_KEY not in state or storage_mode() == "session":
        return False

    missions, actions = [], []
    mission_events = state.get(EXERCISE_EVENTS_KEY, [])
    fixed_alerts = state.get(DASHBOARD_OVERRIDES_KEY, {}).values()
    for origin, alerts in (("MISSION", mission_events), ("FIXED", fixed_alerts)):
        for alert in alerts:
            if "persistence_id" not in alert:
                alert["persistence_id"] = uuid4().hex
            key = alert["persistence_id"]
            for index, entry in enumerate(alert.get("history", ())):
                actions.append((origin, key, index, {"アラートID": alert["id"], **entry}))
            if origin == "MISSION" and "result" in alert:
                missions.append({
                    field: alert[field] for field in ("id", "mission_id", "category", "persistence_id", "result")
                })
                result = alert["result"]
                finished_at = result.get("finished_at")
                actions.append((origin, key, -1, {
                    "アラートID": alert["id"], "action": "submit",
                    "responses": result.get("responses", []),
                    "at": datetime.fromtimestamp(finished_at, timezone.utc).isoformat() if finished_at else None,
                }))

    for records in state.get(TRAINING_RECORDS_KEY, {}).values():
        for record in records.values():
            for index, entry in enumerate(record.history):
                actions.append(("TRAINING", record.event.event_id, index, {
                    "action": entry.action, "at": entry.occurred_at.isoformat() if entry.occurred_at else None,
                    "before": entry.before, "after": entry.after, "result": entry.result,
                }))

    try:
        state[SAVED_KEY] = save_progress(
            database_path(), state[PLAYER_KEY], missions, state.get(TRAINING_RESULTS_KEY, {}), actions,
            session_code=state.get(CODE_KEY, ""),
        )
    except SessionRevoked:
        _revoke_session()
        st.rerun()
    except STORAGE_ERRORS:
        state[ERROR_KEY] = SAVE_ERROR
        return False

    committed = {row["persistence_id"]: row["result"]["experience"] for row in state[SAVED_KEY][0]}
    for alert in mission_events:
        if "result" in alert:
            alert["result"]["experience"] = committed[alert["persistence_id"]]
    state.pop(ERROR_KEY, None)
    return True


def profile_results():
    state = st.session_state
    if storage_mode() == "session":
        return state.get(EXERCISE_EVENTS_KEY, []), state.get(TRAINING_RESULTS_KEY, {})
    if state.get(REVOKED_KEY) or (PLAYER_KEY in state and not check_profile_access()):
        return [], {}
    stored_missions, stored_shifts = state.get(SAVED_KEY, ([], {}))
    stored_ids = {row["persistence_id"] for row in stored_missions}
    pending = [
        row for row in state.get(EXERCISE_EVENTS_KEY, [])
        if row.get("persistence_id") not in stored_ids
    ]
    return [*stored_missions, *pending], {**state.get(TRAINING_RESULTS_KEY, {}), **stored_shifts}


def _restore():
    if storage_mode() == "session":
        return
    state = st.session_state
    code = state.get("career_code_input", "").strip()
    state.pop("career_code_input", None)
    try:
        player = restore_player(database_path(), code)
        if player is None:
            state["career_message"] = "復元コードを確認してください。"
            return
        current = state.get(PLAYER_KEY)
        if current == player and state.get(CODE_KEY) == code:
            sync_profile()
            return
        if current == player:
            # 以前の演習データを新しい資格情報で再送信しない。
            current = None
        if current is not None and not sync_profile():
            state["career_message"] = "現在の成績を保存してから復元してください。"
            return
        restored = load_profile(database_path(), player, session_code=code)
    except SessionRevoked:
        state["career_message"] = "復元コードが更新されました。最新のコードを入力してください。"
        return
    except STORAGE_ERRORS:
        state["career_message"] = "プロフィールの復元に失敗しました。時間をおいて再試行してください。"
        return

    # 復元先のプロフィールに復元前の演習状態を混ぜない。
    state.clear()
    state[PLAYER_KEY], state[CODE_KEY], state[SAVED_KEY] = player, code, restored
    state["career_message"] = "プロフィールを復元しました。"


def _rotate():
    state = st.session_state
    if storage_mode() == "session" or PLAYER_KEY not in state:
        return
    try:
        state[CODE_KEY] = rotate_code(
            database_path(), state[PLAYER_KEY], session_code=state.get(CODE_KEY, ""),
        )
        state["career_message"] = "復元コードを再発行しました。再発行した画面以外のセッションは無効になります。"
    except SessionRevoked:
        _revoke_session()
    except STORAGE_ERRORS:
        state["career_message"] = "復元コードを再発行できませんでした。"


def show_recovery():
    if storage_mode() == "session":
        return
    state = st.session_state
    if PLAYER_KEY in state:
        st.caption(f'プレイヤーID　{state[PLAYER_KEY]}')
        st.caption("プロフィールを切り替える前に、現在の復元コードも安全な場所に控えてください。")
        with st.expander("現在の復元コードを確認"):
            st.code(state[CODE_KEY], language=None)
            st.caption("復元コードを知っている人はプロフィールを開けます。共有せずに保管してください。")
            st.button("復元コードを再発行", on_click=_rotate)
    with st.form("career_restore"):
        st.text_input("復元コード", type="password", max_chars=128, key="career_code_input")
        st.form_submit_button("プロフィールを復元", on_click=_restore)
    if message := state.pop("career_message", None):
        st.info(message)


def show_saved_actions():
    if storage_mode() == "session":
        return
    player = st.session_state.get(PLAYER_KEY)
    if player is None:
        return
    with st.expander("保存済みの対応履歴"):
        try:
            actions = load_actions(database_path(), player, session_code=st.session_state.get(CODE_KEY, ""))
        except SessionRevoked:
            _revoke_session()
            st.rerun()
        except STORAGE_ERRORS:
            st.warning("対応履歴を読み込めませんでした。")
            return
        if actions:
            st.dataframe(actions, hide_index=True, width="stretch")
        else:
            st.caption("対応履歴はまだありません。")
