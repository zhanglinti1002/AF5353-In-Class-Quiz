# AF5353 In-Class Quiz

A small Streamlit app for in-class exercises with:

- **English-only interface** for students, TAs and instructor.
- **Student view**: questions are **locked by default**. Students must scan the QR code shown
  in class **while the teacher has opened that question** (in Live Queue: `Open question`) →
  question appears; **✋ Raise hand** button (records queue rank), answer form (submit +1;
  correct bonus +1 = 2), report issues to TA, personal total points + **coin bottle**
  (each $1 coin = 1 point). When the teacher closes the question (or `Close ALL`), the
  question content disappears and submission/raise-hand are rejected server-side.
  Opening the root URL without an exercise QR shows only “scan the QR code in class”.
- **Students can resubmit**: while the question is open, submitting again (button
  `Update answer (replace previous)`) overwrites the previous answer and recalculates points
  (previous submit/correct-bonus points are replaced; manual open-answer awards and issue
  adjustments are kept).
- **Photo attachments**: while a question is open, students can upload up to **3 photos**
  of their answer / handwritten working (JPG, PNG, WEBP, BMP, HEIC; resized to JPEG max 1600 px
  and stored in the database table `response_photos` as base64 so they persist across app
  restarts). For text/open questions a photo alone is accepted as the answer. New photos
  replace old photos on resubmission; if no new photo is uploaded, existing photos stay.
  Teachers/TAs see photo thumbnails in **Responses** (and `photo_count` in the table); export
  includes a `Photos` metadata sheet.
- **Review page (students)**: `📚 My answers & review` tab on the home page (and an expander
  on the exercise page) lists all submitted answers with the question text, their answer,
  points and uploaded photos — even after the teacher has closed the question.
  On the home page: `📷 Answer questions (scan QR)` + `📚 My answers & review`.
  Students can click **`📄 Download my Q&A review (PDF — questions, answers & photos)`** to
  save a PDF containing all their submitted questions, answers, results, points and uploaded
  photos (one page per question).
- **Teachers/TAs see the question**: the full question text, items and options are shown in
  the Live Queue page and the Responses page (expandable "Question (shown to students)").
  `requirements.txt` includes `matplotlib` for the review PDF generation.
- **TA / Instructor view**: live raise-hand queue (who raised first, Call / Award +2 / Skip),
  **Open / Close question** gate (open/close + close all for a lecture), responses table,
  manual marking of text answers, issue reports with point adjustments, manual awards,
  points leaderboard, Excel/CSV export, exercise settings.
- **Testing student**: `TEST001` / `Testing Student` — all data flagged `is_test=1` and excluded
  from official summaries/exports. Instructor/TA can **clear all TEST student data in one click**
  on the Live Queue page (`🧪 Testing student data → 🧹 Clear all TEST student data`) and on
  the Manage page.
- **Remember login (cookie)**: after a student, TA or instructor logs in once on a device, a
  signed browser cookie (`af5353_quiz_student`, 60 days) remembers them, so scanning the next
  exercise QR opens the question directly without entering credentials again. Logout clears it.
  Staff must still authenticate with password on first login / new device. Cookie is HMAC-signed
  (`COOKIE_SECRET` optional in Streamlit secrets; default is fine for classroom use).
- **Roles**: `instructor` (T001, full admin), `ta` (TA001/TA002), `student`, `test_student`.

## Point rules (defaults)
- submit answer via QR: **+1 point**
- answer correct (auto-graded MCQ / multi / True-False / matching): **+1 bonus** (total 2)
- text / open answers: teacher/TA can mark correct to add **+1 bonus**
- answering openly in class: teacher/TA presses **Award +2** in live queue (or manual award)
- no automatic point for the first raise; teacher sees the current first hand and calls them.
- adjustments (+/-) can be made by TA/instructor for issues.
- resubmitting an answer replaces the previous answer and its submit/correct-bonus points.

