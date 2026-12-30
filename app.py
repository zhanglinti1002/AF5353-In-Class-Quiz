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

import base64
import hashlib
import hmac
import io
import json
import sys
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from PIL import Image, ImageOps

_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import config
import db
from scripts.coin_bottle import coin_bottle_svg
from review_pdf import build_review_pdf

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

COOKIE_NAME = "af5353_quiz_student"
COOKIE_MAX_AGE_DAYS = 60

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except Exception:
    pass

MAX_PHOTOS_PER_ANSWER = 3
MAX_PHOTO_SIDE = 1600


def _prepare_photo(uploaded_file):
    """Resize/convert an uploaded image to JPEG and return a payload dict for DB storage."""
    raw = uploaded_file.getvalue()
    if len(raw) > 20 * 1024 * 1024:
        raise ValueError("Image too large (max 20 MB)")
    img = Image.open(io.BytesIO(raw))
    img = ImageOps.exif_transpose(img)
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    img.thumbnail((MAX_PHOTO_SIDE, MAX_PHOTO_SIDE))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=82, optimize=True)
    data = buf.getvalue()
    base = Path(getattr(uploaded_file, "name", "photo")).stem or "photo"
    return {"filename": f"{base}.jpg", "mime": "image/jpeg",
            "size_bytes": len(data),
            "data_b64": base64.b64encode(data).decode("ascii")}


def _show_photos(photos, width=260):
    for p in photos:
        try:
            raw = base64.b64decode(p["data_b64"])
            st.image(io.BytesIO(raw), caption=p.get("filename") or "photo", width=width)
        except Exception:
            st.caption("(could not display photo)")


# ---------------------------------------------------------------------------
# Cookie "remember me" for students (survives scanning a new QR / new tab)
# ---------------------------------------------------------------------------
def _cookie_secret():
    try:
        return st.secrets.get("COOKIE_SECRET", "af5353-quiz-cookie-secret-v1")
    except Exception:
        return "af5353-quiz-cookie-secret-v1"


def _make_login_cookie(user):
    payload = base64.urlsafe_b64encode(json.dumps(
        {"u": user["user_id"], "n": user["name"]}).encode("utf-8")).decode("ascii").rstrip("=")
    sig = hmac.new(_cookie_secret().encode("utf-8"), payload.encode("ascii"),
                   hashlib.sha256).hexdigest()[:32]
    return payload + "." + sig


def _verify_login_cookie(token):
    try:
        payload, sig = str(token).rsplit(".", 1)
        expect = hmac.new(_cookie_secret().encode("utf-8"), payload.encode("ascii"),
                          hashlib.sha256).hexdigest()[:32]
        if not hmac.compare_digest(sig, expect):
            return None
        pad = "=" * (-len(payload) % 4)
        data = json.loads(base64.urlsafe_b64decode(payload + pad).decode("utf-8"))
        if data.get("u") and data.get("n"):
            return data
    except Exception:
        pass
    return None


def _get_cookie_manager():
    try:
        from extra_streamlit_components import CookieManager
        return CookieManager(key="af5353_cookie_mgr")
    except Exception:
        return None


def _read_cookie_login(cm):
    if cm is None:
        return None
    try:
        cookies = cm.get_all() or {}
    except Exception:
        return None
    token = cookies.get(COOKIE_NAME)
    if not token:
        return None
    return _verify_login_cookie(token)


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


def _render_question_block(ex, expanded=True, title="📄 Question (shown to students)"):
    with st.expander(title, expanded=expanded):
        st.markdown(f"**{ex.get('question', '')}**")
        items = ex.get("items") or []
        if items and ex.get("qtype") in ("tf_multi", "matching", "multi_text"):
            for it in items:
                st.markdown(f"- {it}")
        opts = ex.get("options") or []
        if opts and ex.get("qtype") in ("mcq", "multi", "matching", "dropdown"):
            for o in opts:
                st.markdown(f"- **{o.get('key')}.** {o.get('text')}")


