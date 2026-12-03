from pathlib import Path

from streamlit.testing.v1 import AppTest

import SOC
from simulator import career_session
from simulator.mission import load_mission
from simulator.monitoring import EXERCISE_EVENTS_KEY
from simulator.player import TRAINING_RESULTS_KEY
from simulator.training_monitoring import (
    TRAINING_RECORDS_KEY, TRAINING_START_TIMES_KEY, TRAINING_THREAT_KEY,
)

ROOT = Path(__file__).resolve().parents[1]


def run_page(name):
    return AppTest.from_file(str(ROOT / name), default_timeout=20).run()


def test_public_demo_progress_and_monitoring_are_isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("SOC_STORAGE_MODE", "session")
    db_path = tmp_path / "must-not-exist.sqlite3"
    monkeypatch.setenv("SOC_DB_PATH", str(db_path))

    def unexpected_database_call():
        raise AssertionError("公開デモでSQLiteにアクセスしました。")

    monkeypatch.setattr(career_session, "database_path", unexpected_database_call)
    home = run_page("app.py")
    assert not home.exception
    assert career_session.PLAYER_KEY not in home.session_state
    assert career_session.CODE_KEY not in home.session_state
    assert not home.text_input
    assert any("公開デモの成績" in item.value for item in home.markdown)

    mission_page = run_page("simulator/mission_page.py")
    mission = load_mission()
    for _ in range(2):
        mission_page.multiselect[0].set_value(mission["evidence"])
        mission_page.selectbox(key="demo_classification").select(mission["classification"])
        mission_page.selectbox(key="demo_severity").select(mission["severity"])
        mission_page.multiselect[1].set_value(mission["responses"])
        mission_page.text_area[0].set_value("証拠を確認しました。")
        mission_page.button[0].click().run()
        assert not mission_page.exception
        mission_page.button[0].click().run()
    events = mission_page.session_state[EXERCISE_EVENTS_KEY]
    assert [row["result"]["experience"] for row in events if "result" in row] == [100, 0]

    def spawn(state, rng):
        if not state.logs:
            event = SOC.LogEvent(
                1, state.start_time, "LOW", "192.0.2.10", "demo", "架空ログ", "-",
                SOC.EventKind.MAINTENANCE, True, False,
            )
            state.logs.append(event)
            state.log_by_id[event.log_id] = event
        return state.logs[0]

    monkeypatch.setattr(SOC, "spawn_event", spawn)
    shift = run_page("simulator/training_page.py")
    shift.button[0].click().run()
    shift.session_state.game.score = 65
    shift.session_state.game.shift_ended = True
    shift.run()
    assert not shift.exception
    assert [row["experience"] for row in shift.session_state[TRAINING_RESULTS_KEY].values()] == [65]

    dashboard = AppTest.from_file(str(ROOT / "simulator/dashboard_page.py"), default_timeout=20)
    dashboard.session_state[EXERCISE_EVENTS_KEY] = events
    for key in (TRAINING_RESULTS_KEY, TRAINING_RECORDS_KEY, TRAINING_START_TIMES_KEY, TRAINING_THREAT_KEY):
        dashboard.session_state[key] = shift.session_state[key]
    dashboard.run()
    assert not dashboard.exception
    metrics = {metric.label: metric.value for metric in dashboard.metric}
    assert metrics["累計EXP"] == "165"
    assert metrics["演習完了数"] == "3"
    assert metrics["TRAININGイベント数"] == "1"
    assert len(dashboard.get("vega_lite_chart")) == 7

    visitor = run_page("simulator/dashboard_page.py")
    assert not visitor.exception
    assert next(metric.value for metric in visitor.metric if metric.label == "累計EXP") == "0"
    assert len(visitor.get("vega_lite_chart")) == 3
    assert not db_path.exists()


def test_public_mode_can_be_selected_through_streamlit_secrets(monkeypatch):
    monkeypatch.delenv("SOC_STORAGE_MODE", raising=False)
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=20)
    app.secrets["SOC_STORAGE_MODE"] = "session"
    app.run()
    assert not app.exception
    assert career_session.PLAYER_KEY not in app.session_state


def test_invalid_mode_stops_without_creating_database(monkeypatch, tmp_path):
    monkeypatch.setenv("SOC_STORAGE_MODE", "invalid")
    db_path = tmp_path / "career.sqlite3"
    monkeypatch.setenv("SOC_DB_PATH", str(db_path))
    app = run_page("app.py")
    assert not app.exception
    assert "SOC_STORAGE_MODE" in app.error[0].value
    assert not db_path.exists()
