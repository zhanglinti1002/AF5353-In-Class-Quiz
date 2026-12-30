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
        for ex in ("1.1", "1.2", "1.3", "1.13"):
            db.set_exercise_open(conn, ex, True)
        s1 = db.get_user(conn, "S001")
        # 1.1 multi-select correct (A+C) -> base 1 + bonus 1 = 2
        res = db.submit_response(conn, "1.1", s1, ["A", "C"])
        assert res["is_correct"] is True and res["total_points"] == 2
        assert db.get_total_points(conn, "S001") == 2
        # Update after submit: answer changes, but grade/points stay fixed (方案 A)
        res_wrong = db.submit_response(conn, "1.1", s1, ["A"])
        assert res_wrong["updated"] is True and res_wrong["points_locked"] is True
        assert res_wrong["is_correct"] is True and res_wrong["total_points"] == 2
        assert db.get_total_points(conn, "S001") == 2
        r11 = db.get_response(conn, "1.1", "S001")
        assert r11["answer_text"].startswith("A.")
        # update allowed even after teacher closes the question; score still fixed
        db.set_exercise_open(conn, "1.1", False)
        res_closed_update = db.submit_response(conn, "1.1", s1, ["A", "C"])
        assert res_closed_update["updated"] is True and res_closed_update["total_points"] == 2
        assert db.get_total_points(conn, "S001") == 2
        # 1.2 wrong multi -> 1 point
        res2 = db.submit_response(conn, "1.2", s1, ["A", "B"])
        assert res2["is_correct"] is False and res2["total_points"] == 1
        # 1.3 dropdown correct -> 2 points
        res_dd = db.submit_response(conn, "1.3", s1, "asset_allocation")
        assert res_dd["is_correct"] is True and res_dd["total_points"] == 2
        # 1.3 update wrong -> grade/points stay fixed at 2
        res_dd2 = db.submit_response(conn, "1.3", s1, "security_selection")
        assert res_dd2["updated"] is True and res_dd2["total_points"] == 2
        assert res_dd2["is_correct"] is True
        # 1.13 text -> manual, base 1
        res3 = db.submit_response(conn, "1.13", s1, "Trader A filled at 30.40.")
        assert res3["is_correct"] is None and res3["total_points"] == 1
        assert db.get_total_points(conn, "S001") == 2 + 1 + 2 + 1
        # teacher marks text correct -> +1 bonus (total fixed at 2 for this question)
        r = db.get_response(conn, "1.13", "S001")
        db.award_response_bonus(conn, r["response_id"], "T001", points=1)
        assert db.get_total_points(conn, "S001") == 7
        # updating the text answer keeps the fixed grade/bonus
        res_text2 = db.submit_response(conn, "1.13", s1, "Revised answer sentence.")
        assert res_text2["updated"] is True and res_text2["total_points"] == 2
        assert db.get_total_points(conn, "S001") == 7
    finally:
        conn.close()


def test_handwriting_and_test_student_resubmit(tmp_path):
    conn = _setup(tmp_path)
    try:
        db.set_exercise_open(conn, "1.1", True)
        db.set_exercise_open(conn, "1.13", True)
        s1 = db.get_user(conn, "S001")
        hw1 = "data:image/png;base64,AAAA"
        hw2 = "data:image/png;base64,BBBB"
        res = db.submit_response(conn, "1.13", s1, "", notes="my note", handwriting=hw1)
        assert res["total_points"] == 1 and res["handwriting"] == hw1
        assert db.get_response(conn, "1.13", "S001")["handwriting"] == hw1
        # update handwriting / notes / answer; score fixed
        res2 = db.submit_response(conn, "1.13", s1, "typed answer", notes="new note", handwriting=hw2)
        assert res2["updated"] is True and res2["total_points"] == 1
        r = db.get_response(conn, "1.13", "S001")
        assert r["handwriting"] == hw2 and r["notes"] == "new note"
        # empty handwriting clears it
        db.submit_response(conn, "1.13", s1, "typed answer", handwriting="")
        assert not db.get_response(conn, "1.13", "S001")["handwriting"]
        # testing student: unlimited resubmits, re-graded each time
        t = db.get_user(conn, "TEST001")
        r1 = db.submit_response(conn, "1.1", t, ["A", "C"])
        assert r1["total_points"] == 2
        r2 = db.submit_response(conn, "1.1", t, ["A"])
        assert r2["updated"] is True and r2["points_locked"] is False
        assert r2["is_correct"] is False and r2["total_points"] == 1
        assert db.get_total_points(conn, "TEST001") == 1
    finally:
        conn.close()