def _status_label(status):
    return {
        "waiting": "Waiting for teacher (waiting)",
        "called": "Called by teacher (called)",
        "awarded": "Awarded for open answer (awarded)",
        "skipped": "Skipped (skipped)",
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
        choice = st.radio("Choose one:", labels, index=None,
                          key=f"ans_mcq_{ex_id}_{user_id}")
        return (mapping.get(choice) if choice else None), choice is not None

    if qtype == "dropdown":
        _, labels, mapping = _option_map(options)
        choice = st.selectbox("Choose one from the drop-down menu:", [""] + labels,
                              index=0, key=f"ans_dd_{ex_id}_{user_id}")
        return (mapping.get(choice) if choice else None), bool(choice)

    if qtype == "multi":
        _, labels, mapping = _option_map(options)
        chosen = st.multiselect("Select all that apply:",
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
        text = st.text_area("Your answer:", key=f"ans_text_{ex_id}_{user_id}")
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

    text = st.text_area("Your answer:", key=f"ans_generic_{ex_id}_{user_id}")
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

    st.markdown("### 🪙 My points")
    c1, c2 = st.columns([1.05, 1.0])
    with c1:
        st.metric("Total points", total)
        if row:
            bd = pd.DataFrame([
                {"Source": "QR submission", "Points": row["submit_points"]},
                {"Source": "Correct bonus", "Points": row["correct_bonus_points"]},
                {"Source": "Open answer", "Points": row["open_answer_points"]},
                {"Source": "Other / adjustment", "Points": row["other_points"]},
            ])
            st.dataframe(bd, hide_index=True, width="stretch")
            st.caption(f"Answered: {row['n_responses']} | Correct: {row['n_correct']}")
        if events:
            ev_df = pd.DataFrame(events)[["created_at", "ex_id", "points", "reason", "note", "awarded_by"]]
            with st.expander("Point history"):
                st.dataframe(ev_df, hide_index=True, width="stretch")
    with c2:
        st.caption("Each $1 coin = 1 point")
        components.html(coin_bottle_svg(total, title="My Coin Bottle"),
                        height=525, scrolling=False)


def _render_exercise(user, ex_id):
    conn = _conn()
    try:
        ex = db.get_exercise(conn, ex_id)
        if not ex:
            st.error(f"Exercise {ex_id} not found.")
            return
        is_test = int(user.get("is_test") or 0)
        if is_test:
            st.warning("🧪 TESTING STUDENT — your data is flagged as TEST and excluded from "
                       "official statistics.")
        st.markdown(f"### Lecture {ex['lecture']} · Exercise {ex['ex_id']}")

        # ---- Teacher release gate: question hidden until teacher opens it ----
        if not int(ex.get("active", 0)):
            st.warning("🔒 This question is not open right now.")
            st.info("Scan the question QR code shown by your teacher in class. The teacher "
                    "must open this question first; then you can view it, raise your hand, "
                    "and submit your answer.")
            resp0 = db.get_response(conn, ex_id, user["user_id"])
            if resp0:
                st.caption(f"You previously submitted this question (score {resp0['total_points']} points).")
            if st.button("← Back to home", key=f"back_locked_{ex_id}"):
                _go_to_exercise(ex.get("lecture", config.DEFAULT_LECTURE), None)
            return

        if st.button("← Back to home", key=f"back_{ex_id}"):
            _go_to_exercise(ex.get("lecture", config.DEFAULT_LECTURE), None)
        st.markdown(f"#### {ex['title']}")
        st.markdown(f"**{ex['question']}**")
        _show_flash()

        # ---------------- Raise hand ----------------
        st.markdown("#### ✋ Raise hand")
        hr = db.get_hand_raise(conn, ex_id, user["user_id"])
        if hr:
            msg = (f"You raised your hand: **#{hr['raise_order']}** ({hr['raised_at']}) — "
                   f"{_status_label(hr['status'])}")
            if hr["status"] == "waiting":
                st.success(msg + ". Please wait for the teacher/TA to call on you.")
            elif hr["status"] == "awarded":
                st.success(msg + f" — awarded {hr['awarded_points']} points.")
            else:
                st.info(msg)
        elif int(ex.get("raise_hand_open", 1)):
            if st.button("✋ Raise hand", key=f"raise_{ex_id}_{user['user_id']}",
                         type="primary"):
                try:
                    db.raise_hand(conn, ex_id, user)
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))
        else:
            st.info("Raise-hand is closed by the teacher for this question.")

        # ---------------- Answer form (resubmission allowed while open) ----------------
        st.markdown("#### ✍️ Submit answer")
        st.caption("Scoring: submit +1 point; correct answer +1 bonus (2 points total); "
                   "answering openly in class may earn an additional +2 points from the teacher/TA. "
                   "You can submit again while the question is open — the new answer replaces the previous one.")
        resp = db.get_response(conn, ex_id, user["user_id"])
        existing_photos = db.get_response_photos(conn, ex_id, user["user_id"])
        if resp:
            correct_txt = ("✅ Correct" if resp["is_correct"] == 1
                           else "❌ Incorrect" if resp["is_correct"] == 0
                           else "⏳ Pending teacher/TA review")
            st.info(f"You submitted ({resp['submitted_at']}):\n\n**{resp['answer_text']}**\n\n"
                    f"Result: {correct_txt}\n\n"
                    f"Points: participation {resp['base_points']} + bonus {resp['bonus_points']} "
                    f"= **{resp['total_points']} points**")
            if existing_photos:
                st.caption("Attached photo(s):")
                _show_photos(existing_photos, width=220)
            if (resp.get("notes") or "").strip():
                st.markdown(f"**My notes:** {resp['notes']}")
            if resp["is_correct"] is None:
                st.caption("Text/open question: the teacher or TA may add a +1 correct bonus after review.")
            st.caption("To change your answer, fill in the form below and press "
                       "**Update answer** — it will overwrite your previous answer and recalculate points.")

        answer, valid = _render_answer_widgets(ex, user["user_id"])
        notes_val = st.text_area(
            "Optional notes (not graded)",
            value=(resp.get("notes") or "") if resp else "",
            key=f"notes_{ex_id}_{user['user_id']}",
            help="Take notes from the class discussion / your own explanation. Notes are saved "
                 "with your answer and shown in your review and PDF, but are not graded.")
        st.markdown("**📷 Photo of your answer / working (optional)**")
        st.caption("Upload up to 3 photos (e.g. handwritten working). If you upload new photos and "
                   "submit again, they replace the previous photos; if you don't upload new photos, "
                   "your existing photos stay attached.")
        uploaded_photos = st.file_uploader(
            "Upload photo(s) of your answer / working",
            type=["png", "jpg", "jpeg", "webp", "heic", "heif", "bmp"],
            accept_multiple_files=True,
            key=f"photos_{ex_id}_{user['user_id']}")
        photo_payload = []
        if uploaded_photos:
            if len(uploaded_photos) > MAX_PHOTOS_PER_ANSWER:
                st.warning(f"Only the first {MAX_PHOTOS_PER_ANSWER} photos will be saved.")
            for f in uploaded_photos[:MAX_PHOTOS_PER_ANSWER]:
                try:
                    photo_payload.append(_prepare_photo(f))
                except Exception as exc:
                    st.warning(f"Could not read photo {getattr(f, 'name', '')}: {exc}")
        submit_label = "Update answer (replace previous)" if resp else "Submit answer"
        if st.button(submit_label, key=f"submit_{ex_id}_{user['user_id']}", type="primary"):
            photo_only_ok = bool(photo_payload) and ex["qtype"] in ("text", "multi_text")
            if not valid and not photo_only_ok:
                st.warning("Please answer all parts (or upload a photo for an open question) before submitting.")
            else:
                try:
                    if not valid:
                        answer = ""
                    res = db.submit_response(conn, ex_id, user, answer,
                                             photos=photo_payload or None,
                                             notes=notes_val)
                    prefix = "✅ Answer updated (previous answer replaced): " if res.get("updated") else "✅ Submitted: "
                    msg = prefix + f"participation +{res['base_points']} point(s)"
                    if res["is_correct"] is True:
                        msg += f", correct +{res['bonus_points']} bonus, total {res['total_points']} points"
                    elif res["is_correct"] is None:
                        msg += f", total {res['total_points']} points (awaiting teacher/TA review for correct bonus)"
                    else:
                        msg += f" — incorrect answer, {res['total_points']} point(s) for this question"
                    if res.get("n_photos"):
                        msg += f"; {res['n_photos']} photo(s) saved"
                    elif existing_photos:
                        msg += f"; {len(existing_photos)} existing photo(s) kept"
                    _flash(msg, "success")
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))

        # ---------------- Report issue ----------------
        with st.expander("⚠️ Report an issue to TA"):
            category = st.selectbox(
                "Issue type:",
                ["Question/option error", "Submission problem",
                 "Missing/wrong points", "Other"],
                key=f"iss_cat_{ex_id}_{user['user_id']}")
            message = st.text_area("Details:", key=f"iss_msg_{ex_id}_{user['user_id']}")
            if st.button("Send to TA", key=f"iss_btn_{ex_id}_{user['user_id']}"):
                if not message.strip():
                    st.warning("Please write details.")
                else:
                    db.create_issue(conn, user, category, message.strip(), ex_id=ex_id)
                    st.success("Sent to TA. The TA will review it soon.")
            mine = [i for i in db.list_issues(conn, include_test=True)
                    if i["user_id"] == user["user_id"]]
            if mine:
                st.caption("My issues:")
                st.dataframe(pd.DataFrame(mine)[["created_at", "ex_id", "category", "status", "resolution"]],
                             hide_index=True, width="stretch")
    finally:
        conn.close()


