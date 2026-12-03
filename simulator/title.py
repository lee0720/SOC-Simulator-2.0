"""タイトル画面と初心者向けの操作案内。"""

import streamlit as st

from simulator.career_session import PLAYER_KEY, profile_results, show_recovery, show_saved_actions, storage_mode
from simulator.player import career_progress


def show_profile():
    st.subheader("SOC Analyst Career")
    profile = career_progress(*profile_results())
    history = profile["history"]
    rank_card, exp_card, history_card = st.columns(3)
    rank_card.metric("プレイヤーランク", profile["rank"])
    exp_card.metric("累計EXP", profile["experience"])
    history_card.metric("演習完了数", len(history))
    if profile["remaining"] is None:
        st.caption("最高ランクに到達しました。")
    else:
        st.caption(f'次のランクまで {profile["remaining"]} EXP')
    st.caption("MISSIONは自己ベスト更新分を加算します。TRAININGは成功したシフトの得点に応じて最大100 EXPを加算します。")

    mission, training = st.columns(2)
    score = profile["mission_average"]
    mission.metric("MISSION 平均スコア", f"{score:.1f} / 100" if score is not None else "—")
    training.metric("TRAINING 平均評価", profile["training_average"] or "—")
    for column, label, key in (
        (mission, "調査精度（証拠の得点率）", "investigation"),
        (mission, "対応の適切性（得点率）", "response"),
        (training, "対応成功率（シフト勝率）", "shift_success"),
    ):
        value = profile[key]
        column.metric(label, f"{value:.0%}" if value is not None else "—")
    training.caption("平均評価はTRAININGのC・B・A・Sを段階順に平均し、最も近い段階を表示します。")

    st.markdown("**プレイ履歴**")
    if history:
        st.caption("得点は各モードの採点結果です。MISSIONは100点満点、TRAININGはシフトの実得点です。")
        st.dataframe([
            {
                "モード": row["mode"],
                "演習": row["title"],
                "アラートID": row["id"] if row["mode"] == "MISSION" else "—",
                "シフトID": row["id"] if row["mode"] == "TRAINING" else "—",
                "得点": row["score"],
                "評価": row["grade"],
                "シフト結果": ("成功" if row["victory"] else "失敗") if row["mode"] == "TRAINING" else "—",
                "調査精度": " / ".join(map(str, row["evidence"])) if "evidence" in row else "—",
                "対応適切性": " / ".join(map(str, row["response"])) if "response" in row else "—",
                "獲得EXP": row["experience"],
            }
            for row in history
        ], hide_index=True, width="stretch")
    else:
        st.info("演習を完了すると、ここに成績が表示されます。")
    st.markdown("**ランクアップ履歴**")
    if profile["promotions"]:
        for name, threshold, mode, title in profile["promotions"]:
            st.write(f"{name} · {threshold} EXP · {mode} / {title}")
    else:
        st.caption("ランクアップの記録はまだありません。")
    if storage_mode() == "sqlite" and PLAYER_KEY in st.session_state:
        st.caption("保存した成績とEXPは復元コードで引き継げます。")
    else:
        st.caption("成績・EXP・対応履歴は現在のセッション内だけに保持されます。")


def show_title():
    st.title("SOC Simulator 2.0")
    st.subheader("サイバー攻撃を見抜き、企業の安全を守れ。")
    st.write(
        "セキュリティオペレーションセンター（SOC）のアナリストとして、"
        "アラートを確認し、危険な活動と正常な業務を見分ける教育用シミュレーターです。"
    )
    new_game, continue_game = st.columns(2)
    with new_game:
        st.subheader("NEW GAME")
        st.markdown("**いま使える範囲**")
        st.write("認証・Web・ネットワークから演習を選び、架空のアラートを調査します。")
        st.page_link(
            "simulator/mission_page.py",
            label="デモ演習を開始",
            icon=":material/play_arrow:",
        )
    with continue_game:
        st.subheader("CONTINUE")
        st.markdown("**いま使える範囲**")
        if storage_mode() == "session":
            st.write("公開デモの成績とEXPはこのセッション中に確認できます。セッション終了後は成績と演習履歴がリセットされます。")
        else:
            st.write(
                "プレイヤー情報から復元コードで過去の成績を読み込めます。 "
                "進行中の演習は、セッション終了後に続きから再開はできません。 "
                "同じセッション中の演習アラートはダッシュボードで確認できます。"
            )

    training, how_to = st.columns(2)
    with training:
        st.subheader("TRAINING")
        st.write(
            "旧版の3分間シフト演習を起動します。ログの確認、模擬の遮断、"
            "クローズ、上位担当へのエスカレーションを試せます。"
            "この入口から起動した場合、共有ファイル soc_access.csv には書き込みません。"
        )
        st.page_link(
            "simulator/training_page.py",
            label="シフト演習を開始",
            icon=":material/school:",
        )
    with how_to:
        st.subheader("HOW TO PLAY")
        st.markdown(
            "1. **監視する** — ダッシュボードの未対応件数と重大度を見て、優先順位を考えます。\n"
            "2. **調査する** — デモ演習でログを照合し、根拠にしたログIDを選びます。\n"
            "3. **対応する** — 模擬の遮断、クローズ、エスカレーションのどれが適切かを判断します。"
        )
    with st.expander("プレイヤー情報"):
        show_profile()
        if storage_mode() == "sqlite" and PLAYER_KEY in st.session_state:
            show_recovery()
            show_saved_actions()
    st.caption(
        "CLI版は python SOC.py、旧Streamlit版の単体起動は streamlit run soc_app.py です。"
        "単体起動のときだけ soc_access.csv にログを出力します。"
    )