def test_raise_hand_queue_and_award(tmp_path):
    conn = _setup(tmp_path)
    try:
        db.set_exercise_open(conn, "1.4", True)
        db.set_exercise_open(conn, "1.5", True)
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
        # raise hand +1, then open answer award +2 = 3
        assert db.get_total_points(conn, "S002") == 3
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
        issues = db.list_issues(conn, status="pending")
        assert len(issues) == 1
        # TA cannot process before teacher approves
        try:
            db.resolve_issue(conn, issues[0]["issue_id"], "Fixed", "TA001", adjust_points=1)
            raise AssertionError("should require teacher approval first")
        except ValueError:
            pass
        db.approve_issue(conn, issues[0]["issue_id"], "T001", "Instructor")
        assert db.list_issues(conn, status="pending") == []
        assert len(db.list_issues(conn, status="approved")) == 1
        db.resolve_issue(conn, issues[0]["issue_id"], "Fixed", "TA001", adjust_points=1)
        assert db.list_issues(conn, status="approved") == []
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
        db.set_exercise_open(conn, "1.1", True)
        t = db.get_user(conn, "TEST001")
        db.submit_response(conn, "1.1", t, ["A", "C"])
        db.raise_hand(conn, "1.1", t)
        # default summary excludes test student
        ps = db.points_summary(conn, include_test=False)
        assert all(r["user_id"] != "TEST001" for r in ps)
        # include_test shows test student
        ps_all = db.points_summary(conn, include_test=True)
        test_row = [r for r in ps_all if r["user_id"] == "TEST001"][0]
        assert test_row["total_points"] == 3 and test_row["is_test"] == 1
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
        assert db.get_exercise(conn, "1.1")["qtype"] == "multi"
        assert db.get_exercise(conn, "1.3")["qtype"] == "dropdown"
        assert db.get_exercise(conn, "1.6")["qtype"] == "multi"
        assert db.get_exercise(conn, "1.13")["qtype"] == "text"
        # all exercises start CLOSED until the teacher opens them in class
        assert all(int(e["active"]) == 0 for e in exs)
    finally:
        conn.close()


def test_photo_attachments(tmp_path):
    conn = _setup(tmp_path)
    try:
        db.set_exercise_open(conn, "1.13", True)
        s1 = db.get_user(conn, "S001")
        p1 = {"filename": "a.jpg", "mime": "image/jpeg", "size_bytes": 5,
              "data_b64": "aGVsbG8="}
        res = db.submit_response(conn, "1.13", s1, "First answer", photos=[p1])
        assert res["n_photos"] == 1
        ph = db.get_response_photos(conn, "1.13", "S001")
        assert len(ph) == 1 and ph[0]["filename"] == "a.jpg"
        # submit new photo -> replaces old photo
        p2 = {"filename": "b.jpg", "mime": "image/jpeg", "size_bytes": 6,
              "data_b64": "d29ybGQ="}
        res2 = db.submit_response(conn, "1.13", s1, "Second answer", photos=[p2])
        assert res2["updated"] is True and res2["n_photos"] == 1
        ph2 = db.get_response_photos(conn, "1.13", "S001")
        assert len(ph2) == 1 and ph2[0]["filename"] == "b.jpg"
        # resubmit without new photos -> existing photo kept
        res3 = db.submit_response(conn, "1.13", s1, "Third answer")
        assert res3["updated"] is True
        assert len(db.get_response_photos(conn, "1.13", "S001")) == 1
        rows = db.list_responses(conn, "1.13", include_test=False)
        assert int(rows[0]["photo_count"]) == 1
        # student review data includes response + photo access
        mine = db.get_student_responses(conn, "S001")
        assert any(r["ex_id"] == "1.13" for r in mine)
        assert len(db.photos_all(conn, include_test=False)) == 1
        # test student photos excluded then cleared
        t = db.get_user(conn, "TEST001")
        db.submit_response(conn, "1.13", t, "Test", photos=[p1])
        assert len(db.photos_all(conn, include_test=False)) == 1
        assert len(db.photos_all(conn, include_test=True)) == 2
        db.clear_test_data(conn)
        assert len(db.photos_all(conn, include_test=True)) == 1
        assert db.get_response_photos(conn, "1.13", "TEST001") == []
    finally:
        conn.close()