def _render_student_review(user):
    conn = _conn()
    try:
        rows = db.get_student_responses(conn, user["user_id"])
        st.markdown("### 📚 My answers & review")
        if not rows:
            st.info("You have not submitted any answers yet. Submitted answers (with photos) "
                    "will appear here and can be reviewed at any time.")
            return
        st.caption("Review any question you have submitted — question, your answer, points and "
                   "uploaded photos — even after the teacher has closed the question.")

        ex_lookup = {}
        photos_lookup = {}
        items = []
        for r in rows:
            ex = db.get_exercise(conn, r["ex_id"])
            photos = db.get_response_photos(conn, r["ex_id"], user["user_id"])
            ex_lookup[r["ex_id"]] = ex
            photos_lookup[(r["ex_id"], user["user_id"])] = photos
            items.append((r, ex, photos))

        total_points = db.get_total_points(conn, user["user_id"])
        try:
            pdf_bytes = build_review_pdf(user, rows, ex_lookup, photos_lookup, total_points)
            st.download_button(
                "📄 Download my Q&A review — ALL lectures (PDF, questions + answers + notes + photos)",
                data=pdf_bytes,
                file_name=f"AF5353_quiz_review_{user['user_id']}_all.pdf",
                mime="application/pdf",
                key=f"dl_review_pdf_{user['user_id']}")
        except Exception as exc:
            st.warning(f"Could not build review PDF: {exc}")

        lectures = sorted({str(r.get("lecture", "")) for r in rows if r.get("lecture") is not None})
        if lectures:
            st.markdown("**📄 Download PDF for a specific lecture:**")
            cols = st.columns(min(4, len(lectures)))
            for i, lec in enumerate(lectures):
                lec_rows = [r for r in rows if str(r.get("lecture")) == str(lec)]
                try:
                    tp = db.get_total_points(conn, user["user_id"], lecture=lec)
                    pdf_lec = build_review_pdf(user, lec_rows, ex_lookup, photos_lookup, tp,
                                               lecture=lec)
                    cols[i % len(cols)].download_button(
                        f"📄 Lecture {lec} PDF",
                        data=pdf_lec,
                        file_name=f"AF5353_quiz_review_{user['user_id']}_L{lec}.pdf",
                        mime="application/pdf",
                        key=f"dl_review_pdf_{user['user_id']}_{lec}")
                except Exception as exc:
                    cols[i % len(cols)].warning(f"Could not build Lecture {lec} PDF: {exc}")

        for r, ex, photos in items:
            result_txt = ("✅ Correct" if r.get("is_correct") == 1
                          else "❌ Incorrect" if r.get("is_correct") == 0
                          else "⏳ Pending / open question")
            label = (f"Lecture {r.get('lecture', '')} · Exercise {r['ex_id']} — {r.get('title', '')} "
                     f"| {r.get('total_points', 0)} pts | {str(r.get('submitted_at', ''))[:16]}")
            with st.expander(label):
                if ex:
                    st.markdown(f"**Question:** {ex.get('question', '')}")
                    if ex.get("items") and ex.get("qtype") in ("tf_multi", "matching", "multi_text"):
                        for it in ex["items"]:
                            st.markdown(f"- {it}")
                    if ex.get("options") and ex.get("qtype") in ("mcq", "multi", "matching", "dropdown"):
                        st.markdown("Options:")
                        for o in ex["options"]:
                            st.markdown(f"  - {o.get('key')}. {o.get('text')}")
                st.markdown(f"**Your answer:** {r.get('answer_text') or '(no text answer)'}")
                if (r.get("notes") or "").strip():
                    st.markdown(f"**My notes:** {r['notes']}")
                st.markdown(f"**Result:** {result_txt} | **Points:** {r.get('total_points', 0)} "
                            f"(participation {r.get('base_points', 0)} + bonus {r.get('bonus_points', 0)})")
                if photos:
                    st.caption("Your uploaded photo(s):")
                    _show_photos(photos, width=240)
    finally:
        conn.close()


