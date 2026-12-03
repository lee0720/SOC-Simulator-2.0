"""固定データ、MISSION、TRAININGの観測を共通形式へ読み取り変換する。"""

from datetime import datetime, time, timedelta, timezone
from typing import TYPE_CHECKING
from urllib.parse import quote

from simulator.event_models import Alert, AlertAction, Event, EventBatch, Observation, Origin

if TYPE_CHECKING:
    from SOC import LogEvent

JST = timezone(timedelta(hours=9), "JST")


def _identifier(*parts: str) -> str:
    return ":".join(quote(part, safe="") for part in parts)


def _clock_time(value: str | None, zone=JST) -> time | None:
    return None if value is None else time.fromisoformat(value).replace(tzinfo=zone)


def _observation(row: dict | None) -> Observation | None:
    if row is None:
        return None
    return Observation(
        event_count=row.get("events"),
        inbound_mb=row.get("inbound"),
        outbound_mb=row.get("outbound"),
        auth_successes=row.get("auth_ok"),
        auth_failures=row.get("auth_fail"),
    )


def _alert(
    row: dict, origin: Origin, scope: str, exercise_id: str | None,
    event_ids: tuple[str, ...], zone=JST,
) -> Alert:
    return Alert(
        alert_id=_identifier(origin, scope, "alert", row["id"]),
        exercise_id=exercise_id,
        occurred_at=_clock_time(row.get("time"), zone),
        origin=origin,
        event_type=row.get("category"),
        severity=row.get("severity"),
        source_ip=row.get("source"),
        destination_ip=row.get("destination"),
        status=row.get("status"),
        confirmed=row.get("confirmed"),
        event_ids=event_ids,
        history=tuple(
            AlertAction(
                action=entry.get("action"),
                occurred_at=(
                    datetime.fromisoformat(entry["at"]).replace(tzinfo=JST)
                    if entry.get("at") else None
                ),
                before=entry.get("before"),
                after=entry.get("after"),
                result=entry.get("result"),
            )
            for entry in row.get("history", ())
        ),
    )


def adapt_mission_attempt(attempt: dict, *, session_id: str) -> EventBatch:
    """既存のMISSION試行記録を変換する。session_idはセッションごとに一意。"""
    exercise_id = _identifier("mission", session_id, attempt["id"])
    logs = tuple(
        Event(
            event_id=f'{exercise_id}:log:{_identifier(row["ID"])}',
            exercise_id=exercise_id,
            occurred_at=_clock_time(row.get("時刻")),
            origin="mission",
            event_type=row.get("種別"),
            severity=row.get("重大度"),
            source_ip=row.get("送信元IP"),
            destination_ip=row.get("宛先IP"),
            message=row.get("記録"),
            observation=_observation(row.get("観測値")),
        )
        for row in attempt.get("logs", ())
    )
    samples = tuple(
        Event(
            event_id=f"{exercise_id}:telemetry:{index}",
            exercise_id=exercise_id,
            occurred_at=_clock_time(row.get("time")),
            origin="mission",
            event_type="telemetry_sample",
            observation=_observation(row),
        )
        for index, row in enumerate(attempt.get("telemetry", ()))
    )
    events = (*logs, *samples)
    alert = _alert(
        attempt, "mission", session_id, exercise_id,
        tuple(event.event_id for event in events),
    )
    return EventBatch(events, (alert,))


def adapt_fixed_snapshot(snapshot: dict, *, snapshot_id: str = "monitoring") -> EventBatch:
    """固定の集計バケットとアラートを分けて変換し、件数の二重計上を避ける。"""
    zone = JST if snapshot.get("timezone") == "JST" else None
    events = tuple(
        Event(
            event_id=_identifier("fixed", snapshot_id, "bucket", str(index)),
            exercise_id=None,
            occurred_at=_clock_time(row.get("time"), zone),
            origin="fixed",
            event_type="monitoring_bucket",
            observation=_observation(row),
        )
        for index, row in enumerate(snapshot.get("buckets", ()))
    )
    alerts = tuple(
        _alert(row, "fixed", snapshot_id, None, (), zone)
        for row in snapshot.get("alerts", ())
    )
    return EventBatch(events, alerts)


def adapt_training_log(log: "LogEvent", *, shift_id: str) -> Event:
    """TRAININGログを変換する。shift_idはシフトごとに一意。"""
    exercise_id = _identifier("training", shift_id)
    return Event(
        event_id=_identifier("training", shift_id, "log", str(log.log_id)),
        exercise_id=exercise_id,
        occurred_at=datetime.fromtimestamp(log.ts, tz=timezone.utc) if log.ts is not None else None,
        origin="training",
        event_type=log.kind.value if log.kind is not None else None,
        severity=log.severity,
        source_ip=log.src_ip,
        message=log.message,
    )
