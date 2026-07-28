from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

APP_DIR = Path(__file__).resolve().parent
DATA_PATH = APP_DIR / "data" / "nmu_curricula.json"
DB_PATH = Path(os.getenv("NMU_ADVISING_DB", APP_DIR / "academic_advising.db"))
PBKDF2_ITERATIONS = 310_000

GRADE_POINTS: dict[str, float | None] = {
    "A+": 4.0, "A": 4.0, "A-": 3.7,
    "B+": 3.3, "B": 3.0, "B-": 2.7,
    "C+": 2.3, "C": 2.0, "C-": 1.7,
    "D+": 1.3, "D": 1.0, "F": 0.0,
    "P": None, "W": None, "I": None, "AU": None,
}
PASSING_GRADES = {g for g, p in GRADE_POINTS.items() if p is not None and p >= 1.0} | {"P"}


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def hash_password(password: str) -> str:
    if len(password) < 8:
        raise ValueError("Password must contain at least 8 characters.")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ITERATIONS)
    return "pbkdf2_sha256${}${}${}".format(
        PBKDF2_ITERATIONS,
        base64.urlsafe_b64encode(salt).decode(),
        base64.urlsafe_b64encode(digest).decode(),
    )


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, iterations, salt_text, digest_text = stored.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        salt = base64.urlsafe_b64decode(salt_text.encode())
        expected = base64.urlsafe_b64decode(digest_text.encode())
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, int(iterations))
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


