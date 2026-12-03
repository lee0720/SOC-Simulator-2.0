"""架空の監視データの読み込みと集計。"""

import json
from pathlib import Path

SNAPSHOT_PATH = Path(__file__).with_name("data") / "monitoring.json"
SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW")


def load_snapshot():
    with SNAPSHOT_PATH.open(encoding="utf-8") as source:
        return json.load(source)


def summarize(snapshot):
    alerts = snapshot["alerts"]
    return {
        "events": sum(bucket["events"] for bucket in snapshot["buckets"]),
        "open": sum(alert["status"] == "open" for alert in alerts),
        "investigating": sum(alert["status"] in {"investigating", "confirmed"} for alert in alerts),
        "critical": sum(
            alert["severity"] == "CRITICAL"
            and (alert["status"] == "confirmed" or alert.get("confirmed", False))
            for alert in alerts
        ),
        "resolved": sum(alert["status"] == "resolved" for alert in alerts),
        "false_positive": sum(alert["status"] == "false_positive" for alert in alerts),
    }


def severity_counts(alerts):
    return {
        severity: sum(alert["severity"] == severity for alert in alerts)
        for severity in SEVERITIES
    }


TELEMETRY_FIELDS = ("events", "inbound", "outbound", "auth_ok", "auth_fail")
EXERCISE_EVENTS_KEY = "exercise_monitoring_events"
ACTIVE_ATTEMPT_KEY = "active_exercise_attempt"


def start_exercise(events, mission):
    """再描画では同じ未提出のアラートを使う。"""
    for event in reversed(events):
        if event["mission_id"] == mission["id"] and not event["submitted"]:
            return event

    config = mission["monitoring"]
    event = {
        "id": f"EX-{len(events) + 1:03}",
        "mission_id": mission["id"],
        "category": mission["title"],
        "origin": "演習",
        "status": "open",
        "submitted": False,
        **{key: config[key] for key in ("time", "severity", "source", "destination")},
        "logs": mission["logs"],
        "telemetry": [],
    }
    events.append(event)
    return event


def find_attempt(events, attempt_id):
    return next((event for event in reversed(events) if event["id"] == attempt_id), None)


def mark_investigating(event):
    if event["status"] == "open" and not event["submitted"]:
        event["status"] = "investigating"


def record_response(event, mission, responses):
    """提出した模擬対応を反映し、採点結果とは独立に状態を更新する。"""
    if event["submitted"]:
        return

    # ダッシュボードで処理済みのアラートは、採点を続けても再変更しない。
    if event["status"] in {"resolved", "false_positive"}:
        event["submitted"] = True
        return

    config = mission["monitoring"]
    if config["containment_action"] in responses:
        event["status"] = "resolved"
        hour, minute = map(int, config["time"].split(":"))
        followup = (hour * 60 + minute + 5) % (24 * 60)
        time = f"{followup // 60:02}:{followup % 60:02}"
        event["telemetry"].append({"time": time, "events": 1, **config["after_containment"]})
    elif config["false_positive_action"] in responses:
        event["status"] = "false_positive"
    else:
        event["status"] = "investigating"
    event["submitted"] = True


def merge_exercise_events(snapshot, events):
    """固定の監視データを変更せず、同じ時間帯に演習の観測値を加える。"""
    buckets = {bucket["time"]: dict(bucket) for bucket in snapshot["buckets"]}
    for event in events:
        log_samples = [
            {"time": row["時刻"], **row["観測値"]} for row in event.get("logs", ())
        ]
        for sample in (*log_samples, *event["telemetry"]):
            hour, minute = map(int, sample["time"].split(":")[:2])
            slot = f"{hour:02}:{minute // 5 * 5:02}"
            bucket = buckets.setdefault(slot, {"time": slot, **dict.fromkeys(TELEMETRY_FIELDS, 0)})
            for field in TELEMETRY_FIELDS:
                bucket[field] += sample[field]

    fixed_alerts = [
        {**alert, "status": "investigating", "confirmed": True}
        if alert["status"] == "confirmed" else alert
        for alert in sorted(snapshot["alerts"], key=lambda alert: (alert["time"], alert["id"]), reverse=True)
    ]
    return {
        **snapshot,
        "alerts": [*reversed(events), *fixed_alerts],
        "buckets": [buckets[slot] for slot in sorted(buckets)],
    }


DASHBOARD_OVERRIDES_KEY = "dashboard_fixed_alert_overrides"
STATUS_LABELS = {
    "open": "未対応",
    "investigating": "調査中",
    "resolved": "対応済み",
    "false_positive": "誤検知",
}
ALERT_ACTIONS = {
    "detail": "詳細",
    "block": "遮断",
    "close": "クローズ",
    "escalate": "エスカレーション",
}


def alert_action_allowed(alert, action):
    if action == "detail":
        return True
    return (
        action in ALERT_ACTIONS
        and alert["status"] in {"open", "investigating"}
        and not any(entry["action"] == action for entry in alert.get("history", ()))
    )


def apply_alert_action(alert, action, timestamp):
    """対象行に模擬操作を適用し、状態遷移と履歴を一緒に記録する。"""
    if not alert_action_allowed(alert, action):
        return False

    history = alert.setdefault("history", [])
    if action == "detail" and any(entry["action"] == action for entry in history):
        return False
    previous = alert["status"]
    if action == "block":
        alert["status"] = "resolved"
    elif action == "close":
        alert["status"] = "false_positive"
    elif previous == "open":
        alert["status"] = "investigating"
    history.append({
        "action": action, "at": timestamp, "before": previous, "after": alert["status"],
    })
    return True
