"""AF5353 In-Class Quiz — Streamlit app (students, TAs, instructor, testing student).

Features
- One URL / QR for everyone (e.g. .../?lecture=1 or .../?lecture=1&ex=1.1).
- Students: see the question, ✋ Raise hand (records queue rank), submit answer
  (+1 point; +1 bonus if correct = total 2), report issues to TA, view total points
  and a coin-bottle (each $1 coin = 1 point).
- TAs / Instructor: live raise-hand queue (who is first, call / award +2 / skip),
  responses & manual marking, issues resolution + point adjustments, manual awards,
  points leaderboard, Excel/CSV export, test data cleanup, exercise management.
- Testing student account: TEST001 / "Testing Student" (role test_student; data
  flagged is_test=1 and excluded from official summaries/exports unless requested).

Run locally:  streamlit run app.py
"""

from __future__ import annotations

import json
import sys
from io import BytesIO
from pathlib import Path

import pandas as pd
import streamlit as st

_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import config
import db
from scripts.coin_bottle import coin_bottle_svg

st.set_page_config(page_title=config.APP_TITLE, page_icon="✋", layout="wide")


@st.cache_resource
def _bootstrap():
    conn = db.get_connection()
    try:
        db.create_schema(conn)
        exercises, _ = db.load_exercises_json()
        db.upsert_exercises(conn, exercises, overwrite=False)
        db.seed_default_users(conn)
    finally:
        conn.close()
    return True


_bootstrap()


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def _conn():
    return db.get_connection()


def _qp_value(key, default=None):
    val = st.query_params.get(key)
    if isinstance(val, list):
        val = val[0] if val else None
    return val if val not in (None, "") else default


def _go_to_exercise(lecture, ex_id):
    st.query_params["lecture"] = str(lecture)
    if ex_id:
        st.query_params["ex"] = str(ex_id)
    else:
        try:
            del st.query_params["ex"]
        except Exception:
            pass
    st.rerun()


def _flash(msg, kind="success"):
    st.session_state["flash"] = (kind, msg)


def _show_flash():
    f = st.session_state.pop("flash", None)
    if not f:
        return
    kind, msg = f
    if kind == "success":
        st.success(msg)
    elif kind == "info":
        st.info(msg)
    elif kind == "warning":
        st.warning(msg)
    else:
        st.error(msg)


def _option_map(options):
    opts = options or []
    labels = [f"{o.get('key')}. {o.get('text')}" for o in opts]
    mapping = {lab: str(o.get("key")) for lab, o in zip(labels, opts)}
    return opts, labels, mapping


def _option_label(options, key):
    for o in options or []:
        if str(o.get("key")) == str(key):
            return f"{o.get('key')}. {o.get('text')}"
    return str(key)


def _status_label(status):
    return {
        "waiting": "等待老师点名 (waiting)",
        "called": "老师已点名 (called)",
        "awarded": "已获得口头回答加分 (awarded)",
        "skipped": "已跳过 (skipped)",
    }.get(status, status)


# ---------------------------------------------------------------------------
# Student: answer widgets + submit
# ---------------------------------------------------------------------------
def _render_answer_widgets(exercise, user_id):
    """Render question inputs and return (answer, is_valid)."""
    ex_id = exercise["ex_id"]
    qtype = exercise.get("qtype", "text")
    options = exercise.get("options") or []
    items = exercise.get("items") or []

    if qtype == "mcq":
        _, labels, mapping = _option_map(options)
        choice = st.radio("选择答案 / Choose one:", labels, index=None,
                          key=f"ans_mcq_{ex_id}_{user_id}")
        return (mapping.get(choice) if choice else None), choice is not None

    if qtype == "multi":
        _, labels, mapping = _option_map(options)
        chosen = st.multiselect("选择所有正确选项 / Select all that apply:",
                                labels, key=f"ans_multi_{ex_id}_{user_id}")
        return [mapping[c] for c in chosen], len(chosen) > 0

    if qtype == "tf_multi":
        answers = []
        valid = True
        for i, item in enumerate(items):
            v = st.radio(item, ["True", "False"], index=None, horizontal=True,
                         key=f"ans_tf_{ex_id}_{user_id}_{i}")
            if v is None:
                valid = False
                answers.append(None)
            else:
                answers.append(v == "True")
        return answers, valid

    if qtype == "matching":
        _, labels, mapping = _option_map(options)
        answers = []
        valid = True
        for i, item in enumerate(items):
            choice = st.selectbox(item, [""] + labels, index=0,
                                  key=f"ans_match_{ex_id}_{user_id}_{i}")
            if not choice:
                valid = False
                answers.append(None)
            else:
                answers.append(mapping[choice])
        return answers, valid

    if qtype == "text":
        text = st.text_area("你的答案 / Your answer:", key=f"ans_text_{ex_id}_{user_id}")
        txt = (text or "").strip()
        return txt, len(txt) > 0

    if qtype == "multi_text":
        answers = []
        valid = True
        for i, item in enumerate(items):
            text = st.text_area(item, key=f"ans_mtext_{ex_id}_{user_id}_{i}")
            txt = (text or "").strip()
            if not txt:
                valid = False
            answers.append(txt)
        return answers, valid

    text = st.text_area("你的答案 / Your answer:", key=f"ans_generic_{ex_id}_{user_id}")
    txt = (text or "").strip()
    return txt, len(txt) > 0


