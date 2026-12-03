"""ダッシュボードのページ入口。"""

import streamlit as st

from simulator.dashboard import show_dashboard
from simulator.monitoring import (
    DASHBOARD_OVERRIDES_KEY, EXERCISE_EVENTS_KEY, load_snapshot, merge_exercise_events,
)

from simulator.training_monitoring import (
    TRAINING_RECORDS_KEY, TRAINING_START_TIMES_KEY, TRAINING_THREAT_KEY,
)

events = st.session_state.get(EXERCISE_EVENTS_KEY, [])
try:
    snapshot = load_snapshot()
except (OSError, ValueError):
    st.error("監視データを読み込めませんでした。時間をおいてページを開き直してください。")
else:
    current = merge_exercise_events(snapshot, events)
    overrides = st.session_state.get(DASHBOARD_OVERRIDES_KEY, {})
    current["alerts"] = [overrides.get(alert["id"], alert) for alert in current["alerts"]]
    training = st.session_state.get(TRAINING_RECORDS_KEY, {})
    threat_history = st.session_state.get(TRAINING_THREAT_KEY, {})
    start_times = st.session_state.get(TRAINING_START_TIMES_KEY, {})
    show_dashboard(current, training, threat_history, start_times)