def _render_student_home(user, lecture):
    tab_answer, tab_review, tab_points = st.tabs(
        ["📷 Answer questions (scan QR)", "📚 My answers & review",
         "🪙 My points & coin bottle"])
    with tab_answer:
        st.markdown(f"### Lecture {lecture}")
        st.info("📱 Scan the **question QR code** shown by your teacher in class.\n\n"
                "Questions can only be viewed and answered while the teacher has opened them in class; "
                "after the teacher closes a question, the link stops working.")
    with tab_review:
        _render_student_review(user)
    with tab_points:
        _render_student_points(user)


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
        st.success(f"👉 Current first hand: **{first['student_name']}** "
                   f"({first['user_id']}){tag} — raise #{first['raise_order']} — {first['raised_at']}")
    else:
        st.info("No waiting hands.")

    st.caption(f"Responses: {len(responses)} | Raises: {len(queue)}")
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
            if c5.button("Call", key=f"call_{st_key}"):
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
            if c7.button("Skip", key=f"skip_{st_key}"):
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
    st.header("✋ Live Raise-hand Queue")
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
            c2.success("🔓 OPEN — visible to students")
            if c3.button("🔒 Close question", key=f"close_q_{ex_id}"):
                db.set_exercise_open(conn, ex_id, False)
                st.rerun()
        else:
            c2.warning("🔒 CLOSED — hidden from students")
            if c3.button("🔓 Open question", key=f"open_q_{ex_id}", type="primary"):
                db.set_exercise_open(conn, ex_id, True)
                st.rerun()
        open_now = bool(int(ex.get("raise_hand_open", 1)))
        c_rh, c_all = st.columns([2, 2])
        new_open = c_rh.checkbox("Raise hand OPEN", value=open_now,
                                 key=f"rh_open_{ex_id}", disabled=not is_open)
        if is_open and new_open != open_now:
            db.set_exercise_flag(conn, ex_id, "raise_hand_open", new_open)
            st.rerun()
        if c_all.button("🔒 Close ALL exercises (this lecture)", key=f"close_all_{lecture}"):
            db.close_all_exercises(conn, lecture)
            _flash(f"Closed all exercises for Lecture {lecture}.", "info")
            st.rerun()
        _render_question_block(ex, expanded=True)
    finally:
        conn.close()

    st.caption("Step 1: click Open question so students can see the question, raise hand and submit answers; click Close question when done."
               "Close ALL closes every exercise in this lecture.\n"
               "Auto-refresh ~1s. After scanning, students tap Raise hand; "
               "the teacher calls students in queue order and presses Award +2 after a good open answer.")
    with st.expander("🧪 Testing student data"):
        st.write("Remove ALL data of the testing student (TEST001) — responses, hand raises, points and issues — in one click.")
        if st.button("🧹 Clear all TEST student data", key=f"clear_test_queue_{lecture}"):
            conn2 = _conn()
            try:
                db.clear_test_data(conn2)
            finally:
                conn2.close()
            _flash("All TEST student data cleared.", "info")
            st.rerun()
    _queue_fragment(ex_id, staff["user_id"], staff["role"])