def _render_student_points(user):
    conn = _conn()
    try:
        total = db.get_total_points(conn, user["user_id"])
        events = db.get_point_events(conn, user["user_id"])
        summary = db.points_summary(conn, include_test=True)
        row = next((r for r in summary if r["user_id"] == user["user_id"]), None)
    finally:
        conn.close()

    st.markdown("### 🪙 我的积分 / My points")
    c1, c2 = st.columns([1.05, 1.0])
    with c1:
        st.metric("总积分 / Total points", total)
        if row:
            bd = pd.DataFrame([
                {"来源 Source": "QR 提交 submit", "次数/积分 Points": row["submit_points"]},
                {"来源 Source": "答对 bonus correct", "次数/积分 Points": row["correct_bonus_points"]},
                {"来源 Source": "口头回答 open answer", "次数/积分 Points": row["open_answer_points"]},
                {"来源 Source": "其他/调整 adjustment", "次数/积分 Points": row["other_points"]},
            ])
            st.dataframe(bd, hide_index=True, width="stretch")
            st.caption(f"已提交题目数 Answered: {row['n_responses']} | 答对 Correct: {row['n_correct']}")
        if events:
            ev_df = pd.DataFrame(events)[["created_at", "ex_id", "points", "reason", "note", "awarded_by"]]
            with st.expander("积分明细 / Point history"):
                st.dataframe(ev_df, hide_index=True, width="stretch")
    with c2:
        st.caption("每个 $1 金币 = 1 分 / Each $1 coin = 1 point")
        st.html(coin_bottle_svg(total, title="My Coin Bottle"))


