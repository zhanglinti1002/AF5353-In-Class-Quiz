"""Basic database tests for the AF5353 In-Class Quiz app (run with pytest or python)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import config
import db


def _setup(tmp_path):
    conn = db.get_connection(tmp_path / "test_quiz.db")
    db.create_schema(conn)
    exs, _ = db.load_exercises_json()
    db.upsert_exercises(conn, exs)
    db.seed_default_users(conn)
    db.upsert_students(conn, [
        {"student_id": "S001", "name": "Alice Chan"},
        {"student_id": "S002", "name": "Bob Lee"},
    ])
    return conn


def test_login_and_roles(tmp_path):
    conn = _setup(tmp_path)
    try:
        assert db.staff_login(conn, "T001", config.DEFAULT_STAFF_PASSWORD)["role"] == "instructor"
        assert db.staff_login(conn, "T001", "wrong") is None
        assert db.student_login(conn, "S001", "alice chan")["role"] == "student"
        assert db.student_login(conn, "S001", "wrong name") is None
        t = db.student_login(conn, "TEST001", "Testing Student")
        assert t["role"] == "test_student" and int(t["is_test"]) == 1
        assert db.staff_login(conn, "S001", config.DEFAULT_STAFF_PASSWORD) is None
    finally:
        conn.close()


def test_submit_and_points(tmp_path):
    conn = _setup(tmp_path)
    try:
        s1 = db.get_user(conn, "S001")
        # 1.1 correct -> base 1 + bonus 1 = 2
        res = db.submit_response(conn, "1.1", s1, "C")
        assert res["is_correct"] is True and res["total_points"] == 2
        assert db.get_total_points(conn, "S001") == 2
        # duplicate rejected
        try:
            db.submit_response(conn, "1.1", s1, "A")
            raise AssertionError("duplicate should raise")
        except ValueError:
            pass
        # 1.2 wrong multi -> 1 point
        res2 = db.submit_response(conn, "1.2", s1, ["A", "B"])
        assert res2["is_correct"] is False and res2["total_points"] == 1
        # 1.3 text -> manual, base 1
        res3 = db.submit_response(conn, "1.3", s1, "Asset allocation is more important.")
        assert res3["is_correct"] is None and res3["total_points"] == 1
        assert db.get_total_points(conn, "S001") == 4
        # teacher marks text correct -> +1 bonus
        r = db.get_response(conn, "1.3", "S001")
        db.award_response_bonus(conn, r["response_id"], "T001", points=1)
        assert db.get_total_points(conn, "S001") == 5
    finally:
        conn.close()


def test_raise_hand_queue_and_award(tmp_path):
    conn = _setup(tmp_path)
    try:
        s1 = db.get_user(conn, "S001")
        s2 = db.get_user(conn, "S002")
        h1 = db.raise_hand(conn, "1.4", s2)
        h2 = db.raise_hand(conn, "1.4", s1)
        assert h1["raise_order"] == 1 and h2["raise_order"] == 2
        # duplicate raise returns existing
        h1b = db.raise_hand(conn, "1.4", s2)
        assert h1b["raise_order"] == 1
        queue = db.get_queue(conn, "1.4")
        assert [q["user_id"] for q in queue] == ["S002", "S001"]
        # teacher calls first and awards +2
        db.update_raise_status(conn, h1["raise_id"], "called")
        db.update_raise_status(conn, h1["raise_id"], "awarded", awarded_by="T001",
                               points=config.OPEN_ANSWER_POINTS)
        assert db.get_total_points(conn, "S002") == 2
        # skip second
        db.update_raise_status(conn, h2["raise_id"], "skipped")
        q = db.get_queue(conn, "1.4")
        assert q[0]["status"] == "awarded" and q[1]["status"] == "skipped"
        # closed raise-hand rejects raises
        db.set_exercise_flag(conn, "1.5", "raise_hand_open", False)
        try:
            db.raise_hand(conn, "1.5", s1)
            raise AssertionError("should reject when closed")
        except ValueError:
            pass
    finally:
        conn.close()


def test_issue_resolution_and_manual_award(tmp_path):
    conn = _setup(tmp_path)
    try:
        s1 = db.get_user(conn, "S001")
        db.create_issue(conn, s1, "Missing/wrong points", "Points not added", ex_id="1.1")
        issues = db.list_issues(conn, status="open")
        assert len(issues) == 1
        db.resolve_issue(conn, issues[0]["issue_id"], "Fixed", "TA001", adjust_points=1)
        assert db.list_issues(conn, status="open") == []
        assert db.get_total_points(conn, "S001") == 1
        db.grant_points(conn, "S002", 2, "open_answer", ex_id="1.4",
                        note="Answered openly", awarded_by="T001")
        assert db.get_total_points(conn, "S002") == 2
        # points summary
        ps = db.points_summary(conn)
        by_id = {r["user_id"]: r for r in ps}
        assert by_id["S001"]["total_points"] == 1
        assert by_id["S002"]["open_answer_points"] == 2
    finally:
        conn.close()


def test_test_student_data_excluded(tmp_path):
    conn = _setup(tmp_path)
    try:
        t = db.get_user(conn, "TEST001")
        db.submit_response(conn, "1.1", t, "C")
        db.raise_hand(conn, "1.1", t)
        # default summary excludes test student
        ps = db.points_summary(conn, include_test=False)
        assert all(r["user_id"] != "TEST001" for r in ps)
        # include_test shows test student
        ps_all = db.points_summary(conn, include_test=True)
        test_row = [r for r in ps_all if r["user_id"] == "TEST001"][0]
        assert test_row["total_points"] == 2 and test_row["is_test"] == 1
        # exports exclude test data by default
        assert all(r["user_id"] != "TEST001" for r in db.responses_all(conn, include_test=False))
        assert len(db.responses_all(conn, include_test=True)) == 1
        # clear test data
        db.clear_test_data(conn)
        assert db.responses_all(conn, include_test=True) == []
        assert db.get_total_points(conn, "TEST001") == 0
    finally:
        conn.close()


def test_all_exercises_loaded(tmp_path):
    conn = _setup(tmp_path)
    try:
        exs = db.list_exercises(conn)
        assert len(exs) == 13
        assert [e["ex_id"] for e in exs][:3] == ["1.1", "1.2", "1.3"]
        assert db.get_exercise(conn, "1.1")["qtype"] == "mcq"
        assert db.get_exercise(conn, "1.13")["qtype"] == "text"
    finally:
        conn.close()


if __name__ == "__main__":
    import tempfile
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            with tempfile.TemporaryDirectory() as d:
                fn(Path(d))
            print("PASS", name)
