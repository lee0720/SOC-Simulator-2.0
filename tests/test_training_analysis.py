from datetime import datetime, timedelta, timezone
from pathlib import Path

from streamlit.testing.v1 import AppTest

import SOC
from simulator.event_models import AlertAction, Event
from simulator.training_analysis import summarize_training, training_timeline
from simulator.training_monitoring import (
    TRAINING_RECORDS_KEY, TRAINING_START_TIMES_KEY, TRAINING_THREAT_KEY,
    TrainingRecord, record_threat_sample,
)

ROOT = Path(__file__).resolve().parents[1]


def test_training_chart_totals_use_unique_events_and_last_response():
    when = datetime(2026, 12, 3, 0, 12, 45, tzinfo=timezone.utc)

    def record(event_id, severity, timestamp, *actions):
        return TrainingRecord(
            Event(event_id, "shift", timestamp, "training", severity=severity),
            history=[AlertAction(action, when, "open", "investigating") for action in actions],
        )

    blocked = record("1", "CRITICAL", when, "escalate", "block", "block", "detail")
    records = [
        blocked, blocked, record("2", "HIGH", when, "close"),
        record("3", "MEDIUM", when.replace(minute=13), "escalate"),
        record("4", "LOW", when.replace(minute=13), "detail"),
        record("5", "INFO", None),
    ]
    timeline, severity, response, total = summarize_training(records)
    assert [(slot.isoformat(), count) for slot, count in timeline.items()] == [
        ("2026-12-03T09:12:00+09:00", 2), ("2026-12-03T09:13:00+09:00", 2),
    ]
    assert severity == {"CRITICAL": 1, "HIGH": 1, "MEDIUM": 1, "LOW": 1}
    assert response == {"block": 1, "close": 1, "escalate": 1, "unhandled": 2}
    assert total == 5


def test_threat_observation_preserves_changes_and_handles_same_time():
    samples = []
    for elapsed, threat in ((0, 12), (1, 18), (1, 18), (1, 10), (0.9, 11)):
        record_threat_sample(samples, elapsed, threat)
    assert [(sample.elapsed_seconds, sample.threat) for sample in samples] == [
        (0, 12), (1, 18), (1, 10), (1, 11),
    ]


def test_analysis_tab_renders_empty_and_live_training_history(monkeypatch):
    dashboard = AppTest.from_file(str(ROOT / "simulator/dashboard_page.py"), default_timeout=20).run()
    assert not dashboard.exception
    assert any("TRAININGイベントはまだありません" in item.value for item in dashboard.info)
    assert len(dashboard.get("vega_lite_chart")) == 3

    def spawn(state, rng):
        if not state.logs:
            event = SOC.LogEvent(
                1, state.start_time, "HIGH", "192.0.2.8", "demo", "架空ログ", "-",
                SOC.EventKind.MAINTENANCE, True, False,
            )
            state.logs.append(event)
            state.log_by_id[event.log_id] = event
            state.threat = 20
        return state.logs[0]

    monkeypatch.setattr(SOC, "spawn_event", spawn)
    training = AppTest.from_file(str(ROOT / "simulator/training_page.py"), default_timeout=20).run()
    training.button[0].click().run()
    history = training.session_state[TRAINING_THREAT_KEY]
    samples, = history.values()
    assert samples[0].elapsed_seconds == 0 and samples[0].threat == 12
    assert samples[-1].threat == 20
    state = training.session_state.game
    state.cfg.threat_decay_per_sec = 0
    training.button(key="shift_action_1_遮断（模擬）").click().run()
    assert not training.exception
    assert samples[-1].threat == state.threat == 12

    dashboard.session_state[TRAINING_RECORDS_KEY] = training.session_state[TRAINING_RECORDS_KEY]
    starts = training.session_state[TRAINING_START_TIMES_KEY]
    dashboard.session_state[TRAINING_START_TIMES_KEY] = {**starts, "second": next(iter(starts.values()))}
    dashboard.session_state[TRAINING_THREAT_KEY] = {**history, "second": []}
    dashboard.run()
    assert not dashboard.exception
    assert len(dashboard.get("vega_lite_chart")) == 7
    selector = dashboard.selectbox(key="training_timeline_shift")
    assert selector.options == ["シフト 1", "シフト 2"]
    assert selector.value == "second"
    empty_chart = dashboard.get("vega_lite_chart")[3].proto.SerializeToString()
    selector.select(next(iter(starts))).run()
    assert not dashboard.exception
    assert dashboard.get("vega_lite_chart")[3].proto.SerializeToString() != empty_chart
    assert any(box.label == "脅威グラフのシフト" for box in dashboard.selectbox)


def test_training_timeline_uses_ten_second_bins_without_gaps():
    started = datetime(2026, 12, 3, 0, 12, 45, tzinfo=timezone.utc)

    def record(event_id, seconds):
        timestamp = None if seconds is None else started + timedelta(seconds=seconds)
        return TrainingRecord(Event(event_id, "shift", timestamp, "training"))

    first = record("first", 9.9)
    rows = training_timeline(
        [first, first, record("boundary", 10), record("before", -1), record("missing", None)],
        started.timestamp(), 40,
    )
    assert [(row["経過時間"], row["件数"]) for row in rows] == [
        ("00:00", 1), ("00:10", 1), ("00:20", 0), ("00:30", 0),
    ]
    assert rows[1]["実際の発生時刻 (JST)"] == "09:12:55"
    assert rows[2]["実際の発生時刻 (JST)"] == "発生なし"
    assert len(training_timeline([], started.timestamp(), 180)) == 18



def test_training_timeline_uses_the_same_precision_for_shift_start_and_events():
    # 浮動小数点の開始時刻は、ログ変換時にマイクロ秒へ丸められる。
    started_at = 1796281339.1234562
    started = datetime.fromtimestamp(started_at, tz=timezone.utc)
    records = [
        TrainingRecord(Event(event_id, "shift", started + offset, "training"))
        for event_id, offset in (
            ("before", timedelta(microseconds=-1)),
            ("start", timedelta()),
            ("boundary", timedelta(seconds=10)),
        )
    ]
    rows = training_timeline(records, started_at, 20)
    assert [(row["経過時間"], row["件数"]) for row in rows] == [
        ("00:00", 1), ("00:10", 1),
    ]