def _render_exercise(user, ex_id):
    conn = _conn()
    try:
        ex = db.get_exercise(conn, ex_id)
        if not ex:
            st.error(f"题目不存在 / Exercise {ex_id} not found.")
            return
        is_test = int(user.get("is_test") or 0)
        if is_test:
            st.warning("🧪 TESTING STUDENT (测试账号) — 你的数据会计入测试数据，不计入正式统计。")
        st.markdown(f"### Lecture {ex['lecture']} · Exercise {ex['ex_id']}")

        # ---- Teacher release gate: question hidden until teacher opens it ----
        if not int(ex.get("active", 0)):
            st.warning("🔒 本题尚未开放或已关闭 / This question is not open right now.")
            st.info("请在课堂上扫描老师屏幕上展示的该题 QR code；老师开放本题后才能查看题目、"
                    "举手并提交答案。 / Wait for the teacher to show the QR code and open this "
                    "question in class.")
            resp0 = db.get_response(conn, ex_id, user["user_id"])
            if resp0:
                st.caption(f"你之前已提交本题（得分 {resp0['total_points']} 分）。")
            if st.button("← 返回首页 / Back to home", key=f"back_locked_{ex_id}"):
                _go_to_exercise(ex.get("lecture", config.DEFAULT_LECTURE), None)
            return

        if st.button("← 返回首页 / Back to home", key=f"back_{ex_id}"):
            _go_to_exercise(ex.get("lecture", config.DEFAULT_LECTURE), None)
        st.markdown(f"#### {ex['title']}")
        st.markdown(f"**{ex['question']}**")
        _show_flash()

        # ---------------- Raise hand ----------------
        st.markdown("#### ✋ 举手 / Raise hand")
        hr = db.get_hand_raise(conn, ex_id, user["user_id"])
        if hr:
            msg = (f"你已举手：第 **{hr['raise_order']}** 位（{hr['raised_at']}）— "
                   f"{_status_label(hr['status'])}")
            if hr["status"] == "waiting":
                st.success(msg + "。请等待老师/TA 点名。")
            elif hr["status"] == "awarded":
                st.success(msg + f" — 已加 {hr['awarded_points']} 分。")
            else:
                st.info(msg)
        elif int(ex.get("raise_hand_open", 1)):
            if st.button("✋ Raise hand / 举手", key=f"raise_{ex_id}_{user['user_id']}",
                         type="primary"):
                try:
                    db.raise_hand(conn, ex_id, user)
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))
        else:
            st.info("老师已关闭本题举手 / Raise-hand is closed by the teacher.")

        # ---------------- Answer form ----------------
        st.markdown("#### ✍️ 提交答案 / Submit answer")
        st.caption("计分规则：提交答案 +1 分；答对 +1 bonus（共 2 分）；"
                   "口头公开回答由老师/TA 确认后额外 +2 分。")
        resp = db.get_response(conn, ex_id, user["user_id"])
        if resp:
            correct_txt = ("✅ 答对" if resp["is_correct"] == 1
                           else "❌ 答错" if resp["is_correct"] == 0
                           else "⏳ 待老师/TA 批改")
            st.info(f"你已提交（{resp['submitted_at']}）\n\n**{resp['answer_text']}**\n\n"
                    f"结果：{correct_txt}\n\n"
                    f"得分：参与 {resp['base_points']} 分 + bonus {resp['bonus_points']} 分 "
                    f"= **{resp['total_points']} 分**")
            if resp["is_correct"] is None:
                st.caption("文字/主观题：老师或 TA 批改后可能追加答对 bonus (+1)。")
        else:
            answer, valid = _render_answer_widgets(ex, user["user_id"])
            if st.button("提交答案 / Submit", key=f"submit_{ex_id}_{user['user_id']}",
                         type="primary"):
                if not valid:
                    st.warning("请先完整作答 / Please answer all parts before submitting.")
                else:
                    try:
                        res = db.submit_response(conn, ex_id, user, answer)
                        msg = f"✅ 提交成功：参与 +{res['base_points']} 分"
                        if res["is_correct"] is True:
                            msg += f"，答对 +{res['bonus_points']} bonus，共 {res['total_points']} 分"
                        elif res["is_correct"] is None:
                            msg += f"，共 {res['total_points']} 分（待老师/TA 批改答对 bonus）"
                        else:
                            msg += f"（答案不正确，本题 {res['total_points']} 分）"
                        _flash(msg, "success")
                        st.rerun()
                    except Exception as exc:
                        st.error(str(exc))

        # ---------------- Report issue ----------------
        with st.expander("⚠️ 报告问题给 TA / Report an issue"):
            category = st.selectbox(
                "问题类型 / Issue type:",
                ["题目或选项有误 Question/option error", "答案提交异常 Submission problem",
                 "分数漏加/分数有误 Missing/wrong points", "其他 Other"],
                key=f"iss_cat_{ex_id}_{user['user_id']}")
            message = st.text_area("说明 / Details:", key=f"iss_msg_{ex_id}_{user['user_id']}")
            if st.button("提交给 TA / Send to TA", key=f"iss_btn_{ex_id}_{user['user_id']}"):
                if not message.strip():
                    st.warning("请填写说明 / Please write details.")
                else:
                    db.create_issue(conn, user, category, message.strip(), ex_id=ex_id)
                    st.success("已发送给 TA，TA 会尽快处理。 / Sent to TA.")
            mine = [i for i in db.list_issues(conn, include_test=True)
                    if i["user_id"] == user["user_id"]]
            if mine:
                st.caption("我的问题记录 / My issues:")
                st.dataframe(pd.DataFrame(mine)[["created_at", "ex_id", "category", "status", "resolution"]],
                             hide_index=True, width="stretch")
    finally:
        conn.close()


def _render_student_home(user, lecture):
    st.markdown(f"### Lecture {lecture}")
    st.info("📱 请扫描老师在课堂屏幕上展示的 **题目 QR code** 进入题目。\n\n"
            "题目仅在老师课堂开放期间可以查看和提交；老师关闭后链接自动失效。\n\n"
            "Scan the **question QR code** shown by your teacher in class. Questions are "
            "only visible and answerable while the teacher has opened them in class.")


