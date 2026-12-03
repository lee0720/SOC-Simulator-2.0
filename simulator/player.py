"""プレイヤーの成績を演習の提出記録から集計する。"""

from simulator.mission import score_rank

RANKS = (
    (0, "Trainee"),
    (300, "Junior Analyst"),
    (800, "Security Analyst"),
    (1500, "Senior Analyst"),
    (2500, "Cyber Guardian"),
)


def award_experience(events, mission_id, score):
    previous_best = max(
        (
            event["result"]["score"] for event in events
            if event["mission_id"] == mission_id and "result" in event
        ),
        default=0,
    )
    return max(0, score - previous_best)


def player_progress(events):
    history = [event for event in reversed(events) if "result" in event]
    experience = sum(event["result"]["experience"] for event in history)
    rank = RANKS[0][1]
    for threshold, name in RANKS:
        if experience < threshold:
            return experience, rank, threshold, history
        rank = name
    return experience, rank, None, history


TRAINING_RESULTS_KEY = "training_career_results"
TRAINING_GRADES = ("C", "B", "A", "S")


def record_training_result(results, shift_id, *, score, grade, victory, finished_at):
    """終了済みシフトの成績を確定し、再描画時は確定済みの記録を返す。"""
    if shift_id not in results:
        results[shift_id] = {
            "mode": "TRAINING",
            "id": shift_id,
            "title": "シフト演習",
            "score": score,
            "grade": grade,
            "victory": victory,
            "finished_at": finished_at,
            "experience": min(100, max(0, score)) if victory else 0,
        }
    return results[shift_id]


def career_progress(events, training_results):
    """既存提出データとシフト成績からプロフィールを組み立てる。"""
    missions = []
    seen = set()
    for event in events:
        identity = event.get("persistence_id", event["id"])
        if "result" not in event or identity in seen:
            continue
        seen.add(identity)
        result = event["result"]
        scores = result.get("scores", {})
        missions.append({
            "mode": "MISSION",
            "id": event["id"],
            "title": event["category"],
            "score": result["score"],
            "grade": score_rank(result["score"]),
            "experience": result["experience"],
            "finished_at": result.get("finished_at", 0),
            "evidence": scores.get("証拠", (0, 0)),
            "response": scores.get("対応", (0, 0)),
        })

    shifts = list(training_results.values())
    history = sorted([*missions, *shifts], key=lambda row: row["finished_at"])
    experience = 0
    rank_index = 0
    promotions = []
    for row in history:
        experience += row["experience"]
        while rank_index + 1 < len(RANKS) and experience >= RANKS[rank_index + 1][0]:
            rank_index += 1
            threshold, name = RANKS[rank_index]
            promotions.append((name, threshold, row["mode"], row["title"]))

    def mission_rate(field):
        points = sum(row[field][0] for row in missions)
        maximum = sum(row[field][1] for row in missions)
        return points / maximum if maximum else None

    mean_grade = None
    if shifts:
        mean = sum(TRAINING_GRADES.index(row["grade"]) for row in shifts) / len(shifts)
        mean_grade = TRAINING_GRADES[int(mean + 0.5)]

    return {
        "experience": experience,
        "rank": RANKS[rank_index][1],
        "remaining": RANKS[rank_index + 1][0] - experience if rank_index + 1 < len(RANKS) else None,
        "history": list(reversed(history)),
        "promotions": list(reversed(promotions)),
        "mission_average": sum(row["score"] for row in missions) / len(missions) if missions else None,
        "training_average": mean_grade,
        "investigation": mission_rate("evidence"),
        "response": mission_rate("response"),
        "shift_success": sum(row["victory"] is True for row in shifts) / len(shifts) if shifts else None,
    }