def test_notes_and_lecture_attendance(tmp_path):
    conn = _setup(tmp_path)
    try:
        for ex in ("1.1", "1.3", "1.13"):
            db.set_exercise_open(conn, ex, True)
        s1 = db.get_user(conn, "S001")
        res = db.submit_response(conn, "1.3", s1, "asset_allocation",
                                 notes="Asset allocation is important due to diversification.")
        assert res["total_points"] == 2
        r = db.get_response(conn, "1.3", "S001")
        assert "diversification" in (r.get("notes") or "")
        # resubmit without notes keeps existing notes
        db.submit_response(conn, "1.3", s1, "asset_allocation")
        assert "diversification" in (db.get_response(conn, "1.3", "S001").get("notes") or "")
        # resubmit with new notes updates notes
        db.submit_response(conn, "1.3", s1, "asset_allocation", notes="Updated note")
        assert db.get_response(conn, "1.3", "S001")["notes"] == "Updated note"
        # student review rows include notes
        mine = db.get_student_responses(conn, "S001")
        assert mine[0]["notes"] == "Updated note"
        # attendance matrix per lecture
        att = db.lecture_attendance(conn, "1")
        assert len(att) == 2
        s1_row = next(r for r in att if r["Student ID"] == "S001")
        s2_row = next(r for r in att if r["Student ID"] == "S002")
        assert s1_row["Ex 1.3"] == "Yes" and s1_row["Ex 1.1"] == "No"
        assert s2_row["Ex 1.3"] == "No"
        assert s1_row["Submitted count"] == 1
        assert s1_row["Total exercises"] == 13
        assert s1_row["Total points (lecture)"] == 2
        assert s2_row["Total points (lecture)"] == 0
    finally:
        conn.close()


def test_materials_update_and_clear_raises(tmp_path):
    conn = _setup(tmp_path)
    try:
        db.set_exercise_open(conn, "1.1", True)
        db.set_exercise_open(conn, "1.4", True)
        s1 = db.get_user(conn, "S001")
        s2 = db.get_user(conn, "S002")
        # materials require a submitted answer first
        try:
            db.update_response_materials(conn, "1.1", "S001", photos=[])
            raise AssertionError("should require response first")
        except ValueError:
            pass
        db.submit_response(conn, "1.1", s1, ["A", "C"])
        assert db.get_total_points(conn, "S001") == 2
        # upload materials later: does not change answer/score
        p = {"filename": "m.jpg", "mime": "image/jpeg", "size_bytes": 5,
             "drive_file_id": "drv1", "data_b64": ""}
        db.update_response_materials(conn, "1.1", "S001", photos=[p],
                                     handwriting_file_id="hw1")
        r = db.get_response(conn, "1.1", "S001")
        assert r["handwriting_file_id"] == "hw1" and r["total_points"] == 2
        ph = db.get_response_photos(conn, "1.1", "S001")
        assert len(ph) == 1 and ph[0]["drive_file_id"] == "drv1"
        # photos-only update keeps handwriting; handwriting-only update keeps photos
        db.update_response_materials(conn, "1.1", "S001", photos=[p])
        assert db.get_response(conn, "1.1", "S001")["handwriting_file_id"] == "hw1"
        db.update_response_materials(conn, "1.1", "S001", handwriting_file_id="hw2")
        assert db.get_response(conn, "1.1", "S001")["handwriting_file_id"] == "hw2"
        assert len(db.get_response_photos(conn, "1.1", "S001")) == 1
        # raise hand queue reset
        h1 = db.raise_hand(conn, "1.4", s1)
        h2 = db.raise_hand(conn, "1.4", s2)
        assert h2["raise_order"] == 2
        db.clear_hand_raises(conn, "1.4")
        assert db.get_queue(conn, "1.4") == []
        h1b = db.raise_hand(conn, "1.4", s2)
        assert h1b["raise_order"] == 1   # everyone can raise again from rank 1
    finally:
        conn.close()


