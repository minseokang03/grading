from __future__ import annotations

import math
import sqlite3
from pathlib import Path

import pandas as pd
import streamlit as st

BASE_DIR = Path(__file__).resolve().parent
DATA_PATH = BASE_DIR / "data" / "scr.csv"
DB_PATH = BASE_DIR / "stat2030.db"
REQUIRED_COLUMNS = ["sid", "name", "dept", "mid", "fin", "absent", "hw"]
GRADE_ORDER = ["A", "B", "C", "F"]


def load_source(path: str | Path = DATA_PATH) -> pd.DataFrame:
    """Load CSV or Excel input. Missing files yield a valid empty table."""
    path = Path(path)
    if not path.exists():
        return pd.DataFrame(columns=REQUIRED_COLUMNS)
    suffix = path.suffix.lower()
    if suffix in {".xlsx", ".xlsm", ".xls"}:
        frame = pd.read_excel(path)
    else:
        try:
            frame = pd.read_csv(path, encoding="utf-8-sig")
        except UnicodeDecodeError:
            frame = pd.read_csv(path, encoding="cp949")
    frame.columns = [str(column).strip().lower() for column in frame.columns]
    missing = sorted(set(REQUIRED_COLUMNS) - set(frame.columns))
    if missing:
        raise ValueError(f"입력 파일에 필수 컬럼이 없습니다: {', '.join(missing)}")
    return frame[REQUIRED_COLUMNS].copy()


def assign_grades(total: pd.Series, att: pd.Series, hw: pd.Series, ranks: pd.Series) -> pd.Series:
    """Assign cumulative percentile bands, then apply mandatory F overrides.

    The cumulative cutoff ranks are floor(N * 0.30), floor(N * 0.70), and
    floor(N * 0.95). Students after the 95th-percentile cutoff receive F;
    attendance/homework overrides can increase the F rate. Small classes may
    round an entire band down to zero students.
    """
    n = len(total)
    result = pd.Series("F", index=total.index, dtype="object")
    if n == 0:
        return result
    forced_f = (att.eq(0) | hw.eq(0)).fillna(True)
    a_end = math.floor(n * 0.30)
    b_end = math.floor(n * 0.70)
    bottom_start = math.floor(n * 0.95) + 1
    result.loc[ranks.le(a_end) & ~forced_f] = "A"
    result.loc[ranks.gt(a_end) & ranks.le(b_end) & ~forced_f] = "B"
    result.loc[ranks.gt(b_end) & ranks.lt(bottom_start) & ~forced_f] = "C"
    result.loc[ranks.ge(bottom_start)] = "F"
    return result


def calculate_scores(source: pd.DataFrame) -> pd.DataFrame:
    """Validate and calculate attendance, totals, ranks, and grades."""
    frame = source.copy()
    frame.columns = [str(column).strip().lower() for column in frame.columns]
    missing = sorted(set(REQUIRED_COLUMNS) - set(frame.columns))
    if missing:
        raise ValueError(f"필수 컬럼이 없습니다: {', '.join(missing)}")
    frame = frame[REQUIRED_COLUMNS].copy()
    for column in ["mid", "fin", "absent", "hw"]:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    if frame[["mid", "fin", "absent", "hw"]].isna().any().any():
        raise ValueError("mid, fin, absent, hw 컬럼에는 숫자 값이 있어야 합니다.")
    if (frame["mid"].lt(0) | frame["mid"].gt(40)).any():
        raise ValueError("mid 점수는 0~40 범위여야 합니다.")
    if (frame["fin"].lt(0) | frame["fin"].gt(40)).any():
        raise ValueError("fin 점수는 0~40 범위여야 합니다.")
    if (frame["hw"].lt(0) | frame["hw"].gt(10)).any():
        raise ValueError("hw 점수는 0~10 범위여야 합니다.")
    if (frame["absent"].lt(0) | (frame["absent"] % 1 != 0)).any():
        raise ValueError("absent는 0 이상의 정수여야 합니다.")
    frame["sid"] = frame["sid"].astype("string").str.strip()
    frame["name"] = frame["name"].astype("string").str.strip()
    if frame["sid"].isna().any() or frame["name"].isna().any() or frame["sid"].eq("").any() or frame["name"].eq("").any():
        raise ValueError("sid와 name은 비어 있을 수 없습니다.")
    if frame["sid"].duplicated().any():
        raise ValueError("sid는 중복될 수 없습니다.")
    frame["dept"] = frame["dept"].fillna("").astype(str).str.strip()
    frame["att"] = frame["absent"].map(lambda value: 10 if value <= 1 else 8 if value <= 3 else 6 if value <= 5 else 0)
    frame["total"] = frame["mid"] + frame["fin"] + frame["att"] + frame["hw"]
    # Stable ties: students with equal totals share a competition rank.
    frame["rank"] = frame["total"].rank(method="min", ascending=False).astype(int)
    frame["grade"] = assign_grades(frame["total"], frame["att"], frame["hw"], frame["rank"])
    return frame.sort_values(["rank", "sid"], kind="stable").reset_index(drop=True)


def initialize_database(path: str | Path = DB_PATH) -> None:
    """Create the database schema even when the source data is absent."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as connection:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS grades (
                sid TEXT PRIMARY KEY, name TEXT NOT NULL, dept TEXT NOT NULL,
                mid REAL NOT NULL, fin REAL NOT NULL, absent INTEGER NOT NULL,
                hw REAL NOT NULL, att INTEGER NOT NULL, total REAL NOT NULL,
                rank INTEGER NOT NULL, grade TEXT NOT NULL
            )"""
        )
        connection.execute("CREATE INDEX IF NOT EXISTS idx_grades_grade ON grades(grade)")