# ---------------------------------------------------------------------------
# Staff: live raise-hand queue (auto-refresh fragment)
# ---------------------------------------------------------------------------
@st.fragment(run_every="1s")
def _queue_fragment(ex_id, staff_id, staff_role):
    conn = _conn()
    try:
        ex = db.get_exercise(conn, ex_id)
        queue = db.get_queue(conn, ex_id, include_test=True)
        responses = db.list_responses(conn, ex_id, include_test=True)
    finally:
        conn.close()

    waiting = [q for q in queue if q["status"] == "waiting"]
    if waiting:
        first = waiting[0]
        tag = " 🧪(TEST)" if first["is_test"] else ""
        st.success(f"👉 当前第一个举手 / Current first hand: **{first['student_name']}** "
                   f"({first['user_id']}){tag} — 第 {first['raise_order']} 位 — {first['raised_at']}")
    else:
        st.info("目前没有人举手 / No waiting hands.")

    st.caption(f"提交答案人数 Responses: {len(responses)} | 举手人数 Raises: {len(queue)}")
    if not queue:
        st.write("—")
        return

    for q in queue[:40]:
        c1, c2, c3, c4, c5, c6, c7 = st.columns([0.5, 2.3, 0.9, 1.5, 1.2, 1.0, 1.1])
        c1.write(f"**#{q['raise_order']}**")
        tag = " 🧪TEST" if q["is_test"] else ""
        c2.write(f"{q['student_name']}{tag}\n\n`{q['user_id']}`")
        c3.write(_status_label(q["status"]).split(" ")[0])
        c4.write(q["raised_at"][11:23] if q["raised_at"] else "")
        st_key = f"q_{q['raise_id']}"
        if q["status"] == "waiting":
            if c5.button("Call 点名", key=f"call_{st_key}"):
                conn = _conn()
                try:
                    db.update_raise_status(conn, q["raise_id"], "called")
                finally:
                    conn.close()
                st.rerun()
        else:
            c5.write("—")
        if q["status"] != "awarded":
            if c6.button("Award +2", key=f"award_{st_key}"):
                conn = _conn()
                try:
                    db.update_raise_status(
                        conn, q["raise_id"], "awarded", awarded_by=staff_id,
                        points=config.OPEN_ANSWER_POINTS,
                        note=f"Open answer in class ({ex_id})")
                finally:
                    conn.close()
                st.rerun()
        else:
            c6.write(f"+{q['awarded_points']} ✓")
        if q["status"] in ("waiting", "called"):
            if c7.button("Skip 跳过", key=f"skip_{st_key}"):
                conn = _conn()
                try:
                    db.update_raise_status(conn, q["raise_id"], "skipped")
                finally:
                    conn.close()
                st.rerun()
        elif q["status"] == "awarded":
            c7.write(f"by TA")
        else:
            c7.write("")


# ---------------------------------------------------------------------------
# Staff pages
# ---------------------------------------------------------------------------
def _lecture_exercise_selector(conn, key_prefix="sel"):
    exercises = db.list_exercises(conn)
    if not exercises:
        st.warning("No exercises loaded. Run init_db.py first.")
        return None, None
    lectures = sorted({str(e["lecture"]) for e in exercises})
    lecture = st.selectbox("Lecture", lectures, key=f"{key_prefix}_lecture")
    exs = [e for e in exercises if str(e["lecture"]) == str(lecture)]
    labels = [f"{e['ex_id']} — {e['title']}" for e in exs]
    idx = st.selectbox("Exercise", range(len(exs)), format_func=lambda i: labels[i],
                       key=f"{key_prefix}_exercise") if exs else None
    if idx is None:
        return lecture, None
    return lecture, exs[idx]["ex_id"]


def _page_live_queue(staff):
    st.header("✋ Live Raise-hand Queue / 实时举手队列")
    conn = _conn()
    try:
        lecture, ex_id = _lecture_exercise_selector(conn, key_prefix="queue")
        if not ex_id:
            return
        ex = db.get_exercise(conn, ex_id)
        c1, c2, c3 = st.columns([4.2, 1.3, 1.2])
        c1.markdown(f"**Lecture {ex['lecture']} · Exercise {ex['ex_id']} — {ex['title']}**")
        is_open = bool(int(ex.get("active", 0)))
        if is_open:
            c2.success("🔓 OPEN 学生可见")
            if c3.button("🔒 Close 关闭本题", key=f"close_q_{ex_id}"):
                db.set_exercise_open(conn, ex_id, False)
                st.rerun()
        else:
            c2.warning("🔒 CLOSED 学生不可见")
            if c3.button("🔓 Open 开放本题", key=f"open_q_{ex_id}", type="primary"):
                db.set_exercise_open(conn, ex_id, True)
                st.rerun()
        open_now = bool(int(ex.get("raise_hand_open", 1)))
        c_rh, c_all = st.columns([2, 2])
        new_open = c_rh.checkbox("Raise hand OPEN 允许举手", value=open_now,
                                 key=f"rh_open_{ex_id}", disabled=not is_open)
        if is_open and new_open != open_now:
            db.set_exercise_flag(conn, ex_id, "raise_hand_open", new_open)
            st.rerun()
        if c_all.button("🔒 Close ALL exercises 关闭本讲所有题目", key=f"close_all_{lecture}"):
            db.close_all_exercises(conn, lecture)
            _flash(f"Closed all exercises for Lecture {lecture}.", "info")
            st.rerun()
    finally:
        conn.close()

    st.caption("🔓 先按 Open 开放本题（学生才能看到题目、举手、提交答案）；下课后按 Close 关闭。"
               "「Close ALL」会关闭本讲所有题目。\n"
               "自动刷新约每秒 / Auto-refresh ~1s. 学生扫码后可点 Raise hand；"
               "老师按顺序点名，确认回答后按 Award +2（口头回答加分）。")
    _queue_fragment(ex_id, staff["user_id"], staff["role"])


