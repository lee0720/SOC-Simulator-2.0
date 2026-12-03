"""演習エンジンから独立した、読み取り専用の監視データ形式。"""

from dataclasses import dataclass
from datetime import datetime, time
from typing import Literal

Origin = Literal["fixed", "mission", "training"]
# シナリオには日付がないため、実時刻と区別して時刻だけを保持する。
EventTime = datetime | time


@dataclass(frozen=True, slots=True)
class Observation:
    event_count: int | None = None
    inbound_mb: float | None = None
    outbound_mb: float | None = None
    auth_successes: int | None = None
    auth_failures: int | None = None


@dataclass(frozen=True, slots=True)
class Event:
    event_id: str
    exercise_id: str | None
    occurred_at: EventTime | None
    origin: Origin
    event_type: str | None = None
    severity: str | None = None
    source_ip: str | None = None
    destination_ip: str | None = None
    message: str | None = None
    observation: Observation | None = None


@dataclass(frozen=True, slots=True)
class AlertAction:
    action: str | None
    occurred_at: EventTime | None
    before: str | None
    after: str | None
    result: str | None = None


@dataclass(frozen=True, slots=True)
class Alert:
    alert_id: str
    exercise_id: str | None
    occurred_at: EventTime | None
    origin: Origin
    event_type: str | None = None
    severity: str | None = None
    source_ip: str | None = None
    destination_ip: str | None = None
    status: str | None = None
    confirmed: bool | None = None
    event_ids: tuple[str, ...] = ()
    history: tuple[AlertAction, ...] = ()


@dataclass(frozen=True, slots=True)
class EventBatch:
    events: tuple[Event, ...]
    alerts: tuple[Alert, ...]