def refresh_database(source_path: str | Path = DATA_PATH, db_path: str | Path = DB_PATH) -> pd.DataFrame:
    """Rebuild grades table from source, retaining an empty schema if no file exists."""
    source_path = Path(source_path)
    if not source_path.exists():
        initialize_database(db_path)
        return pd.DataFrame(columns=REQUIRED_COLUMNS + ["att", "total", "rank", "grade"])
    frame = calculate_scores(load_source(source_path))
    with sqlite3.connect(db_path) as connection:
        frame.to_sql("grades", connection, if_exists="replace", index=False)
        connection.execute("CREATE INDEX IF NOT EXISTS idx_grades_grade ON grades(grade)")
    return frame


def read_grades(db_path: str | Path = DB_PATH) -> pd.DataFrame:
    initialize_database(db_path)
    with sqlite3.connect(db_path) as connection:
        return pd.read_sql_query("SELECT * FROM grades ORDER BY rank, sid", connection)


def encouragement(grade: str) -> str:
    messages = {
        "A": "훌륭한 성과예요! 꾸준히 노력한 자신을 칭찬하고, 다음 목표에도 자신 있게 도전해 보세요.",
        "B": "좋은 성과를 거뒀어요! 지금의 학습 습관을 이어가면 더 큰 성장을 이룰 수 있어요.",
        "C": "수고 많았어요. 이번 결과를 다음 학기의 발판으로 삼아, 한 걸음씩 자신에게 맞는 방법을 찾아봐요.",
        "F": "이번 결과가 여러분의 가능성을 정하는 것은 아니에요. 잠시 숨을 고르고, 작은 목표부터 다시 시작해 봐요. 응원할게요!",
    }
    return messages.get(grade, "앞으로의 성장을 응원합니다.")


def reset_lookup() -> None:
    st.session_state.pop("lookup_result", None)
    st.session_state["sid_input"] = ""
    st.session_state["name_input"] = ""


def render_app() -> None:
    st.set_page_config(page_title="STAT2030 성적 조회", page_icon="📊", layout="wide")
    st.title("STAT2030 성적 조회")
    st.caption("학번과 이름을 입력해 성적을 확인하세요.")
    try:
        if not DB_PATH.exists() or DATA_PATH.exists():
            refresh_database()
        data = read_grades()
    except (ValueError, OSError, sqlite3.Error) as error:
        st.error(f"데이터를 불러오지 못했습니다: {error}")
        st.info("data/scr.csv의 컬럼과 점수 형식을 확인한 뒤 앱을 새로고침하세요.")
        return

    if not data.empty:
        left, right = st.columns(2)
        with left:
            st.subheader("등급별 학생 분포")
            distribution = data["grade"].value_counts().reindex(GRADE_ORDER, fill_value=0)
            st.bar_chart(distribution.rename_axis("등급"), x_label="등급", y_label="학생 수")
        with right:
            st.subheader("총점 분포")
            histogram = pd.cut(data["total"], bins=10, include_lowest=True).value_counts().sort_index()
            histogram.index = histogram.index.astype(str)
            st.bar_chart(histogram.rename_axis("총점 구간"), x_label="총점 구간", y_label="학생 수")
    else:
        st.info("등록된 성적 데이터가 없습니다. data/scr.csv 파일을 추가하면 대시보드가 표시됩니다.")

    if "sid_input" not in st.session_state:
        st.session_state["sid_input"] = ""
    if "name_input" not in st.session_state:
        st.session_state["name_input"] = ""
    with st.form("lookup_form"):
        sid_col, name_col = st.columns(2)
        sid = sid_col.text_input("학번", key="sid_input")
        name = name_col.text_input("이름", key="name_input")
        submitted = st.form_submit_button("성적 조회", type="primary")
    if submitted:
        match = data[(data["sid"].astype(str) == sid.strip()) & (data["name"].astype(str).str.strip() == name.strip())]
        if not sid.strip() or not name.strip():
            st.warning("학번과 이름을 모두 입력해 주세요.")
            st.session_state.pop("lookup_result", None)
        elif match.empty:
            st.error("일치하는 학생을 찾을 수 없습니다. 학번과 이름을 확인해 주세요.")
            st.session_state.pop("lookup_result", None)
        else:
            st.session_state["lookup_result"] = match.iloc[0].to_dict()

    result = st.session_state.get("lookup_result")
    if result:
        st.divider()
        st.subheader(f"{result['name']}님의 성적")
        labels = ["학번", "이름", "중간", "기말", "출석", "과제", "총점", "순위", "등급"]
        fields = ["sid", "name", "mid", "fin", "att", "hw", "total", "rank", "grade"]
        values = [result[field] for field in fields]
        cols = st.columns(3)
        for index, (label, value) in enumerate(zip(labels, values)):
            if label in {"mid", "fin", "hw", "total"} and isinstance(value, (int, float)):
                shown = f"{value:g}"
            else:
                shown = str(value)
            cols[index % 3].metric(label, shown)
        st.success(encouragement(str(result["grade"])))
        st.button("조회 완료", on_click=reset_lookup, key="done_button")


if __name__ == "__main__":
    render_app()