def _page_responses(staff):
    st.header("📝 Responses / 答题情况")
    conn = _conn()
    try:
        lecture, ex_id = _lecture_exercise_selector(conn, key_prefix="resp")
        if not ex_id:
            return
        ex = db.get_exercise(conn, ex_id)
        include_test = st.checkbox("Include testing student data 包含测试数据", value=False,
                                   key=f"incl_test_resp_{ex_id}")
        rows = db.list_responses(conn, ex_id, include_test=include_test)
        st.markdown(f"**Lecture {ex['lecture']} · Exercise {ex['ex_id']} — {ex['title']}**")
        st.caption(f"Responses: {len(rows)} | 题目类型: {ex['qtype']} | "
                   f"参与分: {ex['points_participation']} | 答对 bonus: {ex['points_correct_bonus']}")
        with st.expander("答案与评分说明 / Answer key & grading note"):
            if ex.get("correct") is not None and ex.get("qtype") not in ("text", "multi_text"):
                st.write("Correct:", ex.get("correct"))
            st.write(ex.get("grading_note") or "—")

        if rows:
            df = pd.DataFrame(rows)
            show = df[["submitted_at", "user_id", "student_name", "answer_text",
                       "is_correct", "base_points", "bonus_points", "total_points", "is_test"]]
            st.dataframe(show, hide_index=True, width="stretch")

            if ex["qtype"] in ("mcq", "multi"):
                try:
                    parsed = [json.loads(r["answer_json"]) for r in rows]
                    if ex["qtype"] == "mcq":
                        counts = pd.Series(parsed).value_counts().sort_index()
                    else:
                        flat = []
                        for p in parsed:
                            flat.extend(p if isinstance(p, list) else [str(p)])
                        counts = pd.Series(flat).value_counts().sort_index()
                    opts = ex.get("options") or []
                    out = pd.DataFrame({"option": [str(k) for k in counts.index],
                                        "label": [_option_label(opts, k) for k in counts.index],
                                        "count": counts.values})
                    out["pct"] = (out["count"] / max(1, len(rows)) * 100).round(1)
                    st.markdown("**答题分布 / Answer distribution**")
                    st.dataframe(out, hide_index=True, width="stretch")
                except Exception:
                    pass

            # manual marking for text questions (or any not-yet-correct responses)
            pending = [r for r in rows if r.get("is_correct") != 1]
            if pending:
                st.markdown("**批改 / Mark correct (+bonus) for text or open responses**")
                labels = {f"#{r['response_id']} | {r['user_id']} {r['student_name']} | {r['answer_text'][:60]}": r
                          for r in pending}
                choice = st.selectbox("选择回答 / Choose response", list(labels.keys()),
                                      key=f"mark_sel_{ex_id}")
                target = labels[choice]
                note = st.text_input("备注 Note (optional)", key=f"mark_note_{ex_id}")
                if st.button("✅ Mark correct (+1 bonus)", key=f"mark_btn_{ex_id}"):
                    db.award_response_bonus(conn, target["response_id"], staff["user_id"],
                                            points=ex.get("points_correct_bonus", config.CORRECT_BONUS),
                                            note=note or f"Marked correct by {staff['user_id']}")
                    _flash(f"已给 {target['student_name']} ({target['user_id']}) 加上答对 bonus。")
                    st.rerun()
        else:
            st.info("还没有提交 / No responses yet.")
    finally:
        conn.close()


def _page_issues(staff):
    st.header("⚠️ Issues / 学生报告")
    conn = _conn()
    try:
        include_test = st.checkbox("Include testing student issues", value=False,
                                   key="incl_test_issues")
        open_issues = db.list_issues(conn, status="open", include_test=include_test)
        all_issues = db.list_issues(conn, include_test=include_test)
        st.markdown(f"**Open issues: {len(open_issues)}**")
        if all_issues:
            st.dataframe(pd.DataFrame(all_issues)[["issue_id", "created_at", "student_name",
                                                   "user_id", "lecture", "ex_id", "category",
                                                   "message", "status", "resolution"]],
                         hide_index=True, width="stretch")
        if open_issues:
            labels = {f"#{i['issue_id']} | {i['student_name']} ({i['user_id']}) | "
                      f"Ex {i['ex_id']} | {i['category']}": i for i in open_issues}
            choice = st.selectbox("选择要处理的问题 / Select issue", list(labels.keys()),
                                  key="issue_sel")
            issue = labels[choice]
            st.info(f"**{issue['student_name']}** ({issue['user_id']}) — "
                    f"Lecture {issue['lecture']} / Ex {issue['ex_id']}\n\n"
                    f"**{issue['category']}**\n\n{issue['message']}")
            st.caption(f"Submitted at {issue['created_at']}")
            with st.form(key=f"resolve_form_{issue['issue_id']}"):
                resolution = st.text_area("处理说明 / Resolution note")
                adj = st.number_input("积分调整 / Point adjustment (+/-)", value=0, step=1,
                                      help="例如漏加 1 分填 +1；扣分填负数；0 表示不调整")
                adj_note = st.text_input("调整备注 / Adjustment note", value="")
                submitted = st.form_submit_button("✅ Resolve issue 并更新")
            if submitted:
                if not resolution.strip():
                    st.warning("请填写处理说明。")
                else:
                    try:
                        db.resolve_issue(conn, issue["issue_id"], resolution.strip(),
                                         staff["user_id"], adjust_points=int(adj),
                                         adjust_note=adj_note.strip() or resolution.strip())
                        _flash(f"Issue #{issue['issue_id']} resolved."
                               + (f" Points adjusted: {int(adj):+d}." if int(adj) else ""))
                        st.rerun()
                    except Exception as exc:
                        st.error(str(exc))
        else:
            st.success("No open issues. 🎉")
    finally:
        conn.close()


