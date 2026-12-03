"""TRAININGの記録だけを使った監視グラフ用の集計。"""

from collections import Counter
from datetime import datetime, timezone
from math import ceil

from simulator.event_adapters import JST
from simulator.monitoring import SEVERITIES
from simulator.training_monitoring import TrainingRecord

RESPONSE_LABELS = {
    "block": "遮断",
    "close": "クローズ",
    "escalate": "エスカレーション",
    "unhandled": "未対応",
}


def summarize_training(records: list[TrainingRecord]):
    """イベントIDごとに一度だけ、重大度と最後の対応操作を集計する。"""
    unique = {record.event.event_id: record for record in records}
    timeline = Counter()
    severities = dict.fromkeys(SEVERITIES, 0)
    responses = dict.fromkeys(RESPONSE_LABELS, 0)
    for record in unique.values():
        event = record.event
        if isinstance(event.occurred_at, datetime):
            minute = event.occurred_at.astimezone(JST).replace(second=0, microsecond=0)
            timeline[minute] += 1
        if event.severity in severities:
            severities[event.severity] += 1
        action = next(
            (
                entry.action for entry in reversed(record.history)
                if entry.action in {"block", "close", "escalate"}
            ),
            "unhandled",
        )
        responses[action] += 1

    return dict(sorted(timeline.items())), severities, responses, len(unique)


TIMELINE_INTERVAL_SECONDS = 10


def training_timeline(records, started_at, observed_elapsed):
    """シフト開始から観測済みの範囲まで、空の区間も含めて集計する。"""
    interval = TIMELINE_INTERVAL_SECONDS
    # ログと同じマイクロ秒精度にそろえてから経過時間を求める。
    shift_start = datetime.fromtimestamp(started_at, tz=timezone.utc)
    bins = {}
    unique = {record.event.event_id: record.event for record in records}
    for event in unique.values():
        if not isinstance(event.occurred_at, datetime):
            continue
        elapsed = (event.occurred_at - shift_start).total_seconds()
        if elapsed >= 0:
            start = int(elapsed // interval) * interval
            bins.setdefault(start, []).append(event.occurred_at)

    # 10秒境界ちょうどまで観測済みの場合、次の区間は実イベントがあれば表示する。
    last_observed_bin = max(0, ceil(observed_elapsed / interval) - 1) * interval
    last_bin = max(last_observed_bin, max(bins, default=0))
    rows = []
    for start in range(0, last_bin + 1, interval):
        times = sorted(bins.get(start, ()))
        timestamps = "、".join(
            moment.astimezone(JST).strftime("%H:%M:%S") for moment in times
        )
        rows.append({
            "開始秒": start, "終了秒": start + interval,
            "経過時間": f"{start // 60:02}:{start % 60:02}",
            "実際の発生時刻 (JST)": timestamps or "発生なし",
            "件数": len(times),
        })
    return rows