def test_drive_file_id_storage(tmp_path):
    conn = _setup(tmp_path)
    try:
        db.set_exercise_open(conn, "1.13", True)
        s1 = db.get_user(conn, "S001")
        photos = [{"filename": "x.jpg", "mime": "image/jpeg", "size_bytes": 10,
                   "drive_file_id": "drive_file_123", "data_b64": ""}]
        res = db.submit_response(conn, "1.13", s1, "answer text", photos=photos,
                                 handwriting_file_id="drive_hw_1")
        assert res["n_photos"] == 1
        ph = db.get_response_photos(conn, "1.13", "S001")
        assert len(ph) == 1 and ph[0]["drive_file_id"] == "drive_file_123"
        assert (ph[0]["data_b64"] or "") == ""
        r = db.get_response(conn, "1.13", "S001")
        assert r["handwriting_file_id"] == "drive_hw_1"
        assert not r["handwriting"]
        # update with new drive handwriting id; score stays fixed
        res2 = db.submit_response(conn, "1.13", s1, "answer text 2",
                                  handwriting_file_id="drive_hw_2")
        assert res2["updated"] is True and res2["total_points"] == 1
        assert db.get_response(conn, "1.13", "S001")["handwriting_file_id"] == "drive_hw_2"
        # clear handwriting with empty string
        db.submit_response(conn, "1.13", s1, "answer text 3", handwriting_file_id="")
        assert db.get_response(conn, "1.13", "S001")["handwriting_file_id"] is None
        # photos metadata includes drive_file_id
        pa = db.photos_all(conn)
        assert pa and pa[0]["drive_file_id"] == "drive_file_123"
    finally:
        conn.close()


def test_issue_thread_reply_and_settle(tmp_path):
    conn = _setup(tmp_path)
    try:
        s1 = db.get_user(conn, "S001")
        iid = db.create_issue(conn, s1, "Missing/wrong points", "Please check my points",
                              ex_id="1.1")
        assert iid >= 1
        msgs = db.get_issue_messages(conn, iid)
        assert len(msgs) == 1 and msgs[0]["sender_role"] == "student"
        # student follow-up
        db.add_issue_message(conn, iid, "student", "S001", "Alice Chan", "Any update?")
        assert len(db.get_issue_messages(conn, iid)) == 2
        # teacher approval required before TA reply/settle
        try:
            db.update_issue_reply(conn, iid, "Checking...", "TA001", "TA 1")
            raise AssertionError("TA should not reply before teacher approval")
        except ValueError:
            pass
        db.approve_issue(conn, iid, "T001", "Instructor")
        iss = db.list_issues(conn, status="approved")[0]
        assert iss["status"] == "approved" and iss["approved_by"] == "T001"
        assert len(db.get_issue_messages(conn, iid)) == 3
        # TA saves brief reply, keeps open
        db.update_issue_reply(conn, iid, "Checking with instructor.", "TA001", "TA 1")
        iss = db.list_issues(conn, status="approved")[0]
        assert iss["status"] == "approved" and iss["ta_reply"] == "Checking with instructor."
        assert len(db.get_issue_messages(conn, iid)) == 4
        # TA settles + adjusts points
        db.resolve_issue(conn, iid, "Fixed: +1 point added", "TA001",
                         adjust_points=1, adjust_note="missing submit point")
        assert db.list_issues(conn, status="approved") == []
        settled = db.list_issues(conn, status="settled")
        assert len(settled) == 1 and settled[0]["ta_reply"] == "Fixed: +1 point added"
        assert db.get_total_points(conn, "S001") == 1
        assert len(db.get_issue_messages(conn, iid)) == 5
    finally:
        conn.close()


