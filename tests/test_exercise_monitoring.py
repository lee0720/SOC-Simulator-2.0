from copy import deepcopy
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from simulator.mission import MISSIONS, load_mission
from simulator.monitoring import (
    EXERCISE_EVENTS_KEY, TELEMETRY_FIELDS, load_snapshot, merge_exercise_events, record_response,
    severity_counts, start_exercise, summarize,
)

ROOT = Path(__file__).resolve().parents[1]


def test_observations_and_response_are_counted_once():
    mission = load_mission()
    fixed = load_snapshot()
    original = deepcopy(fixed)
    events = []

    alert = start_exercise(events, mission)
    assert start_exercise(events, mission) is alert
    opened = merge_exercise_events(fixed, events)
    assert opened["alerts"][0]["status"] == "open"
    assert summarize(opened)["open"] == summarize(fixed)["open"] + 1
    assert severity_counts(opened["alerts"])["HIGH"] == severity_counts(fixed["alerts"])["HIGH"] + 1
    bucket = next(bucket for bucket in opened["buckets"] if bucket["time"] == "09:10")
    assert bucket["auth_fail"] == 21
    assert bucket["auth_ok"] == 53
    assert bucket["outbound"] == pytest.approx(33.1)

    record_response(alert, mission, mission["responses"])
    record_response(alert, mission, mission["responses"])
    resolved = merge_exercise_events(fixed, events)
    assert summarize(resolved)["open"] == summarize(fixed)["open"]
    assert summarize(resolved)["resolved"] == summarize(fixed)["resolved"] + 1
    assert summarize(resolved)["events"] == summarize(opened)["events"] + 1
    followup = next(bucket for bucket in resolved["buckets"] if bucket["time"] == "09:20")
    assert followup["auth_fail"] == 25 and followup["outbound"] == 57.1
    assert fixed == original

    retry = start_exercise(events, mission)
    record_response(retry, mission, [mission["monitoring"]["false_positive_action"]])
    false_positive = merge_exercise_events(fixed, events)
    assert retry["id"] != alert["id"]
    assert summarize(false_positive)["false_positive"] == summarize(fixed)["false_positive"] + 1
    assert false_positive["alerts"][0]["id"] == retry["id"]


def test_dashboard_renders_exercise_state_after_submission():
    mission = load_mission()
    page = AppTest.from_file(str(ROOT / "simulator/mission_page.py"), default_timeout=20).run()
    page.text_input[0].set_value("認証").run()
    assert len(page.session_state[EXERCISE_EVENTS_KEY]) == 1
    assert page.session_state[EXERCISE_EVENTS_KEY][0]["status"] == "investigating"
    page.multiselect[0].set_value(mission["evidence"])
    page.selectbox[1].select(mission["classification"])
    page.selectbox[2].select(mission["severity"])
    page.multiselect[1].set_value(mission["responses"])
    page.button[0].click().run()
    assert not page.exception

    dashboard = AppTest.from_file(str(ROOT / "simulator/dashboard_page.py"), default_timeout=20)
    dashboard.session_state[EXERCISE_EVENTS_KEY] = page.session_state[EXERCISE_EVENTS_KEY]
    dashboard.run()
    assert not dashboard.exception
    assert dashboard.button[0].key == "alert_EX-001_detail"
    assert dashboard.button(key="alert_EX-001_block").proto.disabled
    assert any(item.value == "対応済み · MISSION" for item in dashboard.caption)
    assert dashboard.metric[3].value == "2"
    history = dashboard.dataframe[0].value.iloc[0]
    assert history["アラートID"] == "EX-001"
    assert history["得点"] == 90
    assert history["調査精度"] == "30 / 30"
    assert history["対応適切性"] == "25 / 25"
    assert history["獲得EXP"] == 90
    assert len(dashboard.get("vega_lite_chart")) == 3


def test_escalation_only_leaves_alert_investigating():
    events = []
    mission = load_mission()
    alert = start_exercise(events, mission)
    record_response(alert, mission, [mission["responses"][1]])
    assert alert["status"] == "investigating"
    assert not alert["telemetry"]


@pytest.mark.parametrize("selection", tuple(MISSIONS))
def test_chart_totals_reconcile_with_the_same_records_used_in_each_mission(selection):
    fixed = load_snapshot()
    mission = load_mission(selection)
    events = []
    alert = start_exercise(events, mission)
    assert alert["logs"] == mission["logs"]
    merged = merge_exercise_events(fixed, events)
    for field in TELEMETRY_FIELDS:
        baseline = sum(bucket[field] for bucket in fixed["buckets"])
        total = sum(bucket[field] for bucket in merged["buckets"])
        contribution = sum(log["観測値"][field] for log in mission["logs"])
        assert total == pytest.approx(baseline + contribution)
