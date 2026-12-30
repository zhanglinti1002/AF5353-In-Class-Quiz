"""Initialise the In-Class Quiz database.

- Creates tables (SQLite locally, PostgreSQL if DATABASE_URL is set).
- Loads exercises from data/exercises.json (adds new exercises only).
- Seeds default staff accounts (T001 instructor, TA001/TA002 TAs) and
  the testing student account TEST001.
- Optionally imports a students CSV: python init_db.py --students data/students_template.csv
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import config
import db


def load_students_csv(path):
    rows = []
    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        for r in reader:
            rows.append({
                "student_id": (r.get("student_id") or r.get("id") or "").strip(),
                "name": (r.get("name") or "").strip(),
                "salutation": (r.get("salutation") or r.get("title") or "").strip(),
                "program": (r.get("program") or "").strip().upper(),
                "email": (r.get("email") or "").strip(),
            })
    return rows


def init_database(students_csv=None, overwrite_exercises=False, verbose=True):
    conn = db.get_connection()
    try:
        db.create_schema(conn)
        exercises, lecture_title = db.load_exercises_json()
        added, updated = db.upsert_exercises(conn, exercises, overwrite=overwrite_exercises)
        db.seed_default_users(conn)
        n_students = 0
        if students_csv and Path(students_csv).exists():
            rows = load_students_csv(students_csv)
            a, u = db.upsert_students(conn, rows)
            n_students = a + u
            if verbose:
                print(f"Students imported: {a} added, {u} updated")
        if verbose:
            print(f"Database ready: {config.DB_PATH if not db._get_database_url() else 'PostgreSQL (DATABASE_URL)'}")
            print(f"Exercises: {added} added, {updated} updated, {len(exercises)} in exercises.json")
            print(f"Default staff password: {config.DEFAULT_STAFF_PASSWORD}")
            print("Accounts: T001 (instructor), TA001/TA002 (TA), TEST001 (testing student: "
                  "ID TEST001 + name 'Testing Student')")
            if n_students:
                print(f"Students imported: {n_students}")
        return True
    finally:
        conn.close()


def main():
    ap = argparse.ArgumentParser(description="Initialise the AF5353 In-Class Quiz database")
    ap.add_argument("--students", default=None, help="optional students CSV to import")
    ap.add_argument("--overwrite-exercises", action="store_true",
                    help="overwrite existing exercise definitions from exercises.json")
    args = ap.parse_args()
    init_database(students_csv=args.students, overwrite_exercises=args.overwrite_exercises)


if __name__ == "__main__":
    main()