def test_student_profile_fields(tmp_path):
    conn = _setup(tmp_path)
    try:
        db.upsert_students(conn, [
            {"student_id": "S010", "name": "Dora Ho", "salutation": "Ms.",
             "program": "MAFA", "email": "dora@example.com"},
            {"student_id": "S011", "name": "Eric Ng", "salutation": "Mr",
             "program": "mof", "email": "eric@example.com"},
        ])
        d = db.get_user(conn, "S010")
        e = db.get_user(conn, "S011")
        assert d["salutation"] == "Ms." and d["program"] == "MAFA"
        assert e["salutation"] == "Mr." and e["program"] == "MOF"
        # student updates own profile
        db.update_student_profile(conn, "S010", salutation="Mr.", program="MOF",
                                  email="new@example.com")
        u = db.get_user(conn, "S010")
        assert u["salutation"] == "Mr." and u["program"] == "MOF" and u["email"] == "new@example.com"
        # list students contains fields
        ls = {s["user_id"]: s for s in db.list_students(conn)}
        assert ls["S010"]["program"] == "MOF"
        # attendance includes salutation/program/email columns
        att = db.lecture_attendance(conn, "1")
        row = next(r for r in att if r["Student ID"] == "S010")
        assert row["Salutation"] == "Mr." and row["Program"] == "MOF"
        assert row["Email"] == "new@example.com"
        # points summary includes fields
        ps = {r["user_id"]: r for r in db.points_summary(conn)}
        assert ps["S010"]["salutation"] == "Mr." and ps["S010"]["program"] == "MOF"
    finally:
        conn.close()


def test_teacher_open_close_gate(tmp_path):
    conn = _setup(tmp_path)
    try:
        s1 = db.get_user(conn, "S001")
        # closed by default: cannot submit or raise hand
        try:
            db.submit_response(conn, "1.1", s1, "C")
            raise AssertionError("closed exercise should reject submission")
        except ValueError:
            pass
        try:
            db.raise_hand(conn, "1.1", s1)
            raise AssertionError("closed exercise should reject raise hand")
        except ValueError:
            pass
        # teacher opens -> both allowed
        db.set_exercise_open(conn, "1.1", True)
        ex = db.get_exercise(conn, "1.1")
        assert int(ex["active"]) == 1 and int(ex["raise_hand_open"]) == 1
        res = db.submit_response(conn, "1.1", s1, ["A", "C"])
        assert res["total_points"] == 2
        hr = db.raise_hand(conn, "1.1", s1)
        assert hr["raise_order"] >= 1
        # teacher closes -> new submissions blocked, but existing student can still update (score fixed)
        db.set_exercise_open(conn, "1.1", False)
        upd = db.submit_response(conn, "1.1", s1, ["A"])
        assert upd["updated"] is True and upd["total_points"] == 2
        assert db.get_total_points(conn, "S001") == 3
        s2 = db.get_user(conn, "S002")
        try:
            db.submit_response(conn, "1.1", s2, "A")
            raise AssertionError("closed exercise should reject submission")
        except ValueError:
            pass
        try:
            db.raise_hand(conn, "1.1", s2)
            raise AssertionError("closed exercise should reject raise hand")
        except ValueError:
            pass
        # close all
        db.set_exercise_open(conn, "1.2", True)
        db.close_all_exercises(conn)
        assert all(int(e["active"]) == 0 for e in db.list_exercises(conn))
    finally:
        conn.close()


if __name__ == "__main__":
    import tempfile
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            with tempfile.TemporaryDirectory() as d:
                fn(Path(d))
            print("PASS", name)
