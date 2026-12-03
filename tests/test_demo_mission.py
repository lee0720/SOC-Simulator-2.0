from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from simulator.mission import MISSIONS, grade_mission, load_mission, score_rank

ROOT = Path(__file__).resolve().parents[1]


def test_demo_investigation():
    app = AppTest.from_file(str(ROOT / "simulator/mission_page.py"), default_timeout=20).run()
    assert not app.exception
    assert not app.metric
    assert not any("模範判定" in item.value for item in app.markdown)

    app.button[0].click().run()
    assert any("すべて選んでください" in item.value for item in app.error)
    assert not app.metric
    app.selectbox[0].select("アクセス監査").run()
    app.text_input[0].set_value("192.0.2.45").run()
    assert app.dataframe[0].value["ID"].tolist() == ["L04"]
    app.select_slider[0].set_value(("09:12:00", "09:15:12")).run()
    assert not app.dataframe
    assert any("一致するログがありません" in item.value for item in app.info)

    mission = load_mission()
    app.multiselect[0].set_value(mission["evidence"])
    app.selectbox[1].select(mission["classification"])
    app.selectbox[2].select(mission["severity"])
    app.multiselect[1].set_value(mission["responses"])
    app.text_area[0].set_value("新規端末のログイン後に経理フォルダーへアクセス。")
    app.button[0].click().run()
    assert not app.exception
    assert app.metric[0].value == "100 / 100"
    assert any(mission["explanation"] in item.value for item in app.markdown)
    assert any(link.proto.label == "ホームに戻る" for link in app.get("page_link"))
    assert not app.multiselect

    app.button[0].click().run()
    assert not app.metric
    assert app.selectbox[0].value == "すべて"
    assert not app.multiselect[0].value
    assert app.text_input[0].value == ""
    assert len(app.dataframe[0].value) == 5

    app.multiselect[0].set_value(["L01"])
    app.selectbox[1].select("正常な業務操作")
    app.selectbox[2].select("低")
    app.multiselect[1].set_value(["誤検知としてクローズする"])
    app.button[0].click().run()
    assert app.metric[0].value == "0 / 100"
    result_text = " ".join(item.value for item in app.markdown)
    assert "不正解" in result_text
    assert "見落とした証拠" in result_text
    assert "今回選ぶには不十分" in result_text


def test_extra_choices_do_not_get_full_credit():
    mission = load_mission()
    result = grade_mission(
        mission, [row["ID"] for row in mission["logs"]], mission["classification"],
        mission["severity"], [*mission["responses"], "誤検知としてクローズする"], " ",
    )
    assert result["証拠"] == (10, 30)
    assert result["対応"] == (15, 25)
    assert result["調査メモ"] == (0, 10)


def test_tutorial_does_not_write_shared_csv(monkeypatch):
    import SOC

    def fail_on_write(*args, **kwargs):
        raise AssertionError("チュートリアルから共有CSVに書き込めません。")

    monkeypatch.setattr(SOC, "init_csv", fail_on_write)
    monkeypatch.setattr(SOC, "append_event_csv", fail_on_write)
    page = AppTest.from_file(str(ROOT / "simulator/mission_page.py"), default_timeout=20).run()
    page.multiselect[0].set_value(["L01"])
    page.selectbox[1].select("判断を保留")
    page.selectbox[2].select("中")
    page.multiselect[1].set_value(["追加ログだけを確認し、対応は保留する"])
    page.button[0].click().run()
    assert not page.exception
    assert page.metric[0].value == "0 / 100"


@pytest.mark.parametrize("selection", tuple(MISSIONS)[1:])
def test_phase3_mission_through_result_and_switch(selection):
    page = AppTest.from_file(str(ROOT / "simulator/mission_page.py"), default_timeout=20).run()
    page.text_input[0].set_value("192.0.2.45").run()
    page.radio[0].set_value(selection).run()
    mission = load_mission(selection)
    assert not page.exception
    assert page.title[0].value == mission["title"]
    assert page.text_input[0].value == ""
    assert page.dataframe[0].value["ID"].tolist() == [row["ID"] for row in mission["logs"]]
    assert not any(mission["explanation"] in item.value for item in page.markdown)

    page.multiselect[0].set_value(mission["evidence"])
    page.selectbox[1].select(mission["classification"])
    page.selectbox[2].select(mission["severity"])
    page.multiselect[1].set_value(mission["responses"])
    page.text_area[0].set_value("同じ対象に関する観測を照合。")
    page.button[0].click().run()
    assert not page.exception
    assert page.metric[0].value == "100 / 100"
    assert page.metric[1].value == "S"
    assert any(mission["explanation"] in item.value for item in page.markdown)

    page.radio[0].set_value(next(iter(MISSIONS))).run()
    assert not page.metric
    assert not page.multiselect[0].value


def test_rank_boundaries():
    assert [score_rank(score) for score in (0, 59, 60, 69, 70, 79, 80, 89, 90, 100)] == [
        "D", "D", "C", "C", "B", "B", "A", "A", "S", "S",
    ]
