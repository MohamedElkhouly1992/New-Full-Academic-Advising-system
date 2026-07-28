from __future__ import annotations

import csv
import io
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

import database as db

DAYS = ["Saturday", "Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
DEFAULT_WARNING_THRESHOLDS = {
    "gpa_watch": 2.30,
    "probation": 2.00,
    "repeated_failure_attempts": 2,
}


def now_utc() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def initialize_integration_tables(db_path: Path | str = db.DB_PATH) -> None:
    with db.connect(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS timetable_slots(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                term_id INTEGER NOT NULL REFERENCES terms(id) ON DELETE CASCADE,
                course_code TEXT NOT NULL REFERENCES courses(code),
                section TEXT NOT NULL DEFAULT 'A',
                day_of_week TEXT NOT NULL,
                start_time TEXT NOT NULL,
                end_time TEXT NOT NULL,
                room TEXT,
                building TEXT,
                instructor TEXT,
                source_system TEXT NOT NULL DEFAULT 'Advising',
                external_id TEXT,
                updated_at TEXT NOT NULL,
                UNIQUE(term_id,course_code,section,day_of_week,start_time,end_time)
            );
            CREATE TABLE IF NOT EXISTS student_timetable_enrollments(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
                term_id INTEGER NOT NULL REFERENCES terms(id) ON DELETE CASCADE,
                course_code TEXT NOT NULL REFERENCES courses(code),
                section TEXT NOT NULL DEFAULT 'A',
                source_system TEXT NOT NULL DEFAULT 'Advising',
                external_id TEXT,
                active INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL,
                UNIQUE(student_id,term_id,course_code,section)
            );
            CREATE TABLE IF NOT EXISTS academic_warnings(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
                term_id INTEGER REFERENCES terms(id) ON DELETE SET NULL,
                warning_code TEXT NOT NULL,
                warning_level TEXT NOT NULL,
                title TEXT NOT NULL,
                details TEXT NOT NULL,
                metric_name TEXT,
                metric_value REAL,
                threshold_value REAL,
                status TEXT NOT NULL DEFAULT 'Open' CHECK(status IN ('Open','Acknowledged','Resolved','Dismissed')),
                source_system TEXT NOT NULL DEFAULT 'Advising Rules',
                detected_at TEXT NOT NULL,
                resolved_at TEXT,
                UNIQUE(student_id,term_id,warning_code,source_system)
            );
            CREATE TABLE IF NOT EXISTS integration_sync_log(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                system_name TEXT NOT NULL,
                direction TEXT NOT NULL,
                operation TEXT NOT NULL,
                status TEXT NOT NULL,
                row_count INTEGER NOT NULL DEFAULT 0,
                message TEXT,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS integration_settings(
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_timetable_term ON timetable_slots(term_id);
            CREATE INDEX IF NOT EXISTS idx_enrol_student_term ON student_timetable_enrollments(student_id,term_id);
            CREATE INDEX IF NOT EXISTS idx_warning_student_status ON academic_warnings(student_id,status);
            """
        )


def infer_admission_year(student_number: str, fallback: int = 2022) -> int:
    digits = "".join(ch for ch in str(student_number) if ch.isdigit())
    if len(digits) >= 3:
        try:
            yy = int(digits[1:3])
            if 20 <= yy <= 99:
                return 2000 + yy
        except ValueError:
            pass
    return fallback


def bulk_upsert_students(
    actor_user_id: int,
    records: Iterable[Mapping[str, Any]],
    program_id: int,
    curriculum_id: int,
    advisor_user_id: int | None,
    track_id: int | None = None,
    update_existing: bool = True,
    reset_existing_passwords: bool = False,
    db_path: Path | str = db.DB_PATH,
) -> dict[str, Any]:
    initialize_integration_tables(db_path)
    created = 0
    updated = 0
    skipped = 0
    errors: list[dict[str, str]] = []
    for row in records:
        number = str(row.get("student_number") or row.get("الرقم الاكاديمى") or "").strip()
        name = str(row.get("full_name") or row.get("إسم الطالب") or "").strip()
        password = str(row.get("password") or "").strip()
        if not number or not name:
            errors.append({"student_number": number, "error": "Missing student number or name"})
            continue
        try:
            with db.connect(db_path) as conn:
                existing = conn.execute(
                    "SELECT s.id,s.user_id FROM students s WHERE s.student_number=? COLLATE NOCASE", (number,)
                ).fetchone()
            if existing:
                if not update_existing:
                    skipped += 1
                    continue
                db.update_student(
                    actor_user_id,
                    int(existing["id"]),
                    {
                        "full_name": name,
                        "admission_year": int(row.get("admission_year") or infer_admission_year(number)),
                        "program_id": program_id,
                        "track_id": track_id,
                        "curriculum_id": curriculum_id,
                        "assigned_advisor_user_id": advisor_user_id,
                        "profile_notes": str(row.get("profile_notes") or "Imported student record; verify program assignment."),
                    },
                    db_path,
                )
                if reset_existing_passwords and password:
                    db.reset_user_password(actor_user_id, int(existing["user_id"]), password, db_path)
                updated += 1
            else:
                if not password:
                    raise ValueError("A temporary password is required for a new account")
                sid = db.create_student_account(
                    actor_user_id,
                    number,
                    password,
                    name,
                    str(row.get("email") or ""),
                    str(row.get("phone") or ""),
                    int(row.get("admission_year") or infer_admission_year(number)),
                    program_id,
                    track_id,
                    curriculum_id,
                    advisor_user_id,
                    db_path,
                )
                db.update_student(
                    actor_user_id,
                    sid,
                    {"profile_notes": str(row.get("profile_notes") or "Imported student record; verify program assignment.")},
                    db_path,
                )
                created += 1
        except Exception as exc:  # keep batch import resilient
            errors.append({"student_number": number, "error": str(exc)})
    log_sync("Student Master", "Inbound", "Bulk student merge", "Success" if not errors else "Partial", created + updated, json.dumps(errors, ensure_ascii=False), db_path)
    return {"created": created, "updated": updated, "skipped": skipped, "errors": errors}


def log_sync(system_name: str, direction: str, operation: str, status: str, row_count: int = 0,
             message: str = "", db_path: Path | str = db.DB_PATH) -> None:
    initialize_integration_tables(db_path)
    with db.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO integration_sync_log(system_name,direction,operation,status,row_count,message,created_at) VALUES(?,?,?,?,?,?,?)",
            (system_name, direction, operation, status, int(row_count), message, now_utc()),
        )


def list_sync_log(limit: int = 200, db_path: Path | str = db.DB_PATH) -> list[dict[str, Any]]:
    initialize_integration_tables(db_path)
    with db.connect(db_path) as conn:
        return db.rows_to_dicts(conn.execute("SELECT * FROM integration_sync_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall())


def set_setting(key: str, value: str, db_path: Path | str = db.DB_PATH) -> None:
    initialize_integration_tables(db_path)
    with db.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO integration_settings(key,value,updated_at) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at",
            (key, value, now_utc()),
        )


def get_setting(key: str, default: str = "", db_path: Path | str = db.DB_PATH) -> str:
    initialize_integration_tables(db_path)
    with db.connect(db_path) as conn:
        row = conn.execute("SELECT value FROM integration_settings WHERE key=?", (key,)).fetchone()
        return str(row[0]) if row else default


def _normalise_day(value: str) -> str:
    text = str(value).strip().title()
    aliases = {"Sat": "Saturday", "Sun": "Sunday", "Mon": "Monday", "Tue": "Tuesday", "Tues": "Tuesday",
               "Wed": "Wednesday", "Thu": "Thursday", "Thur": "Thursday", "Fri": "Friday"}
    return aliases.get(text, text)


def _validate_hhmm(value: str) -> str:
    text = str(value).strip()
    try:
        parsed = datetime.strptime(text, "%H:%M")
    except ValueError as exc:
        raise ValueError(f"Invalid time '{text}'. Use HH:MM 24-hour format.") from exc
    return parsed.strftime("%H:%M")


def upsert_timetable_rows(
    actor_user_id: int,
    term_id: int,
    rows: Iterable[Mapping[str, Any]],
    source_system: str = "Timetable System",
    db_path: Path | str = db.DB_PATH,
) -> dict[str, Any]:
    initialize_integration_tables(db_path)
    inserted = 0
    enrollments = 0
    errors: list[dict[str, str]] = []
    with db.connect(db_path) as conn:
        for raw in rows:
            code = str(raw.get("course_code") or raw.get("course") or "").strip().upper()
            section = str(raw.get("section") or "A").strip() or "A"
            student_number = str(raw.get("student_number") or "").strip()
            try:
                if not code:
                    raise ValueError("course_code is required")
                if not conn.execute("SELECT 1 FROM courses WHERE code=? COLLATE NOCASE", (code,)).fetchone():
                    raise ValueError(f"Unknown course code: {code}")
                day = _normalise_day(str(raw.get("day_of_week") or raw.get("day") or ""))
                if day not in DAYS:
                    raise ValueError(f"Invalid day: {day}")
                start = _validate_hhmm(str(raw.get("start_time") or ""))
                end = _validate_hhmm(str(raw.get("end_time") or ""))
                if end <= start:
                    raise ValueError("end_time must be later than start_time")
                instructor = str(raw.get("instructor") or "").strip()
                existing_offering = conn.execute(
                    "SELECT id FROM course_offerings WHERE term_id=? AND course_code=? COLLATE NOCASE AND section=? ORDER BY id LIMIT 1",
                    (term_id, code, section),
                ).fetchone()
                if existing_offering:
                    conn.execute(
                        "UPDATE course_offerings SET instructor=COALESCE(NULLIF(?,''),instructor),is_open=1 WHERE id=?",
                        (instructor, existing_offering["id"]),
                    )
                else:
                    conn.execute(
                        "INSERT INTO course_offerings(term_id,course_code,section,instructor,program_id) VALUES(?,?,?,?,NULL)",
                        (term_id, code, section, instructor),
                    )
                conn.execute(
                    """INSERT INTO timetable_slots(term_id,course_code,section,day_of_week,start_time,end_time,room,building,instructor,source_system,external_id,updated_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(term_id,course_code,section,day_of_week,start_time,end_time) DO UPDATE SET
                       room=excluded.room,building=excluded.building,instructor=excluded.instructor,source_system=excluded.source_system,
                       external_id=excluded.external_id,updated_at=excluded.updated_at""",
                    (term_id, code, section, day, start, end, str(raw.get("room") or "").strip(),
                     str(raw.get("building") or "").strip(), instructor, source_system,
                     str(raw.get("external_id") or "").strip() or None, now_utc()),
                )
                inserted += 1
                if student_number:
                    student = conn.execute("SELECT id FROM students WHERE student_number=? COLLATE NOCASE", (student_number,)).fetchone()
                    if not student:
                        raise ValueError(f"Unknown student number: {student_number}")
                    conn.execute(
                        """INSERT INTO student_timetable_enrollments(student_id,term_id,course_code,section,source_system,external_id,updated_at)
                           VALUES(?,?,?,?,?,?,?) ON CONFLICT(student_id,term_id,course_code,section) DO UPDATE SET
                           active=1,source_system=excluded.source_system,external_id=excluded.external_id,updated_at=excluded.updated_at""",
                        (student["id"], term_id, code, section, source_system,
                         str(raw.get("enrollment_external_id") or "").strip() or None, now_utc()),
                    )
                    enrollments += 1
            except Exception as exc:
                errors.append({"course_code": code, "student_number": student_number, "error": str(exc)})
    log_sync(source_system, "Inbound", "Timetable import", "Success" if not errors else "Partial", inserted, json.dumps(errors, ensure_ascii=False), db_path)
    db.audit(db.connect(db_path).__enter__(), actor_user_id, "timetable_import", "term", term_id, {"rows": inserted}) if False else None
    return {"slots": inserted, "enrollments": enrollments, "errors": errors}


def sync_enrollments_from_approved_requests(term_id: int | None = None, db_path: Path | str = db.DB_PATH) -> int:
    initialize_integration_tables(db_path)
    count = 0
    q = """SELECT rr.student_id,rr.term_id,ri.course_code,COALESCE(o.section,'A') AS section
           FROM registration_requests rr JOIN registration_items ri ON ri.request_id=rr.id
           LEFT JOIN course_offerings o ON o.term_id=rr.term_id AND o.course_code=ri.course_code
           WHERE rr.status='Final Approved'"""
    args: list[Any] = []
    if term_id is not None:
        q += " AND rr.term_id=?"; args.append(term_id)
    with db.connect(db_path) as conn:
        for row in conn.execute(q, args):
            conn.execute(
                """INSERT INTO student_timetable_enrollments(student_id,term_id,course_code,section,source_system,updated_at)
                   VALUES(?,?,?,?,?,?) ON CONFLICT(student_id,term_id,course_code,section) DO UPDATE SET active=1,updated_at=excluded.updated_at""",
                (row["student_id"], row["term_id"], row["course_code"], row["section"], "Approved Registration", now_utc()),
            )
            count += 1
    log_sync("Academic Advising", "Internal", "Approved registration to timetable", "Success", count, "", db_path)
    return count


def list_timetable_slots(term_id: int | None = None, db_path: Path | str = db.DB_PATH) -> list[dict[str, Any]]:
    initialize_integration_tables(db_path)
    q = """SELECT ts.*,t.name AS term_name,c.name AS course_name
           FROM timetable_slots ts JOIN terms t ON t.id=ts.term_id JOIN courses c ON c.code=ts.course_code"""
    args: list[Any] = []
    if term_id is not None:
        q += " WHERE ts.term_id=?"; args.append(term_id)
    q += " ORDER BY ts.term_id,CASE ts.day_of_week WHEN 'Saturday' THEN 1 WHEN 'Sunday' THEN 2 WHEN 'Monday' THEN 3 WHEN 'Tuesday' THEN 4 WHEN 'Wednesday' THEN 5 WHEN 'Thursday' THEN 6 ELSE 7 END,ts.start_time"
    with db.connect(db_path) as conn:
        return db.rows_to_dicts(conn.execute(q, args).fetchall())


def get_student_timetable(student_id: int, term_id: int | None = None, db_path: Path | str = db.DB_PATH) -> list[dict[str, Any]]:
    initialize_integration_tables(db_path)
    if term_id is None:
        active = db.get_active_term(db_path)
        term_id = active["id"] if active else None
    if term_id is None:
        return []
    with db.connect(db_path) as conn:
        return db.rows_to_dicts(conn.execute(
            """SELECT e.student_id,e.term_id,e.course_code,e.section,e.source_system AS enrollment_source,
                      ts.day_of_week,ts.start_time,ts.end_time,ts.room,ts.building,
                      ts.instructor AS instructor,c.name AS course_name,t.name AS term_name
               FROM student_timetable_enrollments e
               JOIN courses c ON c.code=e.course_code JOIN terms t ON t.id=e.term_id
               LEFT JOIN timetable_slots ts ON ts.term_id=e.term_id AND ts.course_code=e.course_code AND ts.section=e.section
               WHERE e.student_id=? AND e.term_id=? AND e.active=1
               ORDER BY CASE ts.day_of_week WHEN 'Saturday' THEN 1 WHEN 'Sunday' THEN 2 WHEN 'Monday' THEN 3 WHEN 'Tuesday' THEN 4 WHEN 'Wednesday' THEN 5 WHEN 'Thursday' THEN 6 ELSE 7 END,ts.start_time""",
            (student_id, term_id),
        ).fetchall())


def timetable_conflicts(student_id: int, term_id: int | None = None, db_path: Path | str = db.DB_PATH) -> list[dict[str, Any]]:
    rows = [r for r in get_student_timetable(student_id, term_id, db_path) if r.get("day_of_week") and r.get("start_time") and r.get("end_time")]
    conflicts: list[dict[str, Any]] = []
    for i, left in enumerate(rows):
        for right in rows[i + 1:]:
            if left["day_of_week"] != right["day_of_week"]:
                continue
            if left["start_time"] < right["end_time"] and right["start_time"] < left["end_time"]:
                conflicts.append({
                    "day": left["day_of_week"],
                    "course_1": f"{left['course_code']} ({left['start_time']}-{left['end_time']})",
                    "course_2": f"{right['course_code']} ({right['start_time']}-{right['end_time']})",
                })
    return conflicts


def timetable_csv_template() -> bytes:
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=[
        "student_number", "course_code", "section", "day_of_week", "start_time", "end_time",
        "room", "building", "instructor", "external_id"
    ])
    writer.writeheader()
    writer.writerow({"student_number": "222101271", "course_code": "MEC011", "section": "A",
                     "day_of_week": "Sunday", "start_time": "09:00", "end_time": "10:30",
                     "room": "R101", "building": "B02", "instructor": "Instructor Name", "external_id": "TT-001"})
    return output.getvalue().encode("utf-8-sig")


def _insert_warning(conn, student_id: int, term_id: int | None, code: str, level: str, title: str, details: str,
                    metric_name: str | None = None, metric_value: float | None = None,
                    threshold: float | None = None, source: str = "Advising Rules") -> None:
    conn.execute(
        """INSERT INTO academic_warnings(student_id,term_id,warning_code,warning_level,title,details,metric_name,metric_value,threshold_value,status,source_system,detected_at)
           VALUES(?,?,?,?,?,?,?,?,?,'Open',?,?) ON CONFLICT(student_id,term_id,warning_code,source_system) DO UPDATE SET
           warning_level=excluded.warning_level,title=excluded.title,details=excluded.details,metric_name=excluded.metric_name,
           metric_value=excluded.metric_value,threshold_value=excluded.threshold_value,
           status=CASE WHEN academic_warnings.status='Dismissed' THEN 'Dismissed' ELSE 'Open' END,
           detected_at=excluded.detected_at,resolved_at=NULL""",
        (student_id, term_id, code, level, title, details, metric_name, metric_value, threshold, source, now_utc()),
    )


def recalculate_student_warnings(student_id: int, thresholds: Mapping[str, float] | None = None,
                                 db_path: Path | str = db.DB_PATH) -> int:
    initialize_integration_tables(db_path)
    limits = dict(DEFAULT_WARNING_THRESHOLDS)
    if thresholds:
        limits.update({k: float(v) for k, v in thresholds.items()})
    student = db.get_student(student_id, db_path)
    if not student:
        raise ValueError("Student not found")
    active_term = db.get_active_term(db_path)
    term_id = active_term["id"] if active_term else None
    gpa = db.calculate_gpa(student_id, db_path)
    probation_terms = db.consecutive_probation_terms(student_id, db_path)
    generated_codes: set[str] = set()
    with db.connect(db_path) as conn:
        graded_attempts = conn.execute(
            "SELECT COUNT(*) FROM transcript WHERE student_id=? AND counts_in_gpa=1 AND grade_points IS NOT NULL",
            (student_id,),
        ).fetchone()[0]
        if graded_attempts and gpa < limits["probation"]:
            level = "Critical" if probation_terms >= 3 else ("High" if probation_terms == 2 else "Medium")
            code = "ACADEMIC_PROBATION"
            generated_codes.add(code)
            _insert_warning(conn, student_id, term_id, code, level, "Academic probation",
                            f"Cumulative GPA is {gpa:.3f}, below the probation threshold of {limits['probation']:.2f}. Consecutive low-GPA main terms: {probation_terms}.",
                            "cumulative_gpa", gpa, limits["probation"])
        elif graded_attempts and gpa < limits["gpa_watch"]:
            code = "GPA_WATCH"
            generated_codes.add(code)
            _insert_warning(conn, student_id, term_id, code, "Low", "GPA watch",
                            f"Cumulative GPA is {gpa:.3f}, below the advisory watch threshold of {limits['gpa_watch']:.2f}.",
                            "cumulative_gpa", gpa, limits["gpa_watch"])

        failures = conn.execute(
            """SELECT course_code,COUNT(*) AS attempts FROM transcript
               WHERE student_id=? AND grade='F' GROUP BY course_code HAVING COUNT(*)>=?""",
            (student_id, int(limits["repeated_failure_attempts"])),
        ).fetchall()
        for failure in failures:
            code = f"REPEATED_FAILURE_{failure['course_code']}"
            generated_codes.add(code)
            _insert_warning(conn, student_id, term_id, code, "High", "Repeated course failure",
                            f"Course {failure['course_code']} has {failure['attempts']} failed attempts.",
                            "failed_attempts", float(failure["attempts"]), limits["repeated_failure_attempts"])
        if int(student.get("disciplinary_flag") or 0):
            code = "DISCIPLINARY_FLAG"
            generated_codes.add(code)
            _insert_warning(conn, student_id, term_id, code, "Critical", "Disciplinary flag",
                            "The student profile contains an active disciplinary flag.", "disciplinary_flag", 1.0, 1.0)

        # Resolve auto-generated warnings that no longer apply.
        auto_rows = conn.execute(
            "SELECT id,warning_code FROM academic_warnings WHERE student_id=? AND source_system='Advising Rules' AND status IN ('Open','Acknowledged')",
            (student_id,),
        ).fetchall()
        for row in auto_rows:
            if row["warning_code"] not in generated_codes:
                conn.execute("UPDATE academic_warnings SET status='Resolved',resolved_at=? WHERE id=?", (now_utc(), row["id"]))
    return len(generated_codes)


def recalculate_all_warnings(thresholds: Mapping[str, float] | None = None, db_path: Path | str = db.DB_PATH) -> dict[str, int]:
    total = 0
    students = db.list_students(db_path)
    for student in students:
        total += recalculate_student_warnings(student["id"], thresholds, db_path)
    log_sync("Academic Warning System", "Internal", "Recalculate warnings", "Success", total, "", db_path)
    return {"students": len(students), "active_rules_triggered": total}


def list_warnings(student_id: int | None = None, status: str | None = None,
                  db_path: Path | str = db.DB_PATH) -> list[dict[str, Any]]:
    initialize_integration_tables(db_path)
    q = """SELECT w.*,s.student_number,s.full_name,p.name AS program_name,t.name AS term_name
           FROM academic_warnings w JOIN students s ON s.id=w.student_id JOIN programs p ON p.id=s.program_id
           LEFT JOIN terms t ON t.id=w.term_id WHERE 1=1"""
    args: list[Any] = []
    if student_id is not None:
        q += " AND w.student_id=?"; args.append(student_id)
    if status:
        q += " AND w.status=?"; args.append(status)
    q += " ORDER BY CASE w.warning_level WHEN 'Critical' THEN 1 WHEN 'High' THEN 2 WHEN 'Medium' THEN 3 ELSE 4 END,w.id DESC"
    with db.connect(db_path) as conn:
        return db.rows_to_dicts(conn.execute(q, args).fetchall())


def set_warning_status(actor_user_id: int, warning_id: int, status: str, db_path: Path | str = db.DB_PATH) -> None:
    if status not in {"Open", "Acknowledged", "Resolved", "Dismissed"}:
        raise ValueError("Invalid warning status")
    with db.connect(db_path) as conn:
        conn.execute("UPDATE academic_warnings SET status=?,resolved_at=? WHERE id=?",
                     (status, now_utc() if status in {"Resolved", "Dismissed"} else None, warning_id))
        db.audit(conn, actor_user_id, "warning_status", "academic_warning", warning_id, {"status": status})


def warning_metrics(db_path: Path | str = db.DB_PATH) -> dict[str, int]:
    initialize_integration_tables(db_path)
    with db.connect(db_path) as conn:
        return {
            "open": conn.execute("SELECT COUNT(*) FROM academic_warnings WHERE status='Open'").fetchone()[0],
            "critical": conn.execute("SELECT COUNT(*) FROM academic_warnings WHERE status='Open' AND warning_level='Critical'").fetchone()[0],
            "high": conn.execute("SELECT COUNT(*) FROM academic_warnings WHERE status='Open' AND warning_level='High'").fetchone()[0],
            "students": conn.execute("SELECT COUNT(DISTINCT student_id) FROM academic_warnings WHERE status='Open'").fetchone()[0],
        }


def public_student_master(db_path: Path | str = db.DB_PATH) -> list[dict[str, Any]]:
    return [
        {k: row.get(k) for k in ("student_number", "full_name", "admission_year", "faculty_name", "program_name", "track_name", "academic_status", "advisor_name")}
        for row in db.list_students(db_path)
    ]