def _page_responses(staff):
    st.header("📝 Responses")
    conn = _conn()
    try:
        lecture, ex_id = _lecture_exercise_selector(conn, key_prefix="resp")
        if not ex_id:
            return
        ex = db.get_exercise(conn, ex_id)
        include_test = st.checkbox("Include testing student data", value=False,
                                   key=f"incl_test_resp_{ex_id}")
        rows = db.list_responses(conn, ex_id, include_test=include_test)
        st.markdown(f"**Lecture {ex['lecture']} · Exercise {ex['ex_id']} — {ex['title']}**")
        st.caption(f"Responses: {len(rows)} | Question type: {ex['qtype']} | "
                   f"Participation: {ex['points_participation']} | Correct bonus: {ex['points_correct_bonus']}")
        _render_question_block(ex, expanded=True)
        with st.expander("Answer key & grading note"):
            if ex.get("correct") is not None and ex.get("qtype") not in ("text", "multi_text"):
                st.write("Correct:", ex.get("correct"))
            st.write(ex.get("grading_note") or "—")

        if rows:
            df = pd.DataFrame(rows)
            cols = ["submitted_at", "user_id", "student_name", "answer_text", "notes",
                    "is_correct", "base_points", "bonus_points", "total_points", "is_test"]
            if "photo_count" in df.columns:
                cols.insert(-1, "photo_count")
            show = df[cols]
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
                    st.markdown("**Answer distribution**")
                    st.dataframe(out, hide_index=True, width="stretch")
                except Exception:
                    pass

            # manual marking for text questions (or any not-yet-correct responses)
            pending = [r for r in rows if r.get("is_correct") != 1]
            if pending:
                st.markdown("**Mark correct (+bonus) for text or open responses**")
                labels = {f"#{r['response_id']} | {r['user_id']} {r['student_name']} | {r['answer_text'][:60]}": r
                          for r in pending}
                choice = st.selectbox("Choose response", list(labels.keys()),
                                      key=f"mark_sel_{ex_id}")
                target = labels[choice]
                t_photos = db.get_response_photos(conn, target["ex_id"], target["user_id"])
                if t_photos:
                    st.caption("Student-uploaded photo(s):")
                    _show_photos(t_photos, width=280)
                note = st.text_input("Note (optional)", key=f"mark_note_{ex_id}")
                if st.button("✅ Mark correct (+1 bonus)", key=f"mark_btn_{ex_id}"):
                    db.award_response_bonus(conn, target["response_id"], staff["user_id"],
                                            points=ex.get("points_correct_bonus", config.CORRECT_BONUS),
                                            note=note or f"Marked correct by {staff['user_id']}")
                    _flash(f"Added correct bonus to {target['student_name']} ({target['user_id']}).")
                    st.rerun()
            photo_rows = [r for r in rows if int(r.get("photo_count") or 0) > 0]
            if photo_rows:
                st.markdown("**🖼 Student-uploaded photos**")
                plabels = {f"{r['user_id']} {r['student_name']} — {r['ex_id']} "
                           f"({int(r.get('photo_count') or 0)} photo(s))": r for r in photo_rows}
                pchoice = st.selectbox("Choose student response to view photos",
                                       list(plabels.keys()), key=f"photo_sel_{ex_id}")
                pr = plabels[pchoice]
                _show_photos(db.get_response_photos(conn, pr["ex_id"], pr["user_id"]), width=280)
        else:
            st.info("No responses yet.")
    finally:
        conn.close()


