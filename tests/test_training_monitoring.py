from pathlib import Path

from streamlit.testing.v1 import AppTest

import SOC
from simulator.mission import load_mission
from simulator.monitoring import EXERCISE_EVENTS_KEY, start_exercise
from simulator.training_monitoring import TRAINING_RECORDS_KEY, TRAINING_START_TIMES_KEY

ROOT = Path(__file__).resolve().parents[1]


def test_training_monitoring_preserves_engine_results_and_deduplicates(monkeypatch):
    def spawn(state, rng):
        if not state.logs:
            for log_id, ip, malicious in (
                (1, "192.0.2.30", True), (2, "192.0.2.30", True),
                (3, "192.0.2.40", False), (4, "192.0.2.50", True),
            ):
                event = SOC.LogEvent(
                    log_id, 0, "HIGH" if malicious else "LOW", ip, "demo", "架空ログ",
                    "-", SOC.EventKind.MAINTENANCE, malicious, False,
                )
                state.logs.append(event)
                state.log_by_id[log_id] = event
        return state.logs[-1]

    monkeypatch.setattr(SOC, "spawn_event", spawn)
    shift = AppTest.from_file(str(ROOT / "simulator/training_page.py"), default_timeout=20).run()
    shift.button[0].click().run().run()
    shifts = shift.session_state[TRAINING_RECORDS_KEY]
    records, = shifts.values()
    assert len(records) == 4
    assert not any(record.history for record in records.values())

    shift.button(key="shift_action_1_遮断（模擬）").click().run()
    shift.button(key="shift_action_3_クローズ").click().run()
    shift.button(key="shift_action_4_エスカレーション").click().run().run()
    assert not shift.exception
    assert len(records) == 4
    assert [record.status for record in records.values()] == [
        "resolved", "resolved", "false_positive", "investigating",
    ]
    assert [record.history[0].action for record in records.values()] == [
        "block", "block", "close", "escalate",
    ]
    assert all(len(record.history) == 1 for record in records.values())
    assert records[2].history[0].before == "open"
    assert records[2].history[0].after == "resolved"
    assert records[2].history[0].result == shift.session_state.training_action_history[0]

    shift.button[1].click().run()  # リセット
    shift.button[0].click().run()
    assert len(shifts) == 2
    assert len({record.event.event_id for group in shifts.values() for record in group.values()}) == 8

    events = []
    start_exercise(events, load_mission())
    dashboard = AppTest.from_file(str(ROOT / "simulator/dashboard_page.py"), default_timeout=20)
    dashboard.session_state[EXERCISE_EVENTS_KEY] = events
    dashboard.run()
    baseline = [metric.value for metric in dashboard.metric[:6]]
    charts = [chart.proto.SerializeToString() for chart in dashboard.get("vega_lite_chart")]

    dashboard.session_state[TRAINING_RECORDS_KEY] = shifts
    dashboard.session_state[TRAINING_START_TIMES_KEY] = shift.session_state[TRAINING_START_TIMES_KEY]
    dashboard.run()
    assert not dashboard.exception
    assert [metric.value for metric in dashboard.metric[:6]] == baseline
    rendered_charts = dashboard.get("vega_lite_chart")
    assert [chart.proto.SerializeToString() for chart in rendered_charts[:3]] == charts
    assert len(rendered_charts) == 6
    assert next(metric.value for metric in dashboard.metric if metric.label == "TRAININGイベント数") == "8"
    dashboard.selectbox[0].select("TRAINING").run()
    assert not dashboard.button
    assert set(dashboard.dataframe[0].value["出所"]) == {"TRAINING"}
    assert any("ログ 0004" in item.value for item in dashboard.text)
    dashboard.selectbox[0].select("MISSION").run()
    assert dashboard.button[0].key == "alert_EX-001_detail"
    assert not any(button.key.startswith("alert_ALT") for button in dashboard.button)
    dashboard.selectbox[0].select("FIXED").run()
    assert dashboard.button[0].key == "alert_ALT-007_detail"
    assert not any(button.key.startswith("alert_EX") for button in dashboard.button)
