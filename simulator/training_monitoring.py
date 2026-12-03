"""TRAININGの観測と操作結果を監視画面へ渡すセッション内記録。"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from simulator.event_adapters import adapt_training_log
from simulator.event_models import AlertAction, Event

if TYPE_CHECKING:
    from SOC import LogEvent

TRAINING_RECORDS_KEY = "training_monitoring_records"
TRAINING_SHIFT_KEY = "training_monitoring_shift"


@dataclass(slots=True)
class TrainingRecord:
    event: Event
    status: str = "open"
    history: list[AlertAction] = field(default_factory=list)


def register_training_logs(
    records: dict[int, TrainingRecord], logs: tuple["LogEvent", ...], shift_id: str,
) -> None:
    for log in logs:
        if log.log_id not in records:
            records[log.log_id] = TrainingRecord(adapt_training_log(log, shift_id=shift_id))


def record_training_action(
    record: TrainingRecord, action: str, status: str, feedback: str,
) -> None:
    record.history.append(AlertAction(
        action=action,
        occurred_at=datetime.now(timezone.utc),
        before=record.status,
        after=status,
        result=feedback,
    ))
    record.status = status


TRAINING_THREAT_KEY = "training_threat_history"
TRAINING_START_TIMES_KEY = "training_start_times"


@dataclass(frozen=True, slots=True)
class ThreatSample:
    elapsed_seconds: float
    threat: float


def record_threat_sample(samples: list[ThreatSample], elapsed: float, threat: float) -> None:
    # 時計が戻った場合も、シフト内の観測順を保つ。
    previous_elapsed = samples[-1].elapsed_seconds if samples else 0.0
    sample = ThreatSample(max(previous_elapsed, round(elapsed, 3)), threat)
    if not samples or samples[-1] != sample:
        samples.append(sample)
