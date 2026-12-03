"""SOC Simulator 2.0 の起動入口。"""

import streamlit as st

from simulator.career_session import (
    ERROR_KEY, PLAYER_KEY, REVOKED_KEY, initialize_profile, show_recovery, storage_mode,
    watch_profile_access,
)
from simulator.title import show_title


def show_legacy_shift():
    # 2.0からのシフト演習では、サーバの共有ファイルに書き込まない。
    from soc_app import main as show_shift

    show_shift(configure_page=False, write_csv=False)


def main():
    st.set_page_config(
        page_title="SOC Simulator 2.0",
        layout="wide",
        initial_sidebar_state="collapsed",
    )
    try:
        mode = storage_mode()
    except ValueError as error:
        st.error(str(error))
        return
    initialize_profile()
    if mode == "sqlite":
        if st.session_state.get(REVOKED_KEY):
            st.warning("このセッションは無効です。最新の復元コードを入力してください。")
            show_recovery()
            return
        if warning := st.session_state.get(ERROR_KEY):
            st.warning(warning)
            if PLAYER_KEY in st.session_state:
                return
        if PLAYER_KEY in st.session_state:
            watch_profile_access()
    st.navigation(
        [
            st.Page(show_title, title="ホーム", default=True),
            st.Page("simulator/mission_page.py", title="デモ演習", url_path="mission"),
            st.Page(
                "simulator/dashboard_page.py",
                title="監視ダッシュボード",
                url_path="dashboard",
            ),
            st.Page(
                "simulator/training_page.py",
                title="TRAINING",
                url_path="shift",
            ),
        ],
        position="top",
    ).run()


if __name__ == "__main__":
    main()