def _page_issues(staff):
    st.header("⚠️ Issues")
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
            choice = st.selectbox("Select issue", list(labels.keys()),
                                  key="issue_sel")
            issue = labels[choice]
            st.info(f"**{issue['student_name']}** ({issue['user_id']}) — "
                    f"Lecture {issue['lecture']} / Ex {issue['ex_id']}\n\n"
                    f"**{issue['category']}**\n\n{issue['message']}")
            st.caption(f"Submitted at {issue['created_at']}")
            with st.form(key=f"resolve_form_{issue['issue_id']}"):
                resolution = st.text_area("Resolution note")
                adj = st.number_input("Point adjustment (+/-)", value=0, step=1,
                                      help="e.g. +1 for a missing point; negative to deduct; 0 = no adjustment")
                adj_note = st.text_input("Adjustment note", value="")
                submitted = st.form_submit_button("✅ Resolve issue & update")
            if submitted:
                if not resolution.strip():
                    st.warning("Please write a resolution note.")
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
    st.header("🎁 Manual Award")
    conn = _conn()
    try:
        students = db.list_students(conn, include_test=True)
        options = {f"{s['user_id']} — {s['name']}" + (" 🧪TEST" if s["is_test"] else ""): s
                   for s in students}
        if not options:
            st.warning("No students in the database. Import students first.")
            return
        with st.form("manual_award_form"):
            sel = st.selectbox("Student", list(options.keys()))
            c1, c2, c3 = st.columns(3)
            lecture = c1.text_input("Lecture", value=config.DEFAULT_LECTURE)
            ex_id = c2.text_input("Exercise ID (optional)", value="")
            points = c3.number_input("Points", value=config.OPEN_ANSWER_POINTS,
                                     step=1, help="Positive to add points, negative to deduct")
            reason = st.selectbox("Reason",
                                  ["open_answer", "class_participation", "issue_adjustment",
                                   "adjustment", "other"])
            note = st.text_area("Note")
            submitted = st.form_submit_button("➕ Award points")
        if submitted:
            if not note.strip():
                st.warning("Please add a note.")
            else:
                stu = options[sel]
                try:
                    db.grant_points(conn, stu["user_id"], int(points), reason,
                                    ex_id=ex_id.strip() or None,
                                    lecture=lecture.strip() or None,
                                    note=note.strip(), awarded_by=staff["user_id"])
                    _flash(f"Awarded {int(points):+d} points to {stu['name']} ({stu['user_id']}) ({reason}).")
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))
        st.markdown("**Recent manual point events**")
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
    st.header("🏆 Points & Leaderboard")
    conn = _conn()
    try:
        exercises = db.list_exercises(conn)
        lectures = ["All"] + sorted({str(e["lecture"]) for e in exercises})
        c1, c2 = st.columns([1, 1])
        lecture = c1.selectbox("Lecture filter", lectures, key="points_lecture")
        include_test = c2.checkbox("Include testing student", value=False,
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
    st.header("📤 Export")
    conn = _conn()
    try:
        include_test = st.checkbox("Include testing student data", value=False,
                                   key="export_incl_test")
        res = db.responses_all(conn, include_test=include_test)
        ev = db.get_point_events(conn, include_test=include_test)
        hr = db.hand_raises_all(conn, include_test=include_test)
        iss = db.list_issues(conn, include_test=include_test)
        ps = db.points_summary(conn, include_test=include_test)
        ph = db.photos_all(conn, include_test=include_test)
        exercises = db.list_exercises(conn)
        lectures = sorted({str(e["lecture"]) for e in exercises})
        att_tables = {lec: pd.DataFrame(db.lecture_attendance(conn, lec, include_test=include_test))
                      for lec in lectures}
        sheets = {
            "Responses": pd.DataFrame(res),
            "PointEvents": pd.DataFrame(ev),
            "HandRaises": pd.DataFrame(hr),
            "Issues": pd.DataFrame(iss),
            "PointsSummary": pd.DataFrame(ps),
            "Photos": pd.DataFrame(ph),
        }
        for lec, att_df in att_tables.items():
            sheets[f"Attendance_L{lec}"] = att_df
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

        st.divider()
        st.subheader("Attendance by lecture — submitted or not (CSV)")
        st.caption("Rows = students; columns = exercises in the selected lecture — 'Yes' if the "
                   "student submitted an answer, 'No' otherwise; plus submitted count and total "
                   "points in that lecture.")
        if lectures:
            sel_lec = st.selectbox("Lecture for attendance CSV", lectures, key="att_lecture")
            att_df = att_tables.get(sel_lec, pd.DataFrame())
            st.dataframe(att_df, hide_index=True, width="stretch")
            st.download_button(
                f"⬇️ Download attendance CSV — Lecture {sel_lec}",
                data=att_df.to_csv(index=False).encode("utf-8-sig"),
                file_name=f"AF5353_attendance_Lecture{sel_lec}.csv",
                mime="text/csv",
                key=f"att_csv_{sel_lec}")
        else:
            st.info("No lectures/exercises found.")
    finally:
        conn.close()


def _page_manage(staff):
    st.header("⚙️ Manage")
    conn = _conn()
    try:
        st.subheader("Exercises")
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
        st.subheader("Students")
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
        st.subheader("Testing student")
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
    if st.sidebar.button("Logout"):
        st.session_state.user = None
        st.session_state["pending_cookie_delete"] = True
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
    st.caption("In-class quiz · raise-hand queue · points & coin bottle")
    if ex_param:
        st.info(f"QR target: Lecture {lecture} · Exercise {ex_param} — please sign in.")
    else:
        st.info(f"Lecture {lecture} — Please sign in.")

    tab_student, tab_staff = st.tabs(["👩‍🎓 Student", "👨‍🏫 Instructor / TA"])
    with tab_student:
        with st.form("student_login_form"):
            sid = st.text_input("Student ID", key="login_sid")
            name = st.text_input("Name (as in class roster)", key="login_name")
            ok = st.form_submit_button("Sign in", type="primary")
        if ok:
            conn = _conn()
            try:
                u = db.student_login(conn, sid.strip(), name.strip())
            finally:
                conn.close()
            if u:
                st.session_state.user = {"user_id": u["user_id"], "name": u["name"],
                                         "role": u["role"], "is_test": int(u["is_test"] or 0)}
                st.session_state["pending_cookie"] = _make_login_cookie(
                    {"user_id": u["user_id"], "name": u["name"]})
                st.rerun()
            else:
                st.error("Student ID or name does not match (or not on the class roster). Please check or contact the teacher/TA.")
        with st.expander("🧪 Testing student account"):
            st.write("Student ID: **TEST001** — Name: **Testing Student**")
            st.caption("All activity will be flagged as TEST data and excluded from official points and exports.")
    with tab_staff:
        with st.form("staff_login_form"):
            uid = st.text_input("Staff ID", key="login_staff_id")
            pw = st.text_input("Password", type="password", key="login_staff_pw")
            ok2 = st.form_submit_button("Sign in")
        if ok2:
            conn = _conn()
            try:
                u = db.staff_login(conn, uid.strip(), pw)
            finally:
                conn.close()
            if u:
                st.session_state.user = {"user_id": u["user_id"], "name": u["name"],
                                         "role": u["role"], "is_test": 0}
                st.session_state["pending_cookie"] = _make_login_cookie(
                    {"user_id": u["user_id"], "name": u["name"]})
                st.rerun()
            else:
                st.error("Staff ID / password incorrect.")
        with st.expander("Default accounts"):
            st.write(f"Instructor: **{config.DEFAULT_INSTRUCTOR_ID}** / `{config.DEFAULT_STAFF_PASSWORD}`  \n"
                     f"TAs: **{', '.join(config.DEFAULT_TA_IDS)}** / `{config.DEFAULT_STAFF_PASSWORD}`  \n"
                     "Please change the default passwords before production use (users.password_hash in the database).")


def main():
    lecture = str(_qp_value("lecture", config.DEFAULT_LECTURE))
    ex_param = _qp_value("ex", None)

    if "cm" not in st.session_state:
        st.session_state["cm"] = _get_cookie_manager()
    cm = st.session_state.get("cm")

    if st.session_state.pop("pending_cookie_delete", False) and cm is not None:
        try:
            cm.delete(COOKIE_NAME)
        except Exception:
            pass
    pending_cookie = st.session_state.pop("pending_cookie", None)
    if pending_cookie and cm is not None:
        try:
            cm.set(COOKIE_NAME, pending_cookie, path="/",
                   expires_at=datetime.now() + timedelta(days=COOKIE_MAX_AGE_DAYS),
                   same_site="lax")
        except Exception:
            pass

    if "user" not in st.session_state:
        st.session_state.user = None

    # Auto-login from saved cookie (any active role; role verified from DB)
    if st.session_state.user is None:
        ck = _read_cookie_login(cm)
        if ck:
            conn = _conn()
            try:
                u = db.get_user(conn, ck["u"])
            finally:
                conn.close()
            if (u and u["role"] in ("student", "test_student", "instructor", "ta")
                    and int(u["active"])
                    and str(u["name"]).strip().lower() == str(ck["n"]).strip().lower()):
                st.session_state.user = {"user_id": u["user_id"], "name": u["name"],
                                         "role": u["role"],
                                         "is_test": int(u.get("is_test", 0) or 0)}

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
    if st.sidebar.button("Logout"):
        st.session_state.user = None
        st.session_state["pending_cookie_delete"] = True
        st.rerun()
    if user["role"] == "test_student":
        st.sidebar.warning("🧪 Testing student — data flagged as TEST")
    st.sidebar.markdown("---")
    try:
        _conn_sb = _conn()
        try:
            _tot = db.get_total_points(_conn_sb, user["user_id"])
        finally:
            _conn_sb.close()
        st.sidebar.metric("🪙 My total points", _tot)
        st.sidebar.caption("Open the home page and choose the tab "
                           "**🪙 My points & coin bottle** to see your coin bottle; "
                           "on an exercise page scroll down to **My points**.")
    except Exception:
        pass
    st.sidebar.caption("Scan the question QR code shown in class. Your login is remembered on this device for future scans.")

    if ex_param:
        _render_exercise(user, str(ex_param))
        st.divider()
        _render_student_points(user)
        with st.expander("📚 My answers & review"):
            _render_student_review(user)
    else:
        _render_student_home(user, lecture)


if __name__ == "__main__":
    main()