def _page_manual_award(staff):
    st.header("🎁 Manual Award / 补分")
    conn = _conn()
    try:
        students = db.list_students(conn, include_test=True)
        options = {f"{s['user_id']} — {s['name']}" + (" 🧪TEST" if s["is_test"] else ""): s
                   for s in students}
        if not options:
            st.warning("No students in the database. Import students first.")
            return
        with st.form("manual_award_form"):
            sel = st.selectbox("学生 Student", list(options.keys()))
            c1, c2, c3 = st.columns(3)
            lecture = c1.text_input("Lecture", value=config.DEFAULT_LECTURE)
            ex_id = c2.text_input("Exercise ID (optional)", value="")
            points = c3.number_input("Points 分数", value=config.OPEN_ANSWER_POINTS,
                                     step=1, help="正数加分，负数扣分")
            reason = st.selectbox("原因 Reason",
                                  ["open_answer", "class_participation", "issue_adjustment",
                                   "adjustment", "other"])
            note = st.text_area("备注 Note")
            submitted = st.form_submit_button("➕ Award points 给分")
        if submitted:
            if not note.strip():
                st.warning("Please add a note / 请填写备注。")
            else:
                stu = options[sel]
                try:
                    db.grant_points(conn, stu["user_id"], int(points), reason,
                                    ex_id=ex_id.strip() or None,
                                    lecture=lecture.strip() or None,
                                    note=note.strip(), awarded_by=staff["user_id"])
                    _flash(f"已给 {stu['name']} ({stu['user_id']}) {int(points):+d} 分 ({reason})。")
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))
        st.markdown("**最近人工给分 / Recent manual point events**")
        events = db.get_point_events(conn, include_test=True)
        ev = [e for e in events if e.get("awarded_by")]
        if ev:
            st.dataframe(pd.DataFrame(ev)[["created_at", "student_name", "user_id", "points",
                                           "reason", "ex_id", "note", "awarded_by"]].head(30),
                         hide_index=True, width="stretch")
        else:
            st.caption("No manual awards yet.")
    finally:
        conn.close()


def _page_points(staff):
    st.header("🏆 Points & Leaderboard / 积分榜")
    conn = _conn()
    try:
        exercises = db.list_exercises(conn)
        lectures = ["All"] + sorted({str(e["lecture"]) for e in exercises})
        c1, c2 = st.columns([1, 1])
        lecture = c1.selectbox("Lecture filter", lectures, key="points_lecture")
        include_test = c2.checkbox("Include testing student 包含测试账号", value=False,
                                   key="points_incl_test")
        rows = db.points_summary(conn, lecture=None if lecture == "All" else lecture,
                                 include_test=include_test)
        if not rows:
            st.info("No student records yet.")
            return
        df = pd.DataFrame(rows)
        n_ex = len([e for e in exercises if lecture == "All" or str(e["lecture"]) == str(lecture)])
        df["participation %"] = (df["n_responses"] / max(1, n_ex) * 100).round(1)
        df = df.rename(columns={
            "user_id": "Student ID", "name": "Name", "total_points": "Total",
            "submit_points": "Submit (+1)", "correct_bonus_points": "Correct bonus",
            "open_answer_points": "Open answer (+2)", "other_points": "Other/Adjust",
            "n_responses": "Answered", "n_correct": "Correct", "is_test": "Test"})
        cols = ["Student ID", "Name", "Total", "Submit (+1)", "Correct bonus",
                "Open answer (+2)", "Other/Adjust", "Answered", "Correct",
                "participation %", "Test"]
        st.dataframe(df[cols], hide_index=True, width="stretch")
        if len(df):
            chart = df[~df["Test"].astype(bool)].set_index("Name")[["Total"]]
            if len(chart):
                st.bar_chart(chart)
        st.caption(f"Total exercises in filter: {n_ex} | "
                   "Total = Submit (+1) + Correct bonus (+1) + Open answer (+2) + Other/Adjust.")
    finally:
        conn.close()


