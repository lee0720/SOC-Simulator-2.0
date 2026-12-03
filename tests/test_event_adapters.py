from collections import Counter, defaultdict
from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest

import SOC
from simulator.event_adapters import adapt_fixed_snapshot, adapt_mission_attempt, adapt_training_log
from simulator.event_models import Observation
from simulator.mission import MISSIONS, load_mission
from simulator.monitoring import (
    load_snapshot, merge_exercise_events, record_response, severity_counts, start_exercise, summarize,
)

FIELDS = {
    "events": "event_count",
    "inbound": "inbound_mb",
    "outbound": "outbound_mb",
    "auth_ok": "auth_successes",
    "auth_fail": "auth_failures",
}


def observed_buckets(events):
    buckets = defaultdict(Counter)
    for event in events:
        if event.observation is None:
            continue
        time = event.occurred_at
        bucket = buckets[f"{time.hour:02}:{time.minute // 5 * 5:02}"]
        for field, attribute in FIELDS.items():
            value = getattr(event.observation, attribute)
            if value is not None:
                bucket[field] += value
    return dict(buckets)


@pytest.mark.parametrize("selection", tuple(MISSIONS))
def test_mission_conversion_matches_existing_dashboard_buckets(selection):
    mission = load_mission(selection)
    events = []
    attempt = start_exercise(events, mission)
    record_response(attempt, mission, mission["responses"])
    original = deepcopy(attempt)
    empty = {"timezone": "JST", "buckets": [], "alerts": []}
    existing = merge_exercise_events(empty, events)
    converted = adapt_mission_attempt(attempt, session_id="test-session")

    assert observed_buckets(converted.events) == {
        row["time"]: pytest.approx({field: row[field] for field in FIELDS})
        for row in existing["buckets"]
    }
    alert, = converted.alerts
    assert (alert.severity, alert.status) == (
        existing["alerts"][0]["severity"], existing["alerts"][0]["status"],
    )
    assert len(converted.events) == len(mission["logs"]) + 1
    assert alert.event_ids == tuple(event.event_id for event in converted.events)
    assert all(event.exercise_id == alert.exercise_id for event in converted.events)
    assert converted.events[0].occurred_at.utcoffset() == timedelta(hours=9)
    assert attempt == original


def test_fixed_conversion_matches_original_observations_and_alert_counts():
    snapshot = load_snapshot()
    original = deepcopy(snapshot)
    converted = adapt_fixed_snapshot(snapshot)
    totals = summarize(snapshot)
    assert observed_buckets(converted.events) == {
        row["time"]: {field: row[field] for field in FIELDS}
        for row in snapshot["buckets"]
    }
    assert sum(event.observation.event_count for event in converted.events) == totals["events"]
    assert Counter(alert.severity for alert in converted.alerts) == severity_counts(snapshot["alerts"])
    states = Counter(alert.status for alert in converted.alerts)
    assert states["open"] == totals["open"]
    assert states["resolved"] == totals["resolved"]
    assert states["false_positive"] == totals["false_positive"]
    assert states["investigating"] + states["confirmed"] == totals["investigating"]
    assert all(event.exercise_id is None for event in converted.events)
    assert all(not alert.event_ids for alert in converted.alerts)
    assert snapshot == original


def training_fixture():
    return SOC.LogEvent(
        log_id=1, ts=0.0, severity="INFO", src_ip="10.0.0.21",
        user="demo", message="架空の認証成功", mitre="-", kind=SOC.EventKind.LOGIN_OK,
        malicious=False, false_positive_trap=False,
    )


def test_training_conversion_preserves_observed_fields_and_leaves_missing_fields_empty():
    log = training_fixture()
    original = deepcopy(log)
    event = adapt_training_log(log, shift_id="shift-1")

    assert event.origin == "training"
    assert event.exercise_id == "training:shift-1"
    assert event.occurred_at == datetime(1970, 1, 1, tzinfo=timezone.utc)
    assert event.event_type == "login_ok"
    assert event.severity == "INFO"
    assert event.source_ip == log.src_ip
    assert event.destination_ip is None
    assert event.message == log.message
    assert event.observation is None
    assert log == original


def test_missing_fields_are_none_and_zero_is_preserved():
    attempt = {
        "id": "EX-001",
        "logs": [{"ID": "L01", "観測値": {"auth_ok": 0}}, {"ID": "L02"}],
    }
    converted = adapt_mission_attempt(attempt, session_id="test-session")
    first, second = converted.events
    assert first.occurred_at is None
    assert first.event_type is None
    assert first.severity is None
    assert first.source_ip is None
    assert first.destination_ip is None
    assert first.observation == Observation(auth_successes=0)
    assert second.observation is None
    assert converted.alerts[0].status is None
    assert converted.alerts[0].confirmed is None
    fixed = adapt_fixed_snapshot({"buckets": [{"time": "09:00"}]})
    assert fixed.events[0].occurred_at.tzinfo is None
    assert fixed.events[0].observation == Observation()


def test_ids_are_repeatable_and_distinct_between_sources_and_attempts():
    log = training_fixture()
    attempts = []
    mission = load_mission()
    first = start_exercise(attempts, mission)
    record_response(first, mission, mission["responses"])
    retry = start_exercise(attempts, mission)
    batch = adapt_mission_attempt(first, session_id="session:a")
    assert batch == adapt_mission_attempt(first, session_id="session:a")

    ids = []
    for converted in (
        batch, adapt_mission_attempt(retry, session_id="session:a"),
        adapt_mission_attempt(first, session_id="session:b"),
        adapt_fixed_snapshot(load_snapshot()),
    ):
        ids.extend(event.event_id for event in converted.events)
        ids.extend(alert.alert_id for alert in converted.alerts)
    ids.extend(adapt_training_log(log, shift_id=shift).event_id for shift in ("a:log", "b"))
    assert len(ids) == len(set(ids))