## Project files
```
config.py              paths, DB path, point defaults, account defaults
db.py                  SQLite / PostgreSQL schema + all data functions
init_db.py             create tables, load exercises.json, seed accounts, import students
app.py                 Streamlit app (login, student, TA, instructor views)
data/exercises.json    13 exercises for Lecture 1 (editable)
data/students_template.csv  roster CSV template (student_id, name, email)
data/quiz.db           local SQLite database (created by init_db.py; gitignored)
scripts/generate_qr.py generate universal + per-exercise QR PNGs
scripts/import_students.py import students / TAs from CSV
scripts/coin_bottle.py coin-bottle SVG generator
tests/test_db.py       backend unit tests
```
Schema includes tables: users, exercises, responses, hand_raises, point_events, issues,
response_photos (uploaded answer photos stored as base64 JPEG).

## Run locally
```powershell
cd "C:\Users\lintzhang\Documents\AF5353 In-Class Quiz"
pip install -r requirements.txt
python init_db.py --students data/students_template.csv
streamlit run app.py
```
Open `http://localhost:8501` (login) or `http://localhost:8501/?lecture=1` (exercise list)
or `http://localhost:8501/?lecture=1&ex=1.1` (direct exercise).

Default accounts (password `PolyU2026!` — change before real use):
- Instructor: `T001`
- TAs: `TA001`, `TA002`
- Testing student: Student ID `TEST001` + Name `Testing Student`
- Students: from roster CSV (login = Student ID + Name exact as roster, case-insensitive for name)

## Generate QR codes
```powershell
# local test
python scripts/generate_qr.py --base-url http://localhost:8501 --lecture 1
# after deployment
python scripts/generate_qr.py --base-url https://your-app.streamlit.app --lecture 1
```
Outputs in `qr_codes/`: `QR_Lecture1.png` (universal), `QR_L1_Ex1_1.png` etc. per exercise,
and `qr_index.csv` mapping. Put PNGs into your Beamer folder and replace `QRcodesample` per slide.

## Flow in class
1. Teacher opens the question in **Live Queue → `🔓 Open question`** (optional: `🔒 Close ALL`
   after class). All 13 exercises start CLOSED on import.
2. Project that exercise's QR code on screen; students scan, login (if not already), see the
   question; they can tap **Raise hand** → “raise #N”; teacher Live Queue shows ordered list
   (`Current first hand` banner), Call / Award +2 / Skip.
3. Students submit answers; auto-graded questions immediately give +1/+1; text answers wait for
   TA/instructor to mark correct (+1). Students can resubmit to replace their answer while open.
4. Student reports missing points etc. via “Report an issue to TA”; TA resolves and can adjust points.
5. Students see own **total points + coin bottle**; staff see leaderboard & export Excel.
6. After class: teacher presses **`🔒 Close question`** or **`Close ALL`** — the question is hidden
   and no more submissions/raises are accepted even if students saved the QR URL.

## Deploy on GitHub + Streamlit Community Cloud (+ Neon PostgreSQL)
1. Push this folder to a GitHub repository (do not commit `data/quiz.db`, `.env.local`,
   `.streamlit/secrets.toml`, QR PNGs if you don't want them).
2. Create a free Neon Postgres database; copy the connection string (`postgresql://...?...sslmode=require`).
3. In Streamlit Community Cloud → your app → **Settings → Secrets**:
   ```toml
   DATABASE_URL = "postgresql://<user>:<password>@<host>/<db>?sslmode=require"
   ```
4. Deploy with main file `app.py`. The app auto-creates tables and seeds accounts on first run.
   Locally, put `DATABASE_URL=...` in `.env.local` to use the same PostgreSQL; otherwise it uses
   the local SQLite file `data/quiz.db`.
5. Generate QR codes with the deployed URL: `python scripts/generate_qr.py --base-url https://... --lecture 1`.
6. Change default staff passwords (`T001`, TA accounts) before sharing widely.

For a local-PC only demo, SQLite is fine; for Streamlit Cloud persistence use Neon PostgreSQL
(otherwise changes to SQLite may be lost on app sleep/restart).