def _page_export(staff):
    st.header("📤 Export / 导出")
    conn = _conn()
    try:
        include_test = st.checkbox("Include testing student data 包含测试数据", value=False,
                                   key="export_incl_test")
        res = db.responses_all(conn, include_test=include_test)
        ev = db.get_point_events(conn, include_test=include_test)
        hr = db.hand_raises_all(conn, include_test=include_test)
        iss = db.list_issues(conn, include_test=include_test)
        ps = db.points_summary(conn, include_test=include_test)
        sheets = {
            "Responses": pd.DataFrame(res),
            "PointEvents": pd.DataFrame(ev),
            "HandRaises": pd.DataFrame(hr),
            "Issues": pd.DataFrame(iss),
            "PointsSummary": pd.DataFrame(ps),
        }
        bio = BytesIO()
        with pd.ExcelWriter(bio, engine="openpyxl") as writer:
            for name, df in sheets.items():
                (df if len(df) else pd.DataFrame({"note": ["empty"]})).to_excel(
                    writer, sheet_name=name[:31], index=False)
        st.download_button(
            "⬇️ Download Excel (all sheets)",
            data=bio.getvalue(),
            file_name="AF5353_inclass_quiz_export.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            type="primary",
        )
        for name, df in sheets.items():
            if len(df):
                st.download_button(f"⬇️ {name}.csv", data=df.to_csv(index=False).encode("utf-8-sig"),
                                   file_name=f"AF5353_{name}.csv", mime="text/csv",
                                   key=f"csv_{name}")
        st.markdown("**Preview: PointsSummary**")
        st.dataframe(pd.DataFrame(ps), hide_index=True, width="stretch")
    finally:
        conn.close()


def _page_manage(staff):
    st.header("⚙️ Manage / 管理")
    conn = _conn()
    try:
        st.subheader("Exercises / 题目")
        exercises = db.list_exercises(conn)
        rows = [{"ex_id": e["ex_id"], "lecture": e["lecture"], "order_no": e["order_no"],
                 "title": e["title"], "qtype": e["qtype"],
                 "active": bool(int(e["active"])),
                 "raise_hand_open": bool(int(e["raise_hand_open"]))}
                for e in exercises]
        if rows:
            edited = st.data_editor(
                pd.DataFrame(rows), hide_index=True, width="stretch",
                disabled=["ex_id", "lecture", "order_no", "title", "qtype"],
                column_config={
                    "active": st.column_config.CheckboxColumn("Active (OPEN for students)"),
                    "raise_hand_open": st.column_config.CheckboxColumn("Raise hand open"),
                },
                key="ex_editor")
            if st.button("💾 Save exercise settings"):
                for _, r in edited.iterrows():
                    orig = next(e for e in exercises if e["ex_id"] == r["ex_id"])
                    if bool(r["active"]) != bool(int(orig["active"])):
                        db.set_exercise_flag(conn, r["ex_id"], "active", bool(r["active"]))
                    if bool(r["raise_hand_open"]) != bool(int(orig["raise_hand_open"])):
                        db.set_exercise_flag(conn, r["ex_id"], "raise_hand_open",
                                             bool(r["raise_hand_open"]))
                _flash("Exercise settings saved.")
                st.rerun()
        if st.button("🔄 Load new exercises from data/exercises.json"):
            exs, _ = db.load_exercises_json()
            a, u = db.upsert_exercises(conn, exs, overwrite=False)
            _flash(f"Exercises synced: {a} added (existing kept).")
            st.rerun()

        st.divider()
        st.subheader("Students / 学生名单")
        st.caption("CSV columns: student_id, name, email (optional)")
        up = st.file_uploader("Upload students CSV", type=["csv"])
        if up is not None:
            try:
                imp = pd.read_csv(up, dtype=str).fillna("")
                rows_imp = []
                for _, r in imp.iterrows():
                    sid = str(r.get("student_id") or r.get("id") or "").strip()
                    nm = str(r.get("name") or "").strip()
                    em = str(r.get("email") or "").strip() or None
                    if sid and nm:
                        rows_imp.append({"student_id": sid, "name": nm, "email": em})
                if st.button(f"Import {len(rows_imp)} students"):
                    a, u = db.upsert_students(conn, rows_imp)
                    _flash(f"Students imported: {a} added, {u} updated.")
                    st.rerun()
            except Exception as exc:
                st.error(f"CSV error: {exc}")
        students = db.list_students(conn, include_test=True)
        if students:
            st.dataframe(pd.DataFrame(students), hide_index=True, width="stretch")

        st.divider()
        st.subheader("Testing student / 测试账号")
        st.write("Account: **TEST001** — name **Testing Student** (role `test_student`). "
                 "All data is flagged is_test=1 and excluded from official summaries/exports.")
        if st.button("🧹 Clear all TEST student data (responses, raises, points, issues)"):
            db.clear_test_data(conn)
            _flash("All test data cleared.", "info")
            st.rerun()
    finally:
        conn.close()


