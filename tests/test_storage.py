import sqlite3
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from simulator.storage import (
    SessionRevoked, create_player, load_actions, load_profile, restore_player, rotate_code, save_progress,
)

ROOT = Path(__file__).resolve().parents[1]


def mission(key, score):
    return {
        "id": "EX-001", "persistence_id": key, "mission_id": "login", "category": "認証",
        "result": {"score": score, "experience": score},
    }


def test_persistence_is_idempotent_and_isolates_players(tmp_path):
    path = tmp_path / "career.sqlite3"
    player, code = create_player(path)
    other, _ = create_player(path)
    shifts = {"shift": {
        "mode": "TRAINING", "id": "shift", "score": 220, "grade": "S", "title": "シフト",
        "victory": True, "experience": 100, "finished_at": 1,
    }, "another-shift": {
        "mode": "TRAINING", "id": "another-shift", "score": 100, "grade": "A", "title": "シフト",
        "victory": True, "experience": 100, "finished_at": 2,
    }}
    actions = [("TRAINING", "shift:1", 0, {"action": "block"})]
    for _ in range(2):
        save_progress(path, player, [mission("a", 80), mission("b", 100)], shifts, actions)
    missions, saved_shifts = load_profile(path, restore_player(path, code))
    assert [row["result"]["experience"] for row in missions] == [80, 20]
    assert saved_shifts == shifts
    assert load_profile(path, other) == ([], {})
    assert load_actions(path, other) == []
    assert len(load_actions(path, player)) == 1
    with sqlite3.connect(path) as db:
        stored_hash, experience, rank = db.execute(
            "SELECT recovery_hash, experience, rank FROM players WHERE id = ?", (player,),
        ).fetchone()
        assert len(stored_hash) == 64 and code not in stored_hash
        assert (experience, rank) == (300, "Junior Analyst")
        assert db.execute("SELECT threshold FROM promotions WHERE player_id = ?", (player,)).fetchall() == [(300,)]
    replacement = rotate_code(path, player)
    assert restore_player(path, code) is None
    assert restore_player(path, replacement) == player


def test_save_rolls_back_attempt_and_actions_together(tmp_path):
    path = tmp_path / "career.sqlite3"
    player, _ = create_player(path)
    save_progress(path, player, [mission("existing", 40)], {}, [])
    with pytest.raises(TypeError):
        save_progress(path, player, [mission("pending", 80)], {}, [
            ("MISSION", "pending", 0, {"action": "close"}),
            ("MISSION", "pending", 1, {"invalid": object()}),
        ])
    assert [row["persistence_id"] for row in load_profile(path, player)[0]] == ["existing"]
    assert not load_actions(path, player)


def test_home_restores_career_in_a_new_session(tmp_path, monkeypatch):
    path = tmp_path / "career.sqlite3"
    monkeypatch.setenv("SOC_DB_PATH", str(path))
    app = str(ROOT / "app.py")
    first = AppTest.from_file(app, default_timeout=20).run()
    assert not first.exception
    player = first.session_state.career_player_id
    code = first.session_state.career_recovery_code
    save_progress(path, player, [mission("original", 80)], {}, [])
    second = AppTest.from_file(app, default_timeout=20).run()
    assert not second.exception
    assert second.session_state.career_player_id != player
    second.text_input(key="career_code_input").set_value(code)
    next(button for button in second.button if button.label == "プロフィールを復元").click().run()
    assert not second.exception
    assert second.session_state.career_player_id == player
    assert next(metric.value for metric in second.metric if metric.label == "累計EXP") == "80"


def test_code_rotation_revokes_other_browser_session(tmp_path, monkeypatch):
    path = tmp_path / "career.sqlite3"
    monkeypatch.setenv("SOC_DB_PATH", str(path))
    monkeypatch.setenv("SOC_STORAGE_MODE", "sqlite")
    app = str(ROOT / "app.py")
    owner = AppTest.from_file(app, default_timeout=20).run()
    player = owner.session_state.career_player_id
    original = owner.session_state.career_recovery_code
    save_progress(path, player, [mission("original", 80)], {}, [])

    other = AppTest.from_file(app, default_timeout=20).run()
    other.text_input(key="career_code_input").set_value(original)
    next(button for button in other.button if button.label == "プロフィールを復元").click().run()
    assert next(metric.value for metric in other.metric if metric.label == "累計EXP") == "80"

    next(button for button in owner.button if button.label == "復元コードを再発行").click().run()
    replacement = owner.session_state.career_recovery_code
    assert replacement != original
    assert not owner.exception

    # 旧画面から再発行を押しても、古い資格情報ではDBを更新できない。
    next(button for button in other.button if button.label == "復元コードを再発行").click().run()
    assert not other.exception
    assert not other.metric
    assert any("セッションは無効" in warning.value for warning in other.warning)
    assert "career_saved_results" not in other.session_state
    assert "career_recovery_code" not in other.session_state

    for operation in (
        lambda: load_profile(path, player, session_code=original),
        lambda: load_actions(path, player, session_code=original),
        lambda: save_progress(path, player, [mission("stale", 100)], {}, [], session_code=original),
    ):
        with pytest.raises(SessionRevoked):
            operation()
    assert restore_player(path, replacement) == player

    other.text_input(key="career_code_input").set_value(replacement)
    next(button for button in other.button if button.label == "プロフィールを復元").click().run()
    assert not other.exception
    assert next(metric.value for metric in other.metric if metric.label == "累計EXP") == "80"


def test_full_rerun_revokes_session_without_a_profile_callback(tmp_path, monkeypatch):
    path = tmp_path / "career.sqlite3"
    monkeypatch.setenv("SOC_DB_PATH", str(path))
    monkeypatch.setenv("SOC_STORAGE_MODE", "sqlite")
    page = AppTest.from_file(str(ROOT / "app.py"), default_timeout=20).run()
    player = page.session_state.career_player_id
    save_progress(path, player, [mission("original", 80)], {}, [])
    rotate_code(path, player)
    page.run()
    assert not page.exception
    assert not page.metric
    assert any("セッションは無効" in warning.value for warning in page.warning)
    assert len(load_profile(path, player)[0]) == 1
