from datetime import time
from ipaddress import ip_address, ip_network
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from simulator.mission import MISSIONS, grade_mission, load_mission
from simulator.monitoring import SEVERITIES

ROOT = Path(__file__).resolve().parents[1]
DEMO_NETWORKS = tuple(map(ip_network, (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
    "192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24",
)))


@pytest.mark.parametrize("selection", tuple(MISSIONS))
def test_mission_data_is_consistent(selection):
    mission = load_mission(selection)
    logs = mission["logs"]
    ids = {row["ID"] for row in logs}
    assert len(ids) == len(logs)
    assert set(mission["log_reasons"]) == ids
    assert len(set(mission["evidence"])) == 3
    assert set(mission["evidence"]) <= ids
    assert mission["classification"] in mission["classification_options"]
    assert mission["severity"] in ("低", "中", "高", "重大")
    assert len(mission["responses"]) == 2
    assert set(mission["responses"]) <= set(mission["response_options"])
    assert len(mission["response_options"]) == len(mission["response_reasons"])
    times = [time.fromisoformat(row["時刻"]) for row in logs]
    assert times == sorted(times)
    monitoring = mission["monitoring"]
    assert monitoring["severity"] in SEVERITIES
    assert monitoring["containment_action"] in mission["responses"]
    if monitoring["false_positive_action"]:
        assert monitoring["false_positive_action"] in mission["response_options"]
    ips = [row["送信元IP"] for row in logs] + [monitoring["source"], monitoring["destination"]]
    assert all(any(ip_address(ip) in network for network in DEMO_NETWORKS) for ip in ips)
    grades = grade_mission(
        mission, mission["evidence"], mission["classification"],
        mission["severity"], mission["responses"], "観測事実を記録。",
    )
    assert all(score == maximum for score, maximum in grades.values())
    assert sum(score for score, _ in grades.values()) == 100


@pytest.mark.parametrize(
    ("page", "module", "data_path", "message"),
    [
        ("mission_page.py", "simulator.mission", "DATA_DIR", "シナリオデータを読み込めませんでした"),
        ("dashboard_page.py", "simulator.monitoring", "SNAPSHOT_PATH", "監視データを読み込めませんでした"),
    ],
)
def test_missing_data_has_a_readable_message(page, module, data_path, message, monkeypatch, tmp_path):
    monkeypatch.setattr(f"{module}.{data_path}", tmp_path / "not-present")
    app = AppTest.from_file(str(ROOT / "simulator" / page), default_timeout=20).run()
    assert not app.exception
    assert any(message in error.value for error in app.error)


def test_compact_shift_inspects_a_log_without_csv(monkeypatch):
    import SOC

    def fail_on_write(*args, **kwargs):
        pytest.fail("統合シフトが共有CSVに書き込みました")

    monkeypatch.setattr(SOC, "append_event_csv", fail_on_write)
    shift = AppTest.from_file(str(ROOT / "simulator/training_page.py"), default_timeout=20).run()
    next(button for button in shift.button if "シフト開始" in button.label).click().run()
    assert not shift.exception
    log_id = shift.session_state.game.logs[-1].log_id
    shift.button(key=f"shift_action_{log_id}_詳細").click().run()
    assert not shift.exception
    assert f"ID {log_id}" in shift.session_state.feedback


def test_training_actions_and_unhandled_penalty(monkeypatch):
    import time

    import SOC

    # 操作ごとの変化を、発生順と種類が固定された架空ログで検証する。
    def spawn(state, rng):
        if not state.logs:
            for log_id, ip, malicious, trap in (
                (1, "192.0.2.1", True, False),
                (2, "192.0.2.2", False, True),
                (3, "192.0.2.3", True, False),
                (4, "192.0.2.4", True, False),
                (5, "192.0.2.5", False, True),
            ):
                event = SOC.LogEvent(
                    log_id, time.time(), "HIGH" if malicious else "MEDIUM", ip,
                    "demo", "架空ログ", "-", SOC.EventKind.MAINTENANCE, malicious, trap,
                )
                state.logs.append(event)
                state.log_by_id[log_id] = event
        return state.logs[-1]

    monkeypatch.setattr(SOC, "spawn_event", spawn)
    shift = AppTest.from_file(str(ROOT / "simulator/training_page.py"), default_timeout=20).run()

    def action(label, log_id=1):
        if label == "▶ シフト開始":
            return next(button for button in shift.button if button.label == label)
        return shift.button(key=f"shift_action_{log_id}_{label}")

    labels = ("詳細", "遮断（模擬）", "クローズ", "エスカレーション")
    assert not any(button.label in labels for button in shift.button)
    action("▶ シフト開始").click().run()
    assert not shift.exception
    assert all(not action(label).proto.disabled for label in labels)
    state = shift.session_state.game
    state.cfg.threat_decay_per_sec = 0
    state.threat = 20

    action("遮断（模擬）").click().run()
    assert (state.score, state.threat) == (25, 12)
    assert action("遮断（模擬）").proto.disabled
    action("クローズ", 2).click().run()
    assert (state.score, state.reputation) == (40, 105)
    action("エスカレーション", 3).click().run()
    assert state.score == 52
    action("遮断（模擬）", 5).click().run()
    assert (state.score, state.reputation, state.threat) == (32, 90, 17)
    assert state.blocked_ips == {"192.0.2.1", "192.0.2.5"}
    assert state.dismissed_ids == {2}
    assert state.escalated_ids == {3}
    history = shift.session_state.training_action_history
    assert len(history) == 4
    assert "ログ 0002 · クローズ" in history[1]
    assert "ログ 0003 · エスカレーション" in history[2]

    state.shift_ended = True
    shift.run().run()
    assert not shift.exception
    assert shift.session_state.shift_missed_count == 1
    assert (state.score, state.reputation, state.threat) == (27, 88, 18)
    assert action("詳細").proto.disabled is False
    assert all(action(label).proto.disabled for label in labels[1:])
    assert shift.success
