from copy import deepcopy
from pathlib import Path

from streamlit.testing.v1 import AppTest

from simulator.mission import MISSIONS, load_mission
from simulator.monitoring import EXERCISE_EVENTS_KEY
from simulator.player import (
    TRAINING_RESULTS_KEY, award_experience, career_progress, player_progress,
    record_training_result,
)

ROOT = Path(__file__).resolve().parents[1]


def test_experience_only_rewards_improved_scores():
    events = []
    for selection in MISSIONS:
        mission = load_mission(selection)
        for score, expected in ((70, 70), (70, 0), (65, 0), (100, 30)):
            experience = award_experience(events, mission["id"], score)
            assert experience == expected
            events.append({"mission_id": mission["id"], "result": {"score": score, "experience": experience}})

    assert player_progress([]) == (0, "Trainee", 300, [])
    experience, rank, threshold, history = player_progress(events)
    assert (experience, rank, threshold) == (300, "Junior Analyst", 800)
    assert len(history) == 12


def test_replay_preserves_history_without_reawarding_experience():
    page = AppTest.from_file(str(ROOT / "simulator/mission_page.py"), default_timeout=20).run()
    mission = load_mission()
    for expected_experience in (100, 0):
        page.multiselect[0].set_value(mission["evidence"])
        page.selectbox[1].select(mission["classification"])
        page.selectbox[2].select(mission["severity"])
        page.multiselect[1].set_value(mission["responses"])
        page.text_area[0].set_value("記録を照合しました。")
        page.button[0].click().run()
        assert not page.exception
        assert page.session_state[EXERCISE_EVENTS_KEY][-1]["result"]["experience"] == expected_experience
        page.button[0].click().run()

    events = deepcopy(page.session_state[EXERCISE_EVENTS_KEY])
    page.run()
    assert page.session_state[EXERCISE_EVENTS_KEY] == events
    experience, _, _, history = player_progress(events)
    assert experience == 100
    assert len(history) == 2
    career = career_progress(events, {})
    assert career["mission_average"] == 100
    assert career["investigation"] == career["response"] == 1
    assert [row["mode"] for row in career["history"]] == ["MISSION", "MISSION"]
    assert [row["grade"] for row in career["history"]] == ["S", "S"]


def test_career_keeps_original_scales_and_awards_each_shift_once():
    events = [
        {
            "id": f"EX-{i}", "category": "既存演習",
            "result": {"score": score, "experience": score, "scores": {
                "証拠": (15, 30), "対応": (20, 25),
            }},
        }
        for i, score in enumerate((60, 90, 90))
    ]
    events.append(events[0])
    shifts = {}
    first = record_training_result(shifts, "one", score=130, grade="S", victory=True, finished_at=10)
    assert record_training_result(
        shifts, "one", score=500, grade="S", victory=True, finished_at=11,
    ) is first
    record_training_result(shifts, "two", score=-10, grade="C", victory=False, finished_at=12)

    profile = career_progress(events, shifts)
    assert profile["mission_average"] == 80
    assert profile["training_average"] == "A"
    assert profile["shift_success"] == profile["investigation"] == 0.5
    assert profile["response"] == 0.8
    assert profile["experience"] == 340
    assert profile["rank"] == "Junior Analyst"
    assert profile["remaining"] == 460
    assert profile["promotions"] == [("Junior Analyst", 300, "TRAINING", "シフト演習")]
    assert [row["score"] for row in profile["history"][:2]] == [-10, 130]


def test_shift_completion_records_once_and_sessions_are_isolated():
    path = str(ROOT / "simulator/training_page.py")
    page = AppTest.from_file(path, default_timeout=20).run()
    page.button[0].click().run()
    state = page.session_state.game
    # 開始直後にランダム生成されたアラートを終了時の採点から除く。
    state.logs.clear()
    state.log_by_id.clear()
    state.score = 65
    state.shift_ended = True
    page.run()
    assert not page.exception
    saved = deepcopy(page.session_state[TRAINING_RESULTS_KEY])
    result, = saved.values()
    assert (result["score"], result["grade"], result["experience"]) == (65, "A", 65)
    page.run()
    page.button[1].click().run()
    assert page.session_state[TRAINING_RESULTS_KEY] == saved
    profile = AppTest.from_string(
        "from simulator.title import show_profile\nshow_profile()", default_timeout=20,
    )
    profile.session_state[TRAINING_RESULTS_KEY] = saved
    profile.run()
    assert not profile.exception
    assert {metric.label: metric.value for metric in profile.metric}["累計EXP"] == "65"
    assert profile.dataframe[0].value.iloc[0]["モード"] == "TRAINING"

    fresh = AppTest.from_file(path, default_timeout=20).run()
    assert TRAINING_RESULTS_KEY not in fresh.session_state
