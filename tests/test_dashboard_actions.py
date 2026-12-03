from pathlib import Path

from streamlit.testing.v1 import AppTest

from simulator.mission import load_mission
from simulator.monitoring import (
    DASHBOARD_OVERRIDES_KEY, EXERCISE_EVENTS_KEY, apply_alert_action,
    load_snapshot, record_response, start_exercise,
)

ROOT = Path(__file__).resolve().parents[1]


def test_dashboard_buttons_update_only_the_target_alert():
    page = AppTest.from_file(str(ROOT / "simulator/dashboard_page.py"), default_timeout=20).run()
    page.button(key="alert_ALT-007_detail").click().run()
    assert not page.exception
    assert any("ALT-007 の詳細と操作履歴" in item.value for item in page.markdown)
    assert page.metric[1].value == "2"
    page.button(key="alert_ALT-007_escalate").click().run()
    assert page.button(key="alert_ALT-007_escalate").proto.disabled
    page.button(key="alert_ALT-007_block").click().run()
    assert page.metric[3].value == "2"
    assert page.button(key="alert_ALT-007_close").proto.disabled
    page.button(key="alert_ALT-007_detail").click().run()

    page.button(key="alert_ALT-006_close").click().run()
    assert page.metric[4].value == "3"
    overrides = page.session_state[DASHBOARD_OVERRIDES_KEY]
    assert [entry["action"] for entry in overrides["ALT-007"]["history"]] == [
        "detail", "escalate", "block",
    ]
    assert overrides["ALT-007"]["status"] == "resolved"
    assert overrides["ALT-006"]["status"] == "false_positive"
    assert not page.button(key="alert_ALT-004_close").proto.disabled
    assert next(row for row in load_snapshot()["alerts"] if row["id"] == "ALT-007")["status"] == "open"


def test_exercise_details_and_submit_preserve_dashboard_disposition():
    mission = load_mission()
    events = []
    alert = start_exercise(events, mission)
    page = AppTest.from_file(str(ROOT / "simulator/dashboard_page.py"), default_timeout=20)
    page.session_state[EXERCISE_EVENTS_KEY] = events
    page.run()
    page.button(key="alert_EX-001_detail").click().run()
    assert page.dataframe[0].value["ID"].tolist() == [row["ID"] for row in mission["logs"]]
    page.button(key="alert_EX-001_close").click().run()
    alert = page.session_state[EXERCISE_EVENTS_KEY][0]
    assert not apply_alert_action(alert, "block", "2026-12-03 09:00:00")
    record_response(alert, mission, mission["responses"])
    assert alert["status"] == "false_positive"
    assert alert["submitted"]
    assert not alert["telemetry"]