def _staff_view(user):
    st.sidebar.markdown(f"**👤 {user['name']}**  \n`{user['user_id']}` — {user['role']}")
    if st.sidebar.button("Logout / 退出"):
        st.session_state.user = None
        st.rerun()
    pages = ["✋ Live Queue", "📝 Responses", "⚠️ Issues", "🎁 Manual Award",
             "🏆 Points & Leaderboard", "📤 Export"]
    if user["role"] == "instructor":
        pages.append("⚙️ Manage")
    page = st.sidebar.radio("Navigation", pages)
    if page == "✋ Live Queue":
        _page_live_queue(user)
    elif page == "📝 Responses":
        _page_responses(user)
    elif page == "⚠️ Issues":
        _page_issues(user)
    elif page == "🎁 Manual Award":
        _page_manual_award(user)
    elif page == "🏆 Points & Leaderboard":
        _page_points(user)
    elif page == "📤 Export":
        _page_export(user)
    elif page == "⚙️ Manage":
        _page_manage(user)


# ---------------------------------------------------------------------------
# Login page / router
# ---------------------------------------------------------------------------
def _login_page(lecture, ex_param):
    st.title("✋ AF5353 In-Class Quiz")
    st.caption("课堂互动答题 · 举手抢答 · 积分与金币瓶 / In-class quiz, raise-hand queue & points")
    if ex_param:
        st.info(f"扫码进入 / QR target: Lecture {lecture} · Exercise {ex_param} — 请先登录。")
    else:
        st.info(f"Lecture {lecture} — 请先登录 / Please sign in.")

    tab_student, tab_staff = st.tabs(["👩‍🎓 学生 Student", "👨‍🏫 教师 / 助教 Instructor & TA"])
    with tab_student:
        with st.form("student_login_form"):
            sid = st.text_input("学号 Student ID", key="login_sid")
            name = st.text_input("姓名 Name (as in class roster)", key="login_name")
            ok = st.form_submit_button("登录 / Sign in", type="primary")
        if ok:
            conn = _conn()
            try:
                u = db.student_login(conn, sid.strip(), name.strip())
            finally:
                conn.close()
            if u:
                st.session_state.user = {"user_id": u["user_id"], "name": u["name"],
                                         "role": u["role"], "is_test": int(u["is_test"] or 0)}
                st.rerun()
            else:
                st.error("学号或姓名不匹配（或未在名单中）。请检查或联系老师/TA。")
        with st.expander("🧪 Testing student account / 测试账号"):
            st.write("Student ID: **TEST001** — Name: **Testing Student**")
            st.caption("登录后所有操作会标记为测试数据，不计入正式积分与导出。")
    with tab_staff:
        with st.form("staff_login_form"):
            uid = st.text_input("Staff ID", key="login_staff_id")
            pw = st.text_input("Password", type="password", key="login_staff_pw")
            ok2 = st.form_submit_button("登录 / Sign in")
        if ok2:
            conn = _conn()
            try:
                u = db.staff_login(conn, uid.strip(), pw)
            finally:
                conn.close()
            if u:
                st.session_state.user = {"user_id": u["user_id"], "name": u["name"],
                                         "role": u["role"], "is_test": 0}
                st.rerun()
            else:
                st.error("Staff ID / password incorrect.")
        with st.expander("Default accounts / 默认账号"):
            st.write(f"Instructor: **{config.DEFAULT_INSTRUCTOR_ID}** / `{config.DEFAULT_STAFF_PASSWORD}`  \n"
                     f"TAs: **{', '.join(config.DEFAULT_TA_IDS)}** / `{config.DEFAULT_STAFF_PASSWORD}`  \n"
                     "请在上线前修改默认密码（数据库 users.password_hash）。")


def main():
    lecture = str(_qp_value("lecture", config.DEFAULT_LECTURE))
    ex_param = _qp_value("ex", None)
    if "user" not in st.session_state:
        st.session_state.user = None

    user = st.session_state.user
    if not user:
        _login_page(lecture, ex_param)
        _show_flash()
        return

    # logged in
    if user["role"] in ("instructor", "ta"):
        _staff_view(user)
        return

    # student / test_student
    st.sidebar.markdown(f"**👤 {user['name']}**  \n`{user['user_id']}` — "
                        f"{'🧪 test_student' if user['role'] == 'test_student' else 'student'}")
    if st.sidebar.button("Logout / 退出"):
        st.session_state.user = None
        st.rerun()
    if user["role"] == "test_student":
        st.sidebar.warning("🧪 Testing student — data flagged as TEST")
    st.sidebar.markdown("---")
    st.sidebar.caption("扫码/打开 `/` 可看题目列表；`/?lecture=1&ex=1.1` 直达题目。")

    if ex_param:
        _render_exercise(user, str(ex_param))
    else:
        _render_student_home(user, lecture)
    st.divider()
    _render_student_points(user)


if __name__ == "__main__":
    main()
