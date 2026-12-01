import math
import shutil
from pathlib import Path

import pandas as pd
from streamlit.testing.v1 import AppTest

from app import assign_grades, calculate_scores, initialize_database, load_source


def test_attendance_scores_follow_absence_bands():
    source = pd.DataFrame({
        "sid": [str(i) for i in range(7)], "name": [f"N{i}" for i in range(7)],
        "dept": ["CS"] * 7, "mid": [30] * 7, "fin": [30] * 7,
        "absent": [0, 1, 2, 3, 4, 5, 6], "hw": [9] * 7,
    })

    result = calculate_scores(source)

    by_sid = result.set_index("sid")
    assert [by_sid.loc[str(i), "att"] for i in range(7)] == [10, 10, 8, 8, 6, 6, 0]


def test_grade_quotas_respect_floor_cumulative_cutoffs():
    grades = assign_grades(pd.Series(range(1, 11)), pd.Series([10] * 10), pd.Series([1] * 10), pd.Series(range(1, 11)))

    assert grades.tolist() == ["A", "A", "A", "B", "B", "B", "B", "C", "C", "F"]


def test_grade_quotas_never_exceed_maximum_percentages():
    n = 7
    grades = assign_grades(pd.Series(range(1, n + 1)), pd.Series([10] * n), pd.Series([1] * n), pd.Series(range(1, n + 1)))

    assert grades.value_counts().get("A", 0) <= math.floor(n * 0.30)
    assert grades.value_counts().get("B", 0) <= math.floor(n * 0.70)
    assert grades.value_counts().get("C", 0) <= math.floor(n * 0.95) - math.floor(n * 0.70)
    assert grades.value_counts().get("F", 0) == math.ceil(n * 0.05)


def test_attendance_or_zero_homework_overrides_grade_to_failure():
    grades = assign_grades(pd.Series([100, 99, 98]), pd.Series([0, 10, 10]), pd.Series([0, 10, 10]), pd.Series([1, 2, 3]))

    assert grades.tolist()[0] == "F"


def test_load_source_supports_csv_and_initializes_empty_database(tmp_path):
    csv_path = tmp_path / "scr.csv"
    csv_path.write_text("sid,name,dept,mid,fin,absent,hw\n1001,Kim,CS,30,35,0,9\n", encoding="utf-8")

    loaded = load_source(csv_path)
    db_path = tmp_path / "stat2030.db"
    initialize_database(db_path)

    assert loaded.loc[0, "name"] == "Kim"
    assert db_path.exists()


def test_done_button_clears_lookup_inputs_and_result(tmp_path):
    app_path = Path(__file__).parents[1] / "app.py"
    shutil.copy(app_path, tmp_path / "app.py")
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "scr.csv").write_text(
        "sid,name,dept,mid,fin,absent,hw\n1001,Kim,CS,30,35,0,9\n",
        encoding="utf-8",
    )
    app = AppTest.from_file(str(tmp_path / "app.py")).run(timeout=10)

    app.text_input[0].set_value("1001")
    app.text_input[1].set_value("Kim")
    app.button[0].click().run(timeout=10)
    app.button[1].click().run(timeout=10)

    assert [widget.value for widget in app.text_input] == ["", ""]
    assert "Kim님의 성적" not in [widget.value for widget in app.subheader]