@contextmanager
def connect(db_path: Path | str = DB_PATH):
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def rows_to_dicts(rows: Iterable[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]


def audit(conn: sqlite3.Connection, actor_user_id: int | None, action: str,
          entity_type: str, entity_id: Any = None, details: Any = None) -> None:
    conn.execute(
        "INSERT INTO audit_log(actor_user_id, action, entity_type, entity_id, details_json, created_at) VALUES(?,?,?,?,?,?)",
        (actor_user_id, action, entity_type, str(entity_id) if entity_id is not None else None,
         json.dumps(details, ensure_ascii=False, default=str) if details is not None else None, utc_now()),
    )


def initialize_database(db_path: Path | str = DB_PATH, reset: bool = False) -> None:
    path = Path(db_path)
    if reset and path.exists():
        path.unlink()
    with connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS faculties(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT NOT NULL UNIQUE COLLATE NOCASE,
                name TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS programs(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                faculty_id INTEGER NOT NULL REFERENCES faculties(id),
                code TEXT NOT NULL UNIQUE COLLATE NOCASE,
                name TEXT NOT NULL,
                source_start_page INTEGER,
                source_end_page INTEGER,
                active INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS tracks(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                program_id INTEGER NOT NULL REFERENCES programs(id) ON DELETE CASCADE,
                code TEXT NOT NULL UNIQUE COLLATE NOCASE,
                name TEXT NOT NULL,
                active INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS curricula(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                program_id INTEGER NOT NULL REFERENCES programs(id) ON DELETE CASCADE,
                track_id INTEGER REFERENCES tracks(id) ON DELETE CASCADE,
                code TEXT NOT NULL UNIQUE COLLATE NOCASE,
                version_name TEXT NOT NULL,
                effective_from_year INTEGER,
                total_credits REAL NOT NULL,
                duration_semesters INTEGER NOT NULL,
                source_ranges_json TEXT,
                active INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS courses(
                code TEXT PRIMARY KEY COLLATE NOCASE,
                name TEXT NOT NULL,
                credit_hours REAL NOT NULL DEFAULT 0,
                ects REAL,
                lecture_hours REAL DEFAULT 0,
                lab_hours REAL DEFAULT 0,
                tutorial_hours REAL DEFAULT 0,
                other_hours REAL DEFAULT 0,
                swl REAL,
                department_code TEXT,
                prerequisite_raw TEXT,
                prerequisite_mode TEXT NOT NULL DEFAULT 'ALL' CHECK(prerequisite_mode IN ('ALL','ANY')),
                source_page INTEGER,
                active INTEGER NOT NULL DEFAULT 1,
                description TEXT DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS course_prerequisites(
                course_code TEXT NOT NULL REFERENCES courses(code) ON DELETE CASCADE,
                prerequisite_code TEXT NOT NULL,
                minimum_grade TEXT NOT NULL DEFAULT 'D',
                PRIMARY KEY(course_code, prerequisite_code)
            );
            CREATE TABLE IF NOT EXISTS curriculum_plan(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                curriculum_id INTEGER NOT NULL REFERENCES curricula(id) ON DELETE CASCADE,
                display_order INTEGER NOT NULL,
                semester INTEGER,
                item_code TEXT NOT NULL,
                item_name TEXT NOT NULL,
                is_placeholder INTEGER NOT NULL DEFAULT 0,
                credit_hours REAL NOT NULL DEFAULT 0,
                ects REAL,
                lecture_hours REAL DEFAULT 0,
                lab_hours REAL DEFAULT 0,
                tutorial_hours REAL DEFAULT 0,
                other_hours REAL DEFAULT 0,
                contact_hours REAL DEFAULT 0,
                swl REAL,
                source_page INTEGER
            );
            CREATE TABLE IF NOT EXISTS requirement_groups(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                curriculum_id INTEGER NOT NULL REFERENCES curricula(id) ON DELETE CASCADE,
                code TEXT NOT NULL,
                name TEXT NOT NULL,
                group_type TEXT NOT NULL,
                required_count INTEGER NOT NULL DEFAULT 0,
                required_credits REAL NOT NULL DEFAULT 0,
                slot_codes_json TEXT,
                source_page INTEGER,
                UNIQUE(curriculum_id, code)
            );
            CREATE TABLE IF NOT EXISTS requirement_group_courses(
                group_id INTEGER NOT NULL REFERENCES requirement_groups(id) ON DELETE CASCADE,
                course_code TEXT NOT NULL REFERENCES courses(code) ON DELETE CASCADE,
                PRIMARY KEY(group_id, course_code)
            );
            CREATE TABLE IF NOT EXISTS university_requirements(
                key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS users(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('advisor','student')),
                full_name TEXT NOT NULL,
                email TEXT,
                is_active INTEGER NOT NULL DEFAULT 1,
                must_change_password INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS students(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
                student_number TEXT NOT NULL UNIQUE COLLATE NOCASE,
                full_name TEXT NOT NULL,
                email TEXT,
                phone TEXT,
                admission_year INTEGER NOT NULL,
                program_id INTEGER NOT NULL REFERENCES programs(id),
                track_id INTEGER REFERENCES tracks(id),
                curriculum_id INTEGER NOT NULL REFERENCES curricula(id),
                academic_status TEXT NOT NULL DEFAULT 'Active',
                assigned_advisor_user_id INTEGER REFERENCES users(id),
                disciplinary_flag INTEGER NOT NULL DEFAULT 0,
                profile_notes TEXT,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS terms(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                academic_year TEXT NOT NULL,
                term_type TEXT NOT NULL CHECK(term_type IN ('Fall','Spring','Summer')),
                name TEXT NOT NULL UNIQUE,
                start_date TEXT,
                end_date TEXT,
                registration_open TEXT,
                registration_close TEXT,
                add_deadline TEXT,
                drop_deadline TEXT,
                withdraw_deadline TEXT,
                is_active INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS course_offerings(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                term_id INTEGER NOT NULL REFERENCES terms(id) ON DELETE CASCADE,
                course_code TEXT NOT NULL REFERENCES courses(code),
                section TEXT NOT NULL DEFAULT 'A',
                instructor TEXT,
                capacity INTEGER,
                program_id INTEGER REFERENCES programs(id),
                is_open INTEGER NOT NULL DEFAULT 1,
                UNIQUE(term_id, course_code, section, program_id)
            );
            CREATE TABLE IF NOT EXISTS transcript(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
                term_id INTEGER REFERENCES terms(id),
                course_code TEXT NOT NULL REFERENCES courses(code),
                grade TEXT NOT NULL,
                numeric_mark REAL,
                grade_points REAL,
                counts_in_gpa INTEGER NOT NULL DEFAULT 1,
                attempt_no INTEGER NOT NULL DEFAULT 1,
                advisor_note TEXT,
                created_at TEXT NOT NULL,
                UNIQUE(student_id, course_code, attempt_no)
            );
            CREATE TABLE IF NOT EXISTS registration_requests(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
                term_id INTEGER NOT NULL REFERENCES terms(id),
                status TEXT NOT NULL DEFAULT 'Submitted',
                student_note TEXT,
                advisor_note TEXT,
                submitted_at TEXT NOT NULL,
                decided_at TEXT,
                decided_by_user_id INTEGER REFERENCES users(id),
                policy_override INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS registration_items(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                request_id INTEGER NOT NULL REFERENCES registration_requests(id) ON DELETE CASCADE,
                course_code TEXT NOT NULL REFERENCES courses(code),
                status TEXT NOT NULL DEFAULT 'Requested',
                validation_json TEXT,
                advisor_comment TEXT,
                UNIQUE(request_id, course_code)
            );
            CREATE TABLE IF NOT EXISTS advising_notes(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
                advisor_user_id INTEGER NOT NULL REFERENCES users(id),
                note_text TEXT NOT NULL,
                visible_to_student INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS audit_log(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                actor_user_id INTEGER REFERENCES users(id),
                action TEXT NOT NULL,
                entity_type TEXT NOT NULL,
                entity_id TEXT,
                details_json TEXT,
                created_at TEXT NOT NULL
            );
            """
        )
        count = conn.execute("SELECT COUNT(*) FROM faculties").fetchone()[0]
        if count == 0:
            seed_database(conn)


def seed_database(conn: sqlite3.Connection) -> None:
    if not DATA_PATH.exists():
        raise FileNotFoundError(f"Curriculum dataset not found: {DATA_PATH}")
    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    for f in data["faculties"]:
        conn.execute("INSERT INTO faculties(code,name) VALUES(?,?)", (f["code"], f["name"]))
    faculty_ids = {r["code"]: r["id"] for r in conn.execute("SELECT id,code FROM faculties")}
    for p in data["programs"]:
        conn.execute(
            "INSERT INTO programs(faculty_id,code,name,source_start_page,source_end_page) VALUES(?,?,?,?,?)",
            (faculty_ids[p["faculty_code"]], p["code"], p["name"], p.get("source_start_page"), p.get("source_end_page")),
        )
    program_ids = {r["code"]: r["id"] for r in conn.execute("SELECT id,code FROM programs")}
    for t in data["tracks"]:
        conn.execute("INSERT INTO tracks(program_id,code,name) VALUES(?,?,?)",
                     (program_ids[t["program_code"]], t["code"], t["name"]))
    track_ids = {r["code"]: r["id"] for r in conn.execute("SELECT id,code FROM tracks")}
    for c in data["courses"]:
        conn.execute(
            """INSERT INTO courses(code,name,credit_hours,ects,lecture_hours,lab_hours,tutorial_hours,
               other_hours,swl,department_code,prerequisite_raw,prerequisite_mode,source_page)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (c["code"], c["name"], c.get("credit_hours") or 0, c.get("ects"), c.get("lct") or 0,
             c.get("lab") or 0, c.get("tut") or 0, c.get("oth") or 0, c.get("swl"),
             c.get("department_code"), c.get("prerequisite_raw") or "", c.get("prerequisite_mode") or "ALL",
             c.get("source_page")),
        )
    known_courses = {r[0] for r in conn.execute("SELECT code FROM courses")}
    for c in data["courses"]:
        for prereq in c.get("prerequisite_codes", []):
            if prereq in known_courses:
                conn.execute("INSERT OR IGNORE INTO course_prerequisites(course_code,prerequisite_code) VALUES(?,?)",
                             (c["code"], prereq))
    for cur in data["curricula"]:
        cur_id = conn.execute(
            """INSERT INTO curricula(program_id,track_id,code,version_name,effective_from_year,total_credits,
               duration_semesters,source_ranges_json) VALUES(?,?,?,?,?,?,?,?)""",
            (program_ids[cur["program_code"]], track_ids.get(cur.get("track_code")), cur["code"], cur["version_name"],
             cur.get("effective_from_year"), cur["total_credits"], cur["duration_semesters"],
             json.dumps(cur.get("source_ranges"))),
        ).lastrowid
        for row in cur["plan_rows"]:
            conn.execute(
                """INSERT INTO curriculum_plan(curriculum_id,display_order,semester,item_code,item_name,is_placeholder,
                   credit_hours,ects,lecture_hours,lab_hours,tutorial_hours,other_hours,contact_hours,swl,source_page)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (cur_id, row["order"], row.get("semester"), row["code"], row["name"], int(row["is_placeholder"]),
                 row.get("credit_hours") or 0, row.get("ects"), row.get("lct") or 0, row.get("lab") or 0,
                 row.get("tut") or 0, row.get("oth") or 0, row.get("contact") or 0, row.get("swl"), row.get("source_page")),
            )
        for group in cur.get("elective_groups", []):
            gid = conn.execute(
                """INSERT INTO requirement_groups(curriculum_id,code,name,group_type,required_count,required_credits,
                   slot_codes_json,source_page) VALUES(?,?,?,?,?,?,?,?)""",
                (cur_id, group["code"], group["name"], group["type"], group["required_count"], group["required_credits"],
                 json.dumps(group.get("slot_codes", [])), group.get("source_page")),
            ).lastrowid
            for code in group.get("course_codes", []):
                if code in known_courses:
                    conn.execute("INSERT OR IGNORE INTO requirement_group_courses(group_id,course_code) VALUES(?,?)", (gid, code))
    for key, value in data["university_requirements"].items():
        conn.execute("INSERT INTO university_requirements(key,value_json) VALUES(?,?)", (key, json.dumps(value)))

    advisor_id = conn.execute(
        "INSERT INTO users(username,password_hash,role,full_name,email,is_active,must_change_password,created_at) VALUES(?,?,?,?,?,?,?,?)",
        ("advisor@nmu.edu.eg", hash_password("Advisor@123"), "advisor", "NMU Academic Advisor",
         "advisor@nmu.edu.eg", 1, 1, utc_now()),
    ).lastrowid
    pge = conn.execute("SELECT id FROM programs WHERE name='Petroleum & Gas Engineering Program'").fetchone()[0]
    cur = conn.execute("SELECT id FROM curricula WHERE program_id=? AND track_id IS NULL LIMIT 1", (pge,)).fetchone()[0]
    user_id = conn.execute(
        "INSERT INTO users(username,password_hash,role,full_name,email,is_active,must_change_password,created_at) VALUES(?,?,?,?,?,?,?,?)",
        ("20260001", hash_password("Student@123"), "student", "Demo Petroleum Student",
         "student@nmu.edu.eg", 1, 1, utc_now()),
    ).lastrowid
    student_id = conn.execute(
        """INSERT INTO students(user_id,student_number,full_name,email,admission_year,program_id,track_id,curriculum_id,
           assigned_advisor_user_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (user_id, "20260001", "Demo Petroleum Student", "student@nmu.edu.eg", 2026, pge, None, cur, advisor_id, utc_now()),
    ).lastrowid
    term_id = conn.execute(
        "INSERT INTO terms(academic_year,term_type,name,is_active) VALUES(?,?,?,1)",
        ("2026/2027", "Fall", "Fall 2026/2027"),
    ).lastrowid
    first_courses = conn.execute(
        "SELECT DISTINCT item_code FROM curriculum_plan WHERE curriculum_id=? AND semester=1 AND is_placeholder=0", (cur,)
    ).fetchall()
    for row in first_courses:
        conn.execute("INSERT OR IGNORE INTO course_offerings(term_id,course_code,section,program_id) VALUES(?,?,?,?)",
                     (term_id, row[0], "A", pge))
    audit(conn, advisor_id, "seed_database", "system", None,
          {"student_id": student_id, "programs": data["metadata"]["program_count"], "courses": data["metadata"]["course_count"]})


# ---------- Authentication and accounts ----------

def authenticate(username: str, password: str, db_path: Path | str = DB_PATH) -> dict[str, Any] | None:
    with connect(db_path) as conn:
        row = conn.execute("SELECT * FROM users WHERE username=? COLLATE NOCASE AND is_active=1", (username.strip(),)).fetchone()
        if row and verify_password(password, row["password_hash"]):
            return dict(row)
    return None


def get_user(user_id: int, db_path: Path | str = DB_PATH) -> dict[str, Any] | None:
    with connect(db_path) as conn:
        r = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        return dict(r) if r else None


def list_users(role: str | None = None, db_path: Path | str = DB_PATH) -> list[dict[str, Any]]:
    q = "SELECT id,username,role,full_name,email,is_active,must_change_password,created_at FROM users"
    args: list[Any] = []
    if role:
        q += " WHERE role=?"; args.append(role)
    q += " ORDER BY role,full_name"
    with connect(db_path) as conn:
        return rows_to_dicts(conn.execute(q, args).fetchall())


def create_advisor(actor_user_id: int, username: str, password: str, full_name: str,
                   email: str = "", db_path: Path | str = DB_PATH) -> int:
    with connect(db_path) as conn:
        uid = conn.execute(
            "INSERT INTO users(username,password_hash,role,full_name,email,created_at) VALUES(?,?,?,?,?,?)",
            (username.strip(), hash_password(password), "advisor", full_name.strip(), email.strip(), utc_now()),
        ).lastrowid
        audit(conn, actor_user_id, "create_advisor", "user", uid, {"username": username})
        return int(uid)


def create_student_account(actor_user_id: int, student_number: str, password: str, full_name: str,
                           email: str, phone: str, admission_year: int, program_id: int,
                           track_id: int | None, curriculum_id: int, assigned_advisor_user_id: int | None,
                           db_path: Path | str = DB_PATH) -> int:
    with connect(db_path) as conn:
        cur = conn.execute("SELECT program_id,track_id FROM curricula WHERE id=?", (curriculum_id,)).fetchone()
        if not cur or cur["program_id"] != program_id or (cur["track_id"] or None) != (track_id or None):
            raise ValueError("The selected curriculum does not match the selected program and track.")
        uid = conn.execute(
            "INSERT INTO users(username,password_hash,role,full_name,email,created_at) VALUES(?,?,?,?,?,?)",
            (student_number.strip(), hash_password(password), "student", full_name.strip(), email.strip(), utc_now()),
        ).lastrowid
        sid = conn.execute(
            """INSERT INTO students(user_id,student_number,full_name,email,phone,admission_year,program_id,track_id,
               curriculum_id,assigned_advisor_user_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (uid, student_number.strip(), full_name.strip(), email.strip(), phone.strip(), int(admission_year),
             program_id, track_id, curriculum_id, assigned_advisor_user_id, utc_now()),
        ).lastrowid
        audit(conn, actor_user_id, "create_student", "student", sid, {"student_number": student_number})
        return int(sid)


def reset_user_password(actor_user_id: int, user_id: int, new_password: str, db_path: Path | str = DB_PATH) -> None:
    with connect(db_path) as conn:
        conn.execute("UPDATE users SET password_hash=?,must_change_password=1 WHERE id=?", (hash_password(new_password), user_id))
        audit(conn, actor_user_id, "reset_password", "user", user_id)


def change_own_password(user_id: int, current_password: str, new_password: str, db_path: Path | str = DB_PATH) -> None:
    with connect(db_path) as conn:
        row = conn.execute("SELECT password_hash FROM users WHERE id=?", (user_id,)).fetchone()
        if not row or not verify_password(current_password, row[0]):
            raise ValueError("Current password is incorrect.")
        conn.execute("UPDATE users SET password_hash=?,must_change_password=0 WHERE id=?", (hash_password(new_password), user_id))
        audit(conn, user_id, "change_password", "user", user_id)


def set_user_active(actor_user_id: int, user_id: int, active: bool, db_path: Path | str = DB_PATH) -> None:
    with connect(db_path) as conn:
        conn.execute("UPDATE users SET is_active=? WHERE id=?", (int(active), user_id))
        audit(conn, actor_user_id, "set_user_active", "user", user_id, {"active": bool(active)})


# ---------- Catalog and curricula ----------

def list_faculties(db_path: Path | str = DB_PATH) -> list[dict[str, Any]]:
    with connect(db_path) as conn:
        return rows_to_dicts(conn.execute("SELECT * FROM faculties ORDER BY id").fetchall())


def list_programs(faculty_id: int | None = None, db_path: Path | str = DB_PATH) -> list[dict[str, Any]]:
    q = """SELECT p.*,f.name AS faculty_name,f.code AS faculty_code,
           (SELECT COUNT(*) FROM tracks t WHERE t.program_id=p.id) AS track_count,
           (SELECT COUNT(*) FROM curricula c WHERE c.program_id=p.id) AS curriculum_count
           FROM programs p JOIN faculties f ON f.id=p.faculty_id WHERE p.active=1"""
    args: list[Any] = []
    if faculty_id:
        q += " AND p.faculty_id=?"; args.append(faculty_id)
    q += " ORDER BY p.id"
    with connect(db_path) as conn:
        return rows_to_dicts(conn.execute(q, args).fetchall())


def list_tracks(program_id: int, db_path: Path | str = DB_PATH) -> list[dict[str, Any]]:
    with connect(db_path) as conn:
        return rows_to_dicts(conn.execute("SELECT * FROM tracks WHERE program_id=? AND active=1 ORDER BY id", (program_id,)).fetchall())


def list_curricula(program_id: int | None = None, track_id: int | None = None,
                    db_path: Path | str = DB_PATH) -> list[dict[str, Any]]:
    q = """SELECT c.*,p.name AS program_name,p.code AS program_code,t.name AS track_name,t.code AS track_code,
           f.name AS faculty_name FROM curricula c JOIN programs p ON p.id=c.program_id
           JOIN faculties f ON f.id=p.faculty_id LEFT JOIN tracks t ON t.id=c.track_id WHERE c.active=1"""
    args: list[Any] = []
    if program_id is not None:
        q += " AND c.program_id=?"; args.append(program_id)
    if track_id is not None:
        q += " AND c.track_id=?"; args.append(track_id)
    elif program_id is not None:
        tracks = list_tracks(program_id, db_path)
        if tracks:
            pass
    q += " ORDER BY p.id,t.id,c.effective_from_year DESC"
    with connect(db_path) as conn:
        return rows_to_dicts(conn.execute(q, args).fetchall())


def get_curriculum(curriculum_id: int, db_path: Path | str = DB_PATH) -> dict[str, Any] | None:
    with connect(db_path) as conn:
        row = conn.execute(
            """SELECT c.*,p.name AS program_name,p.code AS program_code,t.name AS track_name,
               f.name AS faculty_name FROM curricula c JOIN programs p ON p.id=c.program_id
               JOIN faculties f ON f.id=p.faculty_id LEFT JOIN tracks t ON t.id=c.track_id WHERE c.id=?""",
            (curriculum_id,),
        ).fetchone()
        return dict(row) if row else None


def list_curriculum_plan(curriculum_id: int, include_placeholders: bool = True,
                         db_path: Path | str = DB_PATH) -> list[dict[str, Any]]:
    q = "SELECT * FROM curriculum_plan WHERE curriculum_id=?"
    if not include_placeholders:
        q += " AND is_placeholder=0"
    q += " ORDER BY display_order"
    with connect(db_path) as conn:
        return rows_to_dicts(conn.execute(q, (curriculum_id,)).fetchall())


def list_requirement_groups(curriculum_id: int, db_path: Path | str = DB_PATH) -> list[dict[str, Any]]:
    with connect(db_path) as conn:
        groups = rows_to_dicts(conn.execute(
            "SELECT * FROM requirement_groups WHERE curriculum_id=? ORDER BY id", (curriculum_id,)
        ).fetchall())
        for g in groups:
            g["slot_codes"] = json.loads(g.get("slot_codes_json") or "[]")
            g["courses"] = rows_to_dicts(conn.execute(
                """SELECT c.* FROM requirement_group_courses rgc JOIN courses c ON c.code=rgc.course_code
                   WHERE rgc.group_id=? ORDER BY c.code""", (g["id"],)
            ).fetchall())
        return groups


def get_university_requirements(db_path: Path | str = DB_PATH) -> dict[str, Any]:
    with connect(db_path) as conn:
        return {r["key"]: json.loads(r["value_json"]) for r in conn.execute("SELECT * FROM university_requirements")}


def list_courses(search: str = "", department_code: str | None = None, limit: int = 5000,
                 db_path: Path | str = DB_PATH) -> list[dict[str, Any]]:
    q = "SELECT * FROM courses WHERE active=1"; args: list[Any] = []
    if search:
        q += " AND (code LIKE ? OR name LIKE ?)"; args += [f"%{search}%", f"%{search}%"]
    if department_code:
        q += " AND department_code=?"; args.append(department_code)
    q += " ORDER BY code LIMIT ?"; args.append(limit)
    with connect(db_path) as conn:
        return rows_to_dicts(conn.execute(q, args).fetchall())


def get_course(code: str, db_path: Path | str = DB_PATH) -> dict[str, Any] | None:
    with connect(db_path) as conn:
        row = conn.execute("SELECT * FROM courses WHERE code=? COLLATE NOCASE", (code,)).fetchone()
        if not row:
            return None
        result = dict(row)
        result["prerequisites"] = rows_to_dicts(conn.execute(
            """SELECT cp.*,c.name AS prerequisite_name FROM course_prerequisites cp
               LEFT JOIN courses c ON c.code=cp.prerequisite_code WHERE cp.course_code=?""", (code,)
        ).fetchall())
        return result


def upsert_course(actor_user_id: int, course: dict[str, Any], db_path: Path | str = DB_PATH) -> None:
    code = str(course.get("code", "")).strip().upper()
    name = str(course.get("name", "")).strip()
    if not code or not name:
        raise ValueError("Course code and name are required.")
    with connect(db_path) as conn:
        conn.execute(
            """INSERT INTO courses(code,name,credit_hours,ects,lecture_hours,lab_hours,tutorial_hours,other_hours,swl,
               department_code,prerequisite_raw,prerequisite_mode,active,description)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(code) DO UPDATE SET
               name=excluded.name,credit_hours=excluded.credit_hours,ects=excluded.ects,
               lecture_hours=excluded.lecture_hours,lab_hours=excluded.lab_hours,tutorial_hours=excluded.tutorial_hours,
               other_hours=excluded.other_hours,swl=excluded.swl,department_code=excluded.department_code,
               prerequisite_raw=excluded.prerequisite_raw,prerequisite_mode=excluded.prerequisite_mode,
               active=excluded.active,description=excluded.description""",
            (code, name, float(course.get("credit_hours") or 0), float(course.get("ects") or 0),
             float(course.get("lecture_hours") or 0), float(course.get("lab_hours") or 0),
             float(course.get("tutorial_hours") or 0), float(course.get("other_hours") or 0),
             float(course.get("swl") or 0), course.get("department_code") or re.match(r"^[A-Z]+", code).group(0),
             course.get("prerequisite_raw") or "", course.get("prerequisite_mode") or "ALL",
             int(bool(course.get("active", True))), course.get("description") or ""),
        )
        audit(conn, actor_user_id, "upsert_course", "course", code)


def list_prerequisites(search: str = "", db_path: Path | str = DB_PATH) -> list[dict[str, Any]]:
    q = """SELECT cp.course_code,c.name AS course_name,cp.prerequisite_code,pc.name AS prerequisite_name,
           cp.minimum_grade,c.prerequisite_mode,c.prerequisite_raw FROM course_prerequisites cp
           JOIN courses c ON c.code=cp.course_code LEFT JOIN courses pc ON pc.code=cp.prerequisite_code WHERE 1=1"""
    args: list[Any] = []
    if search:
        q += " AND (cp.course_code LIKE ? OR c.name LIKE ?)"; args += [f"%{search}%", f"%{search}%"]
    q += " ORDER BY cp.course_code,cp.prerequisite_code"
    with connect(db_path) as conn:
        return rows_to_dicts(conn.execute(q, args).fetchall())


def set_prerequisite(actor_user_id: int, course_code: str, prerequisite_code: str, minimum_grade: str = "D",
                     db_path: Path | str = DB_PATH) -> None:
    course_code, prerequisite_code = course_code.upper().strip(), prerequisite_code.upper().strip()
    if course_code == prerequisite_code:
        raise ValueError("A course cannot be its own prerequisite.")
    with connect(db_path) as conn:
        conn.execute("INSERT INTO course_prerequisites(course_code,prerequisite_code,minimum_grade) VALUES(?,?,?) ON CONFLICT(course_code,prerequisite_code) DO UPDATE SET minimum_grade=excluded.minimum_grade",
                     (course_code, prerequisite_code, minimum_grade))
        audit(conn, actor_user_id, "set_prerequisite", "course", course_code, {"prerequisite": prerequisite_code})


def remove_prerequisite(actor_user_id: int, course_code: str, prerequisite_code: str,
                        db_path: Path | str = DB_PATH) -> None:
    with connect(db_path) as conn:
        conn.execute("DELETE FROM course_prerequisites WHERE course_code=? AND prerequisite_code=?", (course_code, prerequisite_code))
        audit(conn, actor_user_id, "remove_prerequisite", "course", course_code, {"prerequisite": prerequisite_code})


# ---------- Students ----------

def get_student_by_user(user_id: int, db_path: Path | str = DB_PATH) -> dict[str, Any] | None:
    with connect(db_path) as conn:
        row = conn.execute(_student_select() + " WHERE s.user_id=?", (user_id,)).fetchone()
        return dict(row) if row else None


def get_student(student_id: int, db_path: Path | str = DB_PATH) -> dict[str, Any] | None:
    with connect(db_path) as conn:
        row = conn.execute(_student_select() + " WHERE s.id=?", (student_id,)).fetchone()
        return dict(row) if row else None


def _student_select() -> str:
    return """SELECT s.*,u.username,u.is_active AS account_active,p.name AS program_name,p.code AS program_code,
              f.name AS faculty_name,t.name AS track_name,c.version_name,c.total_credits,c.duration_semesters,
              a.full_name AS advisor_name FROM students s JOIN users u ON u.id=s.user_id
              JOIN programs p ON p.id=s.program_id JOIN faculties f ON f.id=p.faculty_id
              JOIN curricula c ON c.id=s.curriculum_id LEFT JOIN tracks t ON t.id=s.track_id
              LEFT JOIN users a ON a.id=s.assigned_advisor_user_id"""


def list_students(db_path: Path | str = DB_PATH) -> list[dict[str, Any]]:
    with connect(db_path) as conn:
        rows = rows_to_dicts(conn.execute(_student_select() + " ORDER BY s.student_number").fetchall())
    for s in rows:
        snap = academic_snapshot(s["id"], db_path)
        s.update(gpa=snap["gpa"], completed_credits=snap["completed_credits"], progress_percent=snap["progress_percent"],
                 level=snap["level"], probation=snap["probation"])
    return rows


def update_student(actor_user_id: int, student_id: int, fields: dict[str, Any], db_path: Path | str = DB_PATH) -> None:
    allowed = {"full_name","email","phone","admission_year","academic_status","assigned_advisor_user_id",
               "disciplinary_flag","profile_notes","program_id","track_id","curriculum_id"}
    updates = {k:v for k,v in fields.items() if k in allowed}
    if not updates:
        return
    with connect(db_path) as conn:
        if any(k in updates for k in ("program_id","track_id","curriculum_id")):
            current = conn.execute("SELECT program_id,track_id,curriculum_id FROM students WHERE id=?", (student_id,)).fetchone()
            program_id = updates.get("program_id", current["program_id"])
            track_id = updates.get("track_id", current["track_id"])
            curriculum_id = updates.get("curriculum_id", current["curriculum_id"])
            cur = conn.execute("SELECT program_id,track_id FROM curricula WHERE id=?", (curriculum_id,)).fetchone()
            if not cur or cur["program_id"] != program_id or (cur["track_id"] or None) != (track_id or None):
                raise ValueError("The curriculum must match the selected program and track.")
        clause = ",".join(f"{k}=?" for k in updates)
        conn.execute(f"UPDATE students SET {clause} WHERE id=?", (*updates.values(), student_id))
        if "full_name" in updates or "email" in updates:
            uid = conn.execute("SELECT user_id FROM students WHERE id=?", (student_id,)).fetchone()[0]
            if "full_name" in updates:
                conn.execute("UPDATE users SET full_name=? WHERE id=?", (updates["full_name"], uid))
            if "email" in updates:
                conn.execute("UPDATE users SET email=? WHERE id=?", (updates["email"], uid))
        audit(conn, actor_user_id, "update_student", "student", student_id, updates)


# ---------- Terms and offerings ----------

def list_terms(db_path: Path | str = DB_PATH) -> list[dict[str, Any]]:
    with connect(db_path) as conn:
        return rows_to_dicts(conn.execute("SELECT * FROM terms ORDER BY id DESC").fetchall())


def get_active_term(db_path: Path | str = DB_PATH) -> dict[str, Any] | None:
    with connect(db_path) as conn:
        r = conn.execute("SELECT * FROM terms WHERE is_active=1 ORDER BY id DESC LIMIT 1").fetchone()
        return dict(r) if r else None


def create_term(actor_user_id: int, data: dict[str, Any], db_path: Path | str = DB_PATH) -> int:
    with connect(db_path) as conn:
        if data.get("is_active"):
            conn.execute("UPDATE terms SET is_active=0")
        tid = conn.execute(
            """INSERT INTO terms(academic_year,term_type,name,start_date,end_date,registration_open,registration_close,
               add_deadline,drop_deadline,withdraw_deadline,is_active) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (data["academic_year"], data["term_type"], data["name"], data.get("start_date"), data.get("end_date"),
             data.get("registration_open"), data.get("registration_close"), data.get("add_deadline"),
             data.get("drop_deadline"), data.get("withdraw_deadline"), int(bool(data.get("is_active")))),
        ).lastrowid
        audit(conn, actor_user_id, "create_term", "term", tid, data)
        return int(tid)


def set_active_term(actor_user_id: int, term_id: int, db_path: Path | str = DB_PATH) -> None:
    with connect(db_path) as conn:
        conn.execute("UPDATE terms SET is_active=0")
        conn.execute("UPDATE terms SET is_active=1 WHERE id=?", (term_id,))
        audit(conn, actor_user_id, "set_active_term", "term", term_id)


def add_offering(actor_user_id: int, term_id: int, course_code: str, section: str = "A",
                 instructor: str = "", capacity: int | None = None, program_id: int | None = None,
                 db_path: Path | str = DB_PATH) -> int:
    with connect(db_path) as conn:
        oid = conn.execute(
            """INSERT INTO course_offerings(term_id,course_code,section,instructor,capacity,program_id)
               VALUES(?,?,?,?,?,?) ON CONFLICT(term_id,course_code,section,program_id) DO UPDATE SET
               instructor=excluded.instructor,capacity=excluded.capacity,is_open=1""",
            (term_id, course_code.upper(), section.strip() or "A", instructor.strip(), capacity, program_id),
        ).lastrowid
        audit(conn, actor_user_id, "add_offering", "offering", oid, {"course": course_code, "term": term_id})
        return int(oid or 0)


def curriculum_course_codes(curriculum_id: int, db_path: Path | str = DB_PATH) -> set[str]:
    with connect(db_path) as conn:
        result = {r[0] for r in conn.execute("SELECT DISTINCT item_code FROM curriculum_plan WHERE curriculum_id=? AND is_placeholder=0", (curriculum_id,))}
        result |= {r[0] for r in conn.execute(
            """SELECT DISTINCT rgc.course_code FROM requirement_groups rg JOIN requirement_group_courses rgc ON rgc.group_id=rg.id
               WHERE rg.curriculum_id=?""", (curriculum_id,))}
        req = {r["key"]: json.loads(r["value_json"]) for r in conn.execute("SELECT * FROM university_requirements")}
        for key in ("zero_credit","arabic_options","compulsory_fixed","university_electives"):
            result |= set(req.get(key, []))
        return result


def list_offerings(term_id: int, open_only: bool = False, student_id: int | None = None,
                   db_path: Path | str = DB_PATH) -> list[dict[str, Any]]:
    q = """SELECT o.*,c.name,c.credit_hours,c.ects,c.department_code,p.name AS restricted_program_name
           FROM course_offerings o JOIN courses c ON c.code=o.course_code LEFT JOIN programs p ON p.id=o.program_id
           WHERE o.term_id=?"""
    args: list[Any] = [term_id]
    if open_only:
        q += " AND o.is_open=1"
    if student_id:
        student = get_student(student_id, db_path)
        q += " AND (o.program_id IS NULL OR o.program_id=?)"; args.append(student["program_id"])
    q += " ORDER BY c.code,o.section"
    with connect(db_path) as conn:
        rows = rows_to_dicts(conn.execute(q, args).fetchall())
    if student_id:
        allowed = curriculum_course_codes(get_student(student_id, db_path)["curriculum_id"], db_path)
        for r in rows:
            r["in_curriculum"] = r["course_code"] in allowed
    return rows


def publish_semester_offerings(actor_user_id: int, term_id: int, curriculum_id: int, semester: int,
                               section: str = "A", db_path: Path | str = DB_PATH) -> int:
    cur = get_curriculum(curriculum_id, db_path)
    rows = [r for r in list_curriculum_plan(curriculum_id, False, db_path) if r["semester"] == semester]
    count = 0
    for r in rows:
        add_offering(actor_user_id, term_id, r["item_code"], section, program_id=cur["program_id"], db_path=db_path)
        count += 1
    return count


# ---------- Transcript, GPA and rules ----------

def transcript_records(student_id: int, db_path: Path | str = DB_PATH) -> list[dict[str, Any]]:
    with connect(db_path) as conn:
        return rows_to_dicts(conn.execute(
            """SELECT tr.*,c.name,c.credit_hours,t.name AS term_name,t.term_type,t.academic_year
               FROM transcript tr JOIN courses c ON c.code=tr.course_code LEFT JOIN terms t ON t.id=tr.term_id
               WHERE tr.student_id=? ORDER BY tr.id DESC""", (student_id,)
        ).fetchall())


def add_transcript_record(actor_user_id: int, student_id: int, term_id: int | None, course_code: str,
                          grade: str, numeric_mark: float | None = None, counts_in_gpa: bool = True,
                          advisor_note: str = "", db_path: Path | str = DB_PATH) -> int:
    grade = grade.upper().strip()
    if grade not in GRADE_POINTS:
        raise ValueError("Unsupported grade.")
    with connect(db_path) as conn:
        attempt = conn.execute("SELECT COALESCE(MAX(attempt_no),0)+1 FROM transcript WHERE student_id=? AND course_code=?",
                               (student_id, course_code.upper())).fetchone()[0]
        if counts_in_gpa:
            conn.execute("UPDATE transcript SET counts_in_gpa=0 WHERE student_id=? AND course_code=?",
                         (student_id, course_code.upper()))
        tid = conn.execute(
            """INSERT INTO transcript(student_id,term_id,course_code,grade,numeric_mark,grade_points,counts_in_gpa,
               attempt_no,advisor_note,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (student_id, term_id, course_code.upper(), grade, numeric_mark, GRADE_POINTS[grade], int(counts_in_gpa),
             attempt, advisor_note, utc_now()),
        ).lastrowid
        audit(conn, actor_user_id, "add_grade", "transcript", tid, {"student": student_id, "course": course_code, "grade": grade})
        return int(tid)


def delete_transcript_record(actor_user_id: int, record_id: int, db_path: Path | str = DB_PATH) -> None:
    with connect(db_path) as conn:
        conn.execute("DELETE FROM transcript WHERE id=?", (record_id,))
        audit(conn, actor_user_id, "delete_grade", "transcript", record_id)


def passed_course_codes(student_id: int, db_path: Path | str = DB_PATH) -> set[str]:
    with connect(db_path) as conn:
        rows = conn.execute("SELECT DISTINCT course_code FROM transcript WHERE student_id=? AND grade IN ({})".format(
            ",".join("?" for _ in PASSING_GRADES)), (student_id, *sorted(PASSING_GRADES))).fetchall()
        return {r[0] for r in rows}


def calculate_gpa(student_id: int, db_path: Path | str = DB_PATH) -> float:
    with connect(db_path) as conn:
        row = conn.execute(
            """SELECT SUM(c.credit_hours*tr.grade_points) qp,SUM(c.credit_hours) ch FROM transcript tr
               JOIN courses c ON c.code=tr.course_code WHERE tr.student_id=? AND tr.counts_in_gpa=1
               AND tr.grade_points IS NOT NULL AND c.credit_hours>0""", (student_id,)
        ).fetchone()
        return round((row["qp"] or 0)/(row["ch"] or 1), 3) if row["ch"] else 0.0


def calculate_semester_gpas(student_id: int, db_path: Path | str = DB_PATH) -> list[dict[str, Any]]:
    with connect(db_path) as conn:
        rows = conn.execute(
            """SELECT t.id,t.name,t.term_type,t.academic_year,SUM(c.credit_hours*tr.grade_points) qp,
               SUM(CASE WHEN tr.grade_points IS NOT NULL THEN c.credit_hours ELSE 0 END) ch
               FROM transcript tr JOIN terms t ON t.id=tr.term_id JOIN courses c ON c.code=tr.course_code
               WHERE tr.student_id=? AND tr.counts_in_gpa=1 GROUP BY t.id ORDER BY t.id""", (student_id,)
        ).fetchall()
        return [{**dict(r), "gpa": round((r["qp"] or 0)/(r["ch"] or 1), 3) if r["ch"] else 0.0} for r in rows]


def completed_credits(student_id: int, db_path: Path | str = DB_PATH) -> float:
    passed = passed_course_codes(student_id, db_path)
    if not passed:
        return 0.0
    with connect(db_path) as conn:
        q = "SELECT SUM(credit_hours) FROM courses WHERE code IN ({})".format(",".join("?" for _ in passed))
        return float(conn.execute(q, tuple(passed)).fetchone()[0] or 0)


def consecutive_probation_terms(student_id: int, db_path: Path | str = DB_PATH) -> int:
    terms = [x for x in calculate_semester_gpas(student_id, db_path) if x["term_type"] != "Summer"]
    count = 0
    for term in reversed(terms):
        if term["gpa"] < 2.0:
            count += 1
        else:
            break
    return count


def academic_snapshot(student_id: int, db_path: Path | str = DB_PATH) -> dict[str, Any]:
    s = get_student(student_id, db_path)
    gpa = calculate_gpa(student_id, db_path)
    credits = completed_credits(student_id, db_path)
    total = float(s["total_credits"])
    duration = max(int(s["duration_semesters"]), 1)
    progress = min(100.0, 100.0 * credits / total) if total else 0.0
    level = min(duration, max(1, int((credits / total) * duration) + 1)) if total else 1
    warnings = consecutive_probation_terms(student_id, db_path)
    return {"gpa": gpa, "completed_credits": credits, "total_credits": total,
            "remaining_credits": max(0.0, total-credits), "progress_percent": round(progress, 1),
            "level": level, "probation": bool(credits > 0 and gpa < 2.0),
            "consecutive_probation_terms": warnings, "dismissal_risk": warnings >= 5,
            "dismissal_threshold": warnings >= 6}


def maximum_credit_load(student_id: int, term_type: str, db_path: Path | str = DB_PATH) -> dict[str, Any]:
    gpa = calculate_gpa(student_id, db_path)
    has_history = bool(transcript_records(student_id, db_path))
    if term_type == "Summer":
        return {"max_credits": 9.0, "two_course_alternative": True, "reason": "Summer: 9 CH or two courses."}
    if not has_history:
        return {"max_credits": 18.0, "two_course_alternative": False, "reason": "Initial load before a cumulative GPA is established."}
    if gpa >= 3.0:
        return {"max_credits": 21.0, "two_course_alternative": False, "reason": "GPA >= 3.0."}
    if gpa >= 2.0:
        return {"max_credits": 18.0, "two_course_alternative": False, "reason": "2.0 <= GPA < 3.0."}
    return {"max_credits": 14.0, "two_course_alternative": False, "reason": "GPA < 2.0; probation load."}


def _grade_rank(grade: str) -> float:
    p = GRADE_POINTS.get(grade)
    return -1.0 if p is None else float(p)


def prerequisite_satisfied(student_id: int, prereq_code: str, minimum_grade: str = "D",
                           db_path: Path | str = DB_PATH) -> bool:
    with connect(db_path) as conn:
        grades = [r[0] for r in conn.execute("SELECT grade FROM transcript WHERE student_id=? AND course_code=?",
                                             (student_id, prereq_code)).fetchall()]
    return any(g == "P" or _grade_rank(g) >= _grade_rank(minimum_grade) for g in grades)


def course_eligibility(student_id: int, course_code: str, db_path: Path | str = DB_PATH) -> dict[str, Any]:
    course = get_course(course_code, db_path)
    if not course:
        return {"eligible": False, "errors": ["Course not found."], "warnings": []}
    prereqs = course["prerequisites"]
    checks = [prerequisite_satisfied(student_id, p["prerequisite_code"], p["minimum_grade"], db_path) for p in prereqs]
    mode = course.get("prerequisite_mode") or "ALL"
    prereq_ok = True if not checks else (any(checks) if mode == "ANY" else all(checks))
    missing_prerequisites = [
        p["prerequisite_code"] for p, satisfied in zip(prereqs, checks) if not satisfied
    ]
    errors = [] if prereq_ok else [
        f"Prerequisite requirement not satisfied: {course.get('prerequisite_raw') or ', '.join(p['prerequisite_code'] for p in prereqs)}"
    ]
    warnings = []
    if course_code in passed_course_codes(student_id, db_path):
        warnings.append("Course was already passed.")
    allowed = curriculum_course_codes(get_student(student_id, db_path)["curriculum_id"], db_path)
    if course_code not in allowed:
        warnings.append("Course is outside the assigned curriculum; advisor review is required.")
    return {
        "eligible": not errors,
        "errors": errors,
        "warnings": warnings,
        "missing_prerequisites": missing_prerequisites,
        "course": course,
    }


def validate_registration(student_id: int, term_id: int, course_codes: Sequence[str], policy_override: bool = False,
                          db_path: Path | str = DB_PATH) -> dict[str, Any]:
    codes = [c.upper().strip() for c in course_codes if c.strip()]
    errors: list[str] = []; warnings: list[str] = []
    if len(codes) != len(set(codes)):
        errors.append("Duplicate course selections are not allowed.")
    with connect(db_path) as conn:
        term = conn.execute("SELECT * FROM terms WHERE id=?", (term_id,)).fetchone()
        if not term:
            return {"valid": False, "errors": ["Term not found."], "warnings": [], "total_credits": 0, "items": []}
        courses = {}
        for code in set(codes):
            row = conn.execute("SELECT * FROM courses WHERE code=?", (code,)).fetchone()
            if row: courses[code] = dict(row)
            else: errors.append(f"Unknown course: {code}")
    total = sum(float(courses[c]["credit_hours"]) for c in codes if c in courses)
    load = maximum_credit_load(student_id, term["term_type"], db_path)
    if term["term_type"] == "Summer":
        if total > load["max_credits"] and len(codes) > 2:
            errors.append("Summer load exceeds 9 CH and more than two courses were selected.")
    elif total > load["max_credits"]:
        errors.append(f"Selected load {total:g} CH exceeds the limit of {load['max_credits']:g} CH.")
    items=[]
    for code in codes:
        e = course_eligibility(student_id, code, db_path)
        items.append({"course_code": code, **e})
        errors.extend([f"{code}: {x}" for x in e["errors"]])
        warnings.extend([f"{code}: {x}" for x in e["warnings"]])
    if policy_override and errors:
        warnings.extend([f"Override requested: {x}" for x in errors]); errors=[]
    return {"valid": not errors, "errors": errors, "warnings": warnings, "total_credits": total,
            "credit_limit": load, "items": items}


# ---------- Registration workflow ----------

def submit_registration_request(student_id: int, term_id: int, course_codes: Sequence[str], student_note: str = "",
                                db_path: Path | str = DB_PATH) -> int:
    validation = validate_registration(student_id, term_id, course_codes, False, db_path)
    if not validation["valid"]:
        raise ValueError("Registration validation failed: " + " | ".join(validation["errors"]))
    with connect(db_path) as conn:
        rid = conn.execute(
            "INSERT INTO registration_requests(student_id,term_id,status,student_note,submitted_at) VALUES(?,?,?,?,?)",
            (student_id, term_id, "Submitted", student_note, utc_now()),
        ).lastrowid
        item_map = {x["course_code"]: x for x in validation["items"]}
        for code in course_codes:
            conn.execute("INSERT INTO registration_items(request_id,course_code,validation_json) VALUES(?,?,?)",
                         (rid, code.upper(), json.dumps(item_map.get(code.upper(), {}), default=str)))
        uid = conn.execute("SELECT user_id FROM students WHERE id=?", (student_id,)).fetchone()[0]
        audit(conn, uid, "submit_registration", "registration_request", rid,
              {"courses": list(course_codes), "credits": validation["total_credits"]})
        return int(rid)


def list_registration_requests(student_id: int | None = None, db_path: Path | str = DB_PATH) -> list[dict[str, Any]]:
    q = """SELECT rr.*,s.student_number,s.full_name,p.name AS program_name,t.name AS term_name,t.term_type,
           COUNT(ri.id) AS course_count,SUM(c.credit_hours) AS total_credits
           FROM registration_requests rr JOIN students s ON s.id=rr.student_id JOIN programs p ON p.id=s.program_id
           JOIN terms t ON t.id=rr.term_id LEFT JOIN registration_items ri ON ri.request_id=rr.id
           LEFT JOIN courses c ON c.code=ri.course_code"""
    args: list[Any] = []
    if student_id:
        q += " WHERE rr.student_id=?"; args.append(student_id)
    q += " GROUP BY rr.id ORDER BY rr.id DESC"
    with connect(db_path) as conn:
        return rows_to_dicts(conn.execute(q, args).fetchall())


def get_registration_request(request_id: int, db_path: Path | str = DB_PATH) -> dict[str, Any] | None:
    with connect(db_path) as conn:
        row = conn.execute(
            """SELECT rr.*,s.student_number,s.full_name,p.name AS program_name,t.name AS term_name,t.term_type
               FROM registration_requests rr JOIN students s ON s.id=rr.student_id JOIN programs p ON p.id=s.program_id
               JOIN terms t ON t.id=rr.term_id WHERE rr.id=?""", (request_id,)
        ).fetchone()
        if not row: return None
        result=dict(row)
        result["items"] = rows_to_dicts(conn.execute(
            """SELECT ri.*,c.name,c.credit_hours FROM registration_items ri JOIN courses c ON c.code=ri.course_code
               WHERE ri.request_id=? ORDER BY c.code""", (request_id,)
        ).fetchall())
        return result


def decide_registration_request(actor_user_id: int, request_id: int, decision: str, advisor_note: str = "",
                                policy_override: bool = False, db_path: Path | str = DB_PATH) -> None:
    allowed = {"Advisor Approved","Final Approved","Returned for Revision","Rejected"}
    if decision not in allowed:
        raise ValueError("Invalid decision.")
    req = get_registration_request(request_id, db_path)
    if not req: raise ValueError("Request not found.")
    codes=[x["course_code"] for x in req["items"]]
    validation = validate_registration(req["student_id"], req["term_id"], codes, policy_override, db_path)
    if decision in {"Advisor Approved","Final Approved"} and not validation["valid"]:
        raise ValueError("Cannot approve: " + " | ".join(validation["errors"]))
    with connect(db_path) as conn:
        conn.execute(
            """UPDATE registration_requests SET status=?,advisor_note=?,decided_at=?,decided_by_user_id=?,policy_override=?
               WHERE id=?""", (decision, advisor_note, utc_now(), actor_user_id, int(policy_override), request_id)
        )
        audit(conn, actor_user_id, "decide_registration", "registration_request", request_id,
              {"decision": decision, "override": policy_override, "note": advisor_note})


# ---------- Advising notes and audits ----------

def add_advising_note(actor_user_id: int, student_id: int, note_text: str, visible_to_student: bool = False,
                     db_path: Path | str = DB_PATH) -> int:
    if not note_text.strip(): raise ValueError("Note cannot be empty.")
    with connect(db_path) as conn:
        nid = conn.execute("INSERT INTO advising_notes(student_id,advisor_user_id,note_text,visible_to_student,created_at) VALUES(?,?,?,?,?)",
                           (student_id, actor_user_id, note_text.strip(), int(visible_to_student), utc_now())).lastrowid
        audit(conn, actor_user_id, "add_advising_note", "student", student_id, {"visible": visible_to_student})
        return int(nid)


def list_advising_notes(student_id: int, student_view: bool = False, db_path: Path | str = DB_PATH) -> list[dict[str, Any]]:
    q = """SELECT n.*,u.full_name AS advisor_name FROM advising_notes n JOIN users u ON u.id=n.advisor_user_id
           WHERE n.student_id=?"""
    if student_view: q += " AND n.visible_to_student=1"
    q += " ORDER BY n.id DESC"
    with connect(db_path) as conn:
        return rows_to_dicts(conn.execute(q, (student_id,)).fetchall())


def graduation_audit(student_id: int, db_path: Path | str = DB_PATH) -> dict[str, Any]:
    student = get_student(student_id, db_path)
    passed = passed_course_codes(student_id, db_path)
    req = get_university_requirements(db_path)
    mandatory = {r["item_code"] for r in list_curriculum_plan(student["curriculum_id"], False, db_path)}
    mandatory_missing = sorted(mandatory - passed)
    zero_missing = sorted(set(req.get("zero_credit", [])) - passed)
    arabic_ok = bool(set(req.get("arabic_options", [])) & passed)
    compulsory_missing = sorted(set(req.get("compulsory_fixed", [])) - passed)
    univ_elective_completed = sorted(set(req.get("university_electives", [])) & passed)
    univ_required = int(req.get("university_elective_required_count", 3))
    group_results=[]
    for g in list_requirement_groups(student["curriculum_id"], db_path):
        candidates={c["code"] for c in g["courses"]}
        done=sorted(candidates & passed)
        with connect(db_path) as conn:
            credits = sum(float(conn.execute("SELECT credit_hours FROM courses WHERE code=?", (c,)).fetchone()[0]) for c in done)
        ok=len(done)>=g["required_count"] and credits+1e-9>=float(g["required_credits"])
        group_results.append({"code":g["code"],"name":g["name"],"required_count":g["required_count"],
                              "required_credits":g["required_credits"],"completed_courses":done,
                              "completed_count":len(done),"completed_credits":credits,"satisfied":ok})
    snap=academic_snapshot(student_id, db_path)
    checks={
        "mandatory_courses": not mandatory_missing,
        "zero_credit_requirements": not zero_missing,
        "arabic_requirement": arabic_ok,
        "university_compulsory": not compulsory_missing,
        "university_electives": len(univ_elective_completed)>=univ_required,
        "program_electives": all(x["satisfied"] for x in group_results),
        "total_credits": snap["completed_credits"]+1e-9>=snap["total_credits"],
        "minimum_gpa": snap["gpa"]>=2.0,
    }
    return {"eligible": all(checks.values()),"checks":checks,"mandatory_missing":mandatory_missing,
            "zero_credit_missing":zero_missing,"arabic_completed":arabic_ok,"compulsory_missing":compulsory_missing,
            "university_electives_completed":univ_elective_completed,"university_electives_required":univ_required,
            "elective_groups":group_results,"snapshot":snap}


def student_course_plan(student_id: int, db_path: Path | str = DB_PATH) -> list[dict[str, Any]]:
    student=get_student(student_id, db_path); passed=passed_course_codes(student_id, db_path)
    plan=list_curriculum_plan(student["curriculum_id"], True, db_path)
    groups=list_requirement_groups(student["curriculum_id"], db_path)
    slot_map={slot:g for g in groups for slot in g["slot_codes"]}
    result=[]
    for row in plan:
        item=dict(row)
        if row["is_placeholder"]:
            if row["item_code"].startswith("UC"):
                item.update(status="University compulsory requirement", eligible=True)
            elif row["item_code"].startswith("UE"):
                item.update(status="University elective requirement", eligible=True)
            else:
                g=slot_map.get(row["item_code"])
                item.update(status=g["name"] if g else "Elective requirement", eligible=True,
                            elective_options=len(g["courses"]) if g else 0)
        else:
            e=course_eligibility(student_id,row["item_code"],db_path)
            item.update(status="Completed" if row["item_code"] in passed else ("Eligible" if e["eligible"] else "Blocked"),
                        eligible=e["eligible"],errors=e["errors"],warnings=e["warnings"])
        result.append(item)
    return result


def dashboard_metrics(db_path: Path | str = DB_PATH) -> dict[str, Any]:
    with connect(db_path) as conn:
        return {
            "students": conn.execute("SELECT COUNT(*) FROM students").fetchone()[0],
            "advisors": conn.execute("SELECT COUNT(*) FROM users WHERE role='advisor' AND is_active=1").fetchone()[0],
            "faculties": conn.execute("SELECT COUNT(*) FROM faculties").fetchone()[0],
            "programs": conn.execute("SELECT COUNT(*) FROM programs WHERE active=1").fetchone()[0],
            "tracks": conn.execute("SELECT COUNT(*) FROM tracks WHERE active=1").fetchone()[0],
            "curricula": conn.execute("SELECT COUNT(*) FROM curricula WHERE active=1").fetchone()[0],
            "courses": conn.execute("SELECT COUNT(*) FROM courses WHERE active=1").fetchone()[0],
            "pending_requests": conn.execute("SELECT COUNT(*) FROM registration_requests WHERE status IN ('Submitted','Advisor Approved')").fetchone()[0],
        }


def audit_log(limit: int = 500, db_path: Path | str = DB_PATH) -> list[dict[str, Any]]:
    with connect(db_path) as conn:
        return rows_to_dicts(conn.execute(
            """SELECT a.*,u.full_name AS actor_name,u.username AS actor_username FROM audit_log a
               LEFT JOIN users u ON u.id=a.actor_user_id ORDER BY a.id DESC LIMIT ?""", (limit,)
        ).fetchall())
