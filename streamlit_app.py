from __future__ import annotations

from datetime import date
from typing import Any

import pandas as pd
import streamlit as st

import database as db
import integrations as integ

st.set_page_config(page_title="NMU Academic Advising", page_icon="🎓", layout="wide")
db.initialize_database()
integ.initialize_integration_tables()

st.markdown(
    """
    <style>
    :root { --nmu:#8f1d2c; --ink:#172033; --soft:#f5f7fb; }
    .stApp { background: #f7f8fb; }
    .block-container { padding-top: 1.2rem; padding-bottom: 2rem; }
    .nmu-hero { background:linear-gradient(135deg,#67131f,#a5293b); color:white; padding:1.1rem 1.4rem;
                border-radius:16px; margin-bottom:1rem; box-shadow:0 8px 28px rgba(91,17,28,.18); }
    .nmu-hero h1 { margin:0; font-size:1.65rem; }
    .nmu-hero p { margin:.3rem 0 0; opacity:.9; }
    .metric-card { background:white; border:1px solid #e7e9ef; border-radius:14px; padding:1rem; }
    div[data-testid="stMetric"] { background:white; border:1px solid #e7e9ef; border-radius:14px; padding:.8rem; }
    .status-ok { color:#137333; font-weight:700; }
    .status-bad { color:#b3261e; font-weight:700; }
    </style>
    """,
    unsafe_allow_html=True,
)


def hero(title: str, subtitle: str) -> None:
    st.markdown(f'<div class="nmu-hero"><h1>{title}</h1><p>{subtitle}</p></div>', unsafe_allow_html=True)


def df_show(rows: list[dict[str, Any]], columns: dict[str, str] | None = None, height: int = 420) -> None:
    if not rows:
        st.info("No records available.")
        return
    frame = pd.DataFrame(rows)
    if columns:
        existing = [c for c in columns if c in frame.columns]
        frame = frame[existing].rename(columns=columns)
    st.dataframe(frame, width="stretch", hide_index=True, height=height)


def user_state() -> dict[str, Any] | None:
    uid = st.session_state.get("user_id")
    if not uid:
        return None
    return db.get_user(uid)


def logout() -> None:
    for key in list(st.session_state):
        del st.session_state[key]
    st.rerun()


def login_page() -> None:
    hero("New Mansoura University", "University-wide academic advising and controlled course registration")
    left, center, right = st.columns([1, 1.25, 1])
    with center:
        st.subheader("Sign in")
        with st.form("login"):
            username = st.text_input("Username")
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Sign in", width="stretch")
        if submitted:
            user = db.authenticate(username, password)
            if user:
                st.session_state.user_id = user["id"]
                st.rerun()
            st.error("Invalid username, password, or inactive account.")
        with st.expander("Demo credentials"):
            st.code("Advisor: advisor@nmu.edu.eg / Advisor@123\nStudent: 20260001 / Student@123")
        st.caption("53 programs • 14 faculties • 15 tracks • 1,700+ catalog courses")


def account_page(user: dict[str, Any]) -> None:
    hero("Account Security", "Change your password and review account details")
    st.write({"Username": user["username"], "Role": user["role"], "Name": user["full_name"], "Email": user.get("email")})
    with st.form("change_password"):
        current = st.text_input("Current password", type="password")
        new = st.text_input("New password", type="password")
        confirm = st.text_input("Confirm new password", type="password")
        save = st.form_submit_button("Change password")
    if save:
        if new != confirm:
            st.error("The new passwords do not match.")
        else:
            try:
                db.change_own_password(user["id"], current, new)
                st.success("Password changed.")
            except Exception as exc:
                st.error(str(exc))


# ---------------- Advisor pages ----------------

def advisor_overview() -> None:
    hero("Advisor Dashboard", "University-wide coverage, academic workload, and registration control")
    m = db.dashboard_metrics()
    cols = st.columns(4)
    for col, key, label in zip(cols, ["faculties", "programs", "tracks", "curricula"], ["Faculties", "Programs", "Tracks", "Curricula"]):
        col.metric(label, m[key])
    cols = st.columns(4)
    for col, key, label in zip(cols, ["courses", "students", "advisors", "pending_requests"], ["Catalog courses", "Students", "Advisors", "Pending requests"]):
        col.metric(label, m[key])
    st.subheader("Program coverage")
    df_show(db.list_programs(), {
        "faculty_name": "Faculty", "code": "Program code", "name": "Program",
        "track_count": "Tracks", "curriculum_count": "Curricula", "source_start_page": "Vol. 4 start page"
    }, 520)


def program_select(prefix: str, include_curriculum: bool = True):
    faculties = db.list_faculties()
    fac_map = {f"{x['code']} — {x['name']}": x for x in faculties}
    fac_label = st.selectbox("Faculty", list(fac_map), key=f"{prefix}_faculty")
    faculty = fac_map[fac_label]
    programs = db.list_programs(faculty["id"])
    prog_map = {f"{x['code']} — {x['name']}": x for x in programs}
    prog_label = st.selectbox("Program", list(prog_map), key=f"{prefix}_program")
    program = prog_map[prog_label]
    tracks = db.list_tracks(program["id"])
    track = None
    if tracks:
        tr_map = {x["name"]: x for x in tracks}
        tr_label = st.selectbox("Track", list(tr_map), key=f"{prefix}_track")
        track = tr_map[tr_label]
    curricula = db.list_curricula(program["id"], track["id"] if track else None)
    if track is None:
        curricula = [x for x in curricula if x["track_id"] is None]
    curriculum = None
    if include_curriculum:
        cur_map = {f"{x['version_name']} — {x['total_credits']:g} CH": x for x in curricula}
        if cur_map:
            cur_label = st.selectbox("Curriculum", list(cur_map), key=f"{prefix}_curriculum")
            curriculum = cur_map[cur_label]
    return faculty, program, track, curriculum


def advisor_students(user: dict[str, Any]) -> None:
    hero("Student Registration", "Create limited student accounts and assign the correct program, track, and curriculum")
    tab1, tab2 = st.tabs(["Register student", "Student directory"])
    with tab1:
        c1, c2 = st.columns(2)
        with c1:
            _, program, track, curriculum = program_select("new_student")
        with c2:
            advisors = db.list_users("advisor")
            advisor_map = {f"{a['full_name']} ({a['username']})": a["id"] for a in advisors}
            with st.form("new_student_form"):
                number = st.text_input("Student number")
                name = st.text_input("Full name")
                email = st.text_input("Email")
                phone = st.text_input("Phone")
                year = st.number_input("Admission year", min_value=2020, max_value=2100, value=date.today().year)
                assigned = st.selectbox("Assigned advisor", list(advisor_map))
                password = st.text_input("Temporary password", type="password", value="Student@123")
                submit = st.form_submit_button("Create student account", width="stretch")
            if submit:
                try:
                    sid = db.create_student_account(
                        user["id"], number, password, name, email, phone, int(year), program["id"],
                        track["id"] if track else None, curriculum["id"], advisor_map[assigned]
                    )
                    st.success(f"Student account created. Internal student ID: {sid}")
                except Exception as exc:
                    st.error(str(exc))
    with tab2:
        students = db.list_students()
        df_show(students, {
            "student_number": "Student no.", "full_name": "Name", "faculty_name": "Faculty",
            "program_name": "Program", "track_name": "Track", "advisor_name": "Advisor",
            "gpa": "GPA", "completed_credits": "Completed CH", "progress_percent": "Progress %",
            "academic_status": "Status", "account_active": "Account active"
        }, 560)


def student_picker(key: str = "student_picker") -> dict[str, Any] | None:
    students = db.list_students()
    if not students:
        st.info("No students are registered.")
        return None
    mapping = {f"{s['student_number']} — {s['full_name']} — {s['program_name']}": s for s in students}
    label = st.selectbox("Select student", list(mapping), key=key)
    return db.get_student(mapping[label]["id"])


def advisor_student_record(user: dict[str, Any]) -> None:
    hero("Academic Advising Workspace", "Review progress, transcript, requirements, registration readiness, and advising notes")
    student = student_picker("advising_student")
    if not student:
        return
    snap = db.academic_snapshot(student["id"])
    st.caption(f"{student['faculty_name']} • {student['program_name']}" + (f" • {student['track_name']}" if student.get("track_name") else ""))
    cols = st.columns(5)
    cols[0].metric("GPA", f"{snap['gpa']:.3f}")
    cols[1].metric("Completed", f"{snap['completed_credits']:g} CH")
    cols[2].metric("Remaining", f"{snap['remaining_credits']:g} CH")
    cols[3].metric("Progress", f"{snap['progress_percent']:.1f}%")
    cols[4].metric("Academic level", snap["level"])
    if snap["probation"]:
        st.warning(f"Academic probation: {snap['consecutive_probation_terms']} consecutive main term(s) below 2.0.")

    profile_tab, plan_tab, transcript_tab, audit_tab, notes_tab = st.tabs([
        "Profile", "Study plan", "Transcript", "Graduation audit", "Advising notes"
    ])
    with profile_tab:
        c1, c2 = st.columns(2)
        with c1:
            st.write({
                "Student number": student["student_number"], "Name": student["full_name"],
                "Email": student.get("email"), "Phone": student.get("phone"),
                "Admission year": student["admission_year"], "Academic status": student["academic_status"],
                "Advisor": student.get("advisor_name"), "Curriculum": student["version_name"],
                "Degree credits": student["total_credits"]
            })
        with c2:
            advisors = db.list_users("advisor")
            amap = {a["full_name"]: a["id"] for a in advisors}
            current = next((k for k, v in amap.items() if v == student.get("assigned_advisor_user_id")), list(amap)[0])
            with st.form("edit_student"):
                email = st.text_input("Email", value=student.get("email") or "")
                phone = st.text_input("Phone", value=student.get("phone") or "")
                status = st.selectbox("Academic status", ["Active", "Probation", "Suspended", "Graduated", "Withdrawn"],
                                      index=["Active", "Probation", "Suspended", "Graduated", "Withdrawn"].index(student["academic_status"]) if student["academic_status"] in ["Active", "Probation", "Suspended", "Graduated", "Withdrawn"] else 0)
                advisor_name = st.selectbox("Assigned advisor", list(amap), index=list(amap).index(current))
                notes = st.text_area("Profile notes", value=student.get("profile_notes") or "")
                save = st.form_submit_button("Save profile")
            if save:
                db.update_student(user["id"], student["id"], {"email": email, "phone": phone, "academic_status": status,
                                                               "assigned_advisor_user_id": amap[advisor_name], "profile_notes": notes})
                st.success("Profile updated.")
                st.rerun()
    with plan_tab:
        plan = db.student_course_plan(student["id"])
        semester_options = sorted({x["semester"] for x in plan if x["semester"] is not None})
        sem_filter = st.multiselect("Semester filter", semester_options, default=semester_options)
        filtered = [x for x in plan if x["semester"] in sem_filter]
        df_show(filtered, {
            "semester": "Semester", "item_code": "Code/slot", "item_name": "Course or requirement",
            "credit_hours": "CH", "ects": "ECTS", "status": "Status", "source_page": "Vol. 4 page"
        }, 560)
        with st.expander("Elective groups and approved options"):
            groups = db.list_requirement_groups(student["curriculum_id"])
            for g in groups:
                st.markdown(f"**{g['name']}** — select {g['required_count']} course(s), {g['required_credits']:g} CH")
                st.write(", ".join(f"{c['code']} {c['name']}" for c in g["courses"]) or "No extracted options; advisor configuration required.")
    with transcript_tab:
        records = db.transcript_records(student["id"])
        df_show(records, {
            "term_name": "Term", "course_code": "Code", "name": "Course", "credit_hours": "CH",
            "grade": "Grade", "numeric_mark": "Mark", "attempt_no": "Attempt", "counts_in_gpa": "Counts in GPA"
        })
        st.subheader("Add transcript attempt")
        terms = db.list_terms()
        term_map = {x["name"]: x["id"] for x in terms}
        course_search = st.text_input("Find course", key="grade_course_search")
        courses = db.list_courses(course_search, limit=200)
        course_map = {f"{x['code']} — {x['name']}": x["code"] for x in courses}
        if course_map:
            with st.form("add_grade"):
                term_label = st.selectbox("Term", ["No term"] + list(term_map))
                course_label = st.selectbox("Course", list(course_map))
                grade = st.selectbox("Grade", list(db.GRADE_POINTS))
                mark = st.number_input("Numeric mark", min_value=0.0, max_value=100.0, value=0.0)
                count_gpa = st.checkbox("Count this attempt in GPA", value=True)
                note = st.text_input("Advisor note")
                add = st.form_submit_button("Add grade")
            if add:
                try:
                    db.add_transcript_record(user["id"], student["id"], term_map.get(term_label), course_map[course_label],
                                             grade, mark, count_gpa, note)
                    st.success("Transcript attempt added.")
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))
    with audit_tab:
        audit = db.graduation_audit(student["id"])
        if audit["eligible"]:
            st.success("Graduation requirements satisfied.")
        else:
            st.warning("Graduation requirements are not yet satisfied.")
        checks = [{"Requirement": k.replace("_", " ").title(), "Satisfied": v} for k, v in audit["checks"].items()]
        df_show(checks, height=320)
        c1, c2 = st.columns(2)
        with c1:
            st.markdown("**Missing mandatory courses**")
            st.write(", ".join(audit["mandatory_missing"]) or "None")
            st.markdown("**Missing university compulsory courses**")
            st.write(", ".join(audit["compulsory_missing"]) or "None")
        with c2:
            st.markdown("**Missing zero-credit requirements**")
            st.write(", ".join(audit["zero_credit_missing"]) or "None")
            st.markdown("**University electives completed**")
            st.write(", ".join(audit["university_electives_completed"]) or "None")
        df_show(audit["elective_groups"], {
            "name": "Elective group", "required_count": "Required count", "completed_count": "Completed count",
            "required_credits": "Required CH", "completed_credits": "Completed CH", "satisfied": "Satisfied"
        })
    with notes_tab:
        df_show(db.list_advising_notes(student["id"]), {
            "created_at": "Date", "advisor_name": "Advisor", "note_text": "Note", "visible_to_student": "Student visible"
        }, 350)
        with st.form("add_note"):
            text = st.text_area("New advising note")
            visible = st.checkbox("Visible to student")
            add = st.form_submit_button("Save note")
        if add:
            try:
                db.add_advising_note(user["id"], student["id"], text, visible)
                st.success("Advising note saved.")
                st.rerun()
            except Exception as exc:
                st.error(str(exc))


def advisor_requests(user: dict[str, Any]) -> None:
    hero("Registration Approval", "Review student schedules, prerequisite checks, credit limits, and documented overrides")
    requests = db.list_registration_requests()
    df_show(requests, {
        "id": "Request", "student_number": "Student no.", "full_name": "Student", "program_name": "Program",
        "term_name": "Term", "status": "Status", "course_count": "Courses", "total_credits": "CH", "submitted_at": "Submitted"
    }, 430)
    if not requests:
        return
    mapping = {f"#{r['id']} — {r['student_number']} — {r['status']}": r["id"] for r in requests}
    selected = st.selectbox("Open request", list(mapping))
    req = db.get_registration_request(mapping[selected])
    df_show(req["items"], {"course_code": "Code", "name": "Course", "credit_hours": "CH", "status": "Item status"}, 280)
    validation = db.validate_registration(req["student_id"], req["term_id"], [x["course_code"] for x in req["items"]])
    if validation["errors"]:
        st.error("\n".join(validation["errors"]))
    if validation["warnings"]:
        st.warning("\n".join(validation["warnings"]))
    with st.form("decision"):
        decision = st.selectbox("Decision", ["Advisor Approved", "Final Approved", "Returned for Revision", "Rejected"])
        note = st.text_area("Advisor decision note")
        override = st.checkbox("Apply documented policy override")
        submit = st.form_submit_button("Record decision")
    if submit:
        try:
            db.decide_registration_request(user["id"], req["id"], decision, note, override)
            st.success("Decision recorded.")
            st.rerun()
        except Exception as exc:
            st.error(str(exc))


def advisor_terms(user: dict[str, Any]) -> None:
    hero("Terms and Course Offerings", "Open registration periods and publish offerings by curriculum semester")
    tab1, tab2 = st.tabs(["Academic terms", "Course offerings"])
    with tab1:
        df_show(db.list_terms(), {
            "name": "Term", "academic_year": "Academic year", "term_type": "Type", "is_active": "Active",
            "registration_open": "Registration opens", "registration_close": "Registration closes"
        }, 320)
        with st.form("new_term"):
            year = st.text_input("Academic year", value=f"{date.today().year}/{date.today().year+1}")
            term_type = st.selectbox("Term type", ["Fall", "Spring", "Summer"])
            name = st.text_input("Term name", value=f"Fall {date.today().year}/{date.today().year+1}")
            active = st.checkbox("Set as active term")
            add = st.form_submit_button("Create term")
        if add:
            try:
                db.create_term(user["id"], {"academic_year": year, "term_type": term_type, "name": name, "is_active": active})
                st.success("Term created.")
                st.rerun()
            except Exception as exc:
                st.error(str(exc))
        terms = db.list_terms()
        if terms:
            tmap = {x["name"]: x["id"] for x in terms}
            label = st.selectbox("Set active term", list(tmap), key="set_active_term")
            if st.button("Activate selected term"):
                db.set_active_term(user["id"], tmap[label]); st.success("Active term updated."); st.rerun()
    with tab2:
        terms = db.list_terms()
        if not terms:
            st.info("Create an academic term first.")
            return
        tmap = {x["name"]: x for x in terms}
        tlabel = st.selectbox("Term", list(tmap), key="offering_term")
        term = tmap[tlabel]
        df_show(db.list_offerings(term["id"]), {
            "course_code": "Code", "name": "Course", "section": "Section", "credit_hours": "CH",
            "instructor": "Instructor", "capacity": "Capacity", "restricted_program_name": "Program restriction", "is_open": "Open"
        }, 420)
        st.subheader("Publish a curriculum semester")
        _, _, _, curriculum = program_select("publish")
        semester = st.number_input("Study-plan semester", min_value=1, max_value=max(1, int(curriculum["duration_semesters"])), value=1)
        section = st.text_input("Section", value="A", key="publish_section")
        if st.button("Publish all mandatory courses in this semester"):
            count = db.publish_semester_offerings(user["id"], term["id"], curriculum["id"], int(semester), section)
            st.success(f"Published {count} course offering(s).")
            st.rerun()
        st.subheader("Add an individual offering")
        search = st.text_input("Search course", key="offering_course_search")
        courses = db.list_courses(search, limit=200)
        cmap = {f"{c['code']} — {c['name']}": c["code"] for c in courses}
        programs = db.list_programs()
        pmap = {"All programs": None, **{p["name"]: p["id"] for p in programs}}
        if cmap:
            with st.form("add_offering"):
                course_label = st.selectbox("Course", list(cmap))
                sec = st.text_input("Section", value="A")
                instructor = st.text_input("Instructor")
                capacity = st.number_input("Capacity", min_value=0, value=0)
                restriction = st.selectbox("Program restriction", list(pmap))
                add = st.form_submit_button("Add offering")
            if add:
                db.add_offering(user["id"], term["id"], cmap[course_label], sec, instructor,
                                int(capacity) or None, pmap[restriction])
                st.success("Offering added.")
                st.rerun()


def advisor_catalog(user: dict[str, Any]) -> None:
    hero("Academic Catalog", "Browse all faculties, programs, tracks, curriculum versions, courses, and prerequisite relationships")
    programs_tab, plan_tab, courses_tab, prereq_tab = st.tabs(["Programs", "Curriculum viewer", "Courses", "Prerequisites"])
    with programs_tab:
        df_show(db.list_programs(), {
            "faculty_name": "Faculty", "code": "Code", "name": "Program", "track_count": "Tracks",
            "curriculum_count": "Curricula", "source_start_page": "Vol. 4 start", "source_end_page": "Vol. 4 end"
        }, 570)
    with plan_tab:
        _, program, track, curriculum = program_select("catalog_view")
        st.write({"Program": program["name"], "Track": track["name"] if track else "No track",
                  "Curriculum": curriculum["version_name"], "Total credits": curriculum["total_credits"],
                  "Duration": curriculum["duration_semesters"]})
        df_show(db.list_curriculum_plan(curriculum["id"]), {
            "semester": "Semester", "item_code": "Code/slot", "item_name": "Course/requirement",
            "credit_hours": "CH", "ects": "ECTS", "is_placeholder": "Requirement slot", "source_page": "Vol. 4 page"
        }, 520)
    with courses_tab:
        search = st.text_input("Search by code or title", key="catalog_course_search")
        rows = db.list_courses(search, limit=1000)
        df_show(rows, {
            "code": "Code", "name": "Course", "credit_hours": "CH", "ects": "ECTS",
            "department_code": "Department", "prerequisite_raw": "Prerequisite", "source_page": "Vol. 3 page"
        }, 580)
    with prereq_tab:
        search = st.text_input("Search prerequisite map", key="prereq_search")
        df_show(db.list_prerequisites(search), {
            "course_code": "Course", "course_name": "Course name", "prerequisite_code": "Prerequisite",
            "prerequisite_name": "Prerequisite name", "minimum_grade": "Minimum grade", "prerequisite_mode": "Rule"
        }, 560)
        with st.expander("Edit prerequisite"):
            courses = db.list_courses(limit=5000)
            cmap = {f"{c['code']} — {c['name']}": c["code"] for c in courses}
            with st.form("set_prereq"):
                course = st.selectbox("Course", list(cmap))
                prereq = st.selectbox("Prerequisite", list(cmap))
                min_grade = st.selectbox("Minimum grade", ["D", "C", "C+", "B", "P"])
                save = st.form_submit_button("Save prerequisite")
            if save:
                try:
                    db.set_prerequisite(user["id"], cmap[course], cmap[prereq], min_grade)
                    st.success("Prerequisite saved.")
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))


def advisor_accounts(user: dict[str, Any]) -> None:
    hero("Accounts and Audit", "Manage advisor accounts, student access, password resets, and traceable changes")
    accounts_tab, audit_tab = st.tabs(["Accounts", "Audit log"])
    with accounts_tab:
        users = db.list_users()
        df_show(users, {
            "id": "ID", "username": "Username", "role": "Role", "full_name": "Name", "email": "Email",
            "is_active": "Active", "must_change_password": "Change required", "created_at": "Created"
        }, 430)
        c1, c2 = st.columns(2)
        with c1:
            st.subheader("Create advisor")
            with st.form("create_advisor"):
                username = st.text_input("Username/email")
                name = st.text_input("Full name")
                email = st.text_input("Email", key="new_advisor_email")
                password = st.text_input("Temporary password", type="password", value="Advisor@123")
                create = st.form_submit_button("Create advisor")
            if create:
                try:
                    db.create_advisor(user["id"], username, password, name, email)
                    st.success("Advisor account created.")
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))
        with c2:
            st.subheader("Reset or activate account")
            umap = {f"{u['id']} — {u['username']} — {u['full_name']}": u for u in users}
            label = st.selectbox("Account", list(umap))
            selected = umap[label]
            new_password = st.text_input("New temporary password", type="password", value="ChangeMe@123")
            b1, b2 = st.columns(2)
            if b1.button("Reset password"):
                db.reset_user_password(user["id"], selected["id"], new_password); st.success("Password reset.")
            if b2.button("Toggle active status"):
                db.set_user_active(user["id"], selected["id"], not bool(selected["is_active"])); st.success("Account status updated."); st.rerun()
    with audit_tab:
        df_show(db.audit_log(), {
            "created_at": "Date", "actor_name": "Actor", "actor_username": "Username", "action": "Action",
            "entity_type": "Entity", "entity_id": "Entity ID", "details_json": "Details"
        }, 620)




# ---------------- Integration, timetable, and warning pages ----------------

def advisor_integration_hub(user: dict[str, Any]) -> None:
    hero("Integration Hub", "Merge student records and connect the advising, timetable, and academic-warning systems")
    merge_tab, settings_tab, logs_tab = st.tabs(["Student master merge", "System links", "Synchronization log"])
    with merge_tab:
        st.info("Uploaded passwords are hashed immediately. Plain-text passwords are not stored in export files or synchronization logs.")
        left, right = st.columns(2)
        with left:
            _, program, track, curriculum = program_select("bulk_import")
        with right:
            advisors = db.list_users("advisor")
            advisor_map = {f"{a['full_name']} ({a['username']})": a['id'] for a in advisors}
            assigned_label = st.selectbox("Default advisor", list(advisor_map), key="bulk_advisor")
            update_existing = st.checkbox("Update matching existing students", value=True)
            reset_existing = st.checkbox("Reset passwords for matching students", value=False)
        uploaded = st.file_uploader("Upload CSV", type=["csv"], key="student_master_csv")
        st.caption("Required columns: password, student_number, full_name. Arabic aliases الرقم الاكاديمى and إسم الطالب are also accepted.")
        template = pd.DataFrame([{
            "password": "Temporary@123", "student_number": "222101000", "full_name": "اسم الطالب",
            "admission_year": 2022, "email": "", "phone": ""
        }])
        st.download_button("Download student-import template", template.to_csv(index=False).encode("utf-8-sig"),
                           "student_import_template.csv", "text/csv")
        if uploaded is not None:
            try:
                frame = pd.read_csv(uploaded, dtype=str).fillna("")
                st.dataframe(frame.drop(columns=["password"], errors="ignore"), width="stretch", hide_index=True)
                if st.button("Merge student database", type="primary"):
                    result = integ.bulk_upsert_students(
                        user["id"], frame.to_dict("records"), program["id"], curriculum["id"],
                        advisor_map[assigned_label], track["id"] if track else None, update_existing, reset_existing
                    )
                    st.success(f"Created {result['created']}, updated {result['updated']}, skipped {result['skipped']}.")
                    if result["errors"]:
                        st.error(f"{len(result['errors'])} row(s) could not be imported.")
                        st.dataframe(pd.DataFrame(result["errors"]), width="stretch", hide_index=True)
            except Exception as exc:
                st.error(str(exc))
        st.subheader("Current student master")
        master = integ.public_student_master()
        df_show(master, {
            "student_number": "Academic ID", "full_name": "Student", "admission_year": "Admission year",
            "faculty_name": "Faculty", "program_name": "Program", "academic_status": "Status", "advisor_name": "Advisor"
        }, 420)
        if master:
            st.download_button("Export student master", pd.DataFrame(master).to_csv(index=False).encode("utf-8-sig"),
                               "student_master.csv", "text/csv")
        with st.expander("Correct an imported program/curriculum assignment"):
            students = db.list_students()
            student_map = {f"{x['student_number']} — {x['full_name']} — {x['program_name']}": x for x in students}
            selected_label = st.selectbox("Student", list(student_map), key="reassign_student")
            _, new_program, new_track, new_curriculum = program_select("reassign_program")
            if st.button("Apply new academic assignment"):
                selected = student_map[selected_label]
                db.update_student(user["id"], selected["id"], {
                    "program_id": new_program["id"],
                    "track_id": new_track["id"] if new_track else None,
                    "curriculum_id": new_curriculum["id"],
                })
                st.success("Student program and curriculum updated.")
                st.rerun()
    with settings_tab:
        st.markdown("**REST API linkage**")
        st.code("python -m uvicorn api_server:app --host 0.0.0.0 --port 8000")
        st.write({
            "Student master": "GET /api/students",
            "Student timetable": "GET /api/students/{student_number}/timetable",
            "Student warnings": "GET /api/students/{student_number}/warnings",
            "Timetable import": "POST /api/timetable/import",
            "Warning recalculation": "POST /api/warnings/recalculate",
        })
        st.warning("Set NMU_INTEGRATION_API_KEY in the deployment environment before exposing the API.")
        with st.form("integration_urls"):
            tt_url = st.text_input("External timetable-system URL", value=integ.get_setting("timetable_url"))
            warn_url = st.text_input("External warning-system URL", value=integ.get_setting("warning_url"))
            save = st.form_submit_button("Save system links")
        if save:
            integ.set_setting("timetable_url", tt_url.strip())
            integ.set_setting("warning_url", warn_url.strip())
            st.success("Integration links saved.")
    with logs_tab:
        logs = integ.list_sync_log()
        df_show(logs, {
            "created_at": "Date", "system_name": "System", "direction": "Direction", "operation": "Operation",
            "status": "Status", "row_count": "Rows", "message": "Message"
        }, 580)
        if logs:
            st.download_button("Export synchronization log", pd.DataFrame(logs).to_csv(index=False).encode("utf-8-sig"),
                               "integration_sync_log.csv", "text/csv")


def advisor_timetable(user: dict[str, Any]) -> None:
    hero("Timetable Integration", "Import the institutional timetable, link enrolments, and detect student conflicts")
    terms = db.list_terms()
    if not terms:
        st.info("Create an academic term first.")
        return
    term_map = {t["name"]: t["id"] for t in terms}
    term_label = st.selectbox("Term", list(term_map), key="tt_term")
    term_id = term_map[term_label]
    import_tab, schedule_tab, student_tab = st.tabs(["Import timetable", "Published schedule", "Student timetable & conflicts"])
    with import_tab:
        st.download_button("Download timetable CSV template", integ.timetable_csv_template(),
                           "timetable_import_template.csv", "text/csv")
        uploaded = st.file_uploader("Upload timetable CSV", type=["csv"], key="tt_upload")
        if uploaded is not None:
            try:
                frame = pd.read_csv(uploaded, dtype=str).fillna("")
                st.dataframe(frame, width="stretch", hide_index=True)
                if st.button("Import timetable and enrolments", type="primary"):
                    result = integ.upsert_timetable_rows(user["id"], term_id, frame.to_dict("records"))
                    st.success(f"Imported/updated {result['slots']} timetable slots and {result['enrollments']} student enrolments.")
                    if result["errors"]:
                        st.dataframe(pd.DataFrame(result["errors"]), width="stretch", hide_index=True)
            except Exception as exc:
                st.error(str(exc))
        if st.button("Synchronize final-approved registrations"):
            count = integ.sync_enrollments_from_approved_requests(term_id)
            st.success(f"Synchronized {count} approved registration item(s).")
    with schedule_tab:
        slots = integ.list_timetable_slots(term_id)
        df_show(slots, {
            "course_code": "Course", "course_name": "Course name", "section": "Section",
            "day_of_week": "Day", "start_time": "Start", "end_time": "End", "room": "Room",
            "building": "Building", "instructor": "Instructor", "source_system": "Source"
        }, 560)
        if slots:
            st.download_button("Export term schedule", pd.DataFrame(slots).to_csv(index=False).encode("utf-8-sig"),
                               f"timetable_{term_id}.csv", "text/csv")
    with student_tab:
        student = student_picker("tt_student")
        if student:
            rows = integ.get_student_timetable(student["id"], term_id)
            conflicts = integ.timetable_conflicts(student["id"], term_id)
            if conflicts:
                st.error(f"Detected {len(conflicts)} timetable conflict(s).")
                st.dataframe(pd.DataFrame(conflicts), width="stretch", hide_index=True)
            else:
                st.success("No timetable conflicts detected in the linked schedule.")
            df_show(rows, {
                "course_code": "Course", "course_name": "Course name", "section": "Section", "day_of_week": "Day",
                "start_time": "Start", "end_time": "End", "room": "Room", "building": "Building",
                "instructor": "Instructor", "enrollment_source": "Enrolment source"
            }, 460)
            if rows:
                st.download_button("Export selected student timetable", pd.DataFrame(rows).to_csv(index=False).encode("utf-8-sig"),
                                   f"timetable_{student['student_number']}.csv", "text/csv")


def advisor_warnings(user: dict[str, Any]) -> None:
    hero("Academic Warning Centre", "Generate, review, acknowledge, and export rule-based academic warnings")
    metrics = integ.warning_metrics()
    cols = st.columns(4)
    cols[0].metric("Open warnings", metrics["open"])
    cols[1].metric("Critical", metrics["critical"])
    cols[2].metric("High", metrics["high"])
    cols[3].metric("Affected students", metrics["students"])
    with st.expander("Warning-rule settings", expanded=True):
        c1, c2, c3 = st.columns(3)
        watch = c1.number_input("GPA watch threshold", min_value=0.0, max_value=4.0, value=2.30, step=0.05)
        probation = c2.number_input("Probation threshold", min_value=0.0, max_value=4.0, value=2.00, step=0.05)
        repeated = c3.number_input("Repeated F attempts", min_value=1, max_value=10, value=2)
        if st.button("Recalculate all academic warnings", type="primary"):
            result = integ.recalculate_all_warnings({
                "gpa_watch": watch, "probation": probation, "repeated_failure_attempts": repeated
            })
            st.success(f"Evaluated {result['students']} students; {result['active_rules_triggered']} active rule trigger(s).")
            st.rerun()
    status_filter = st.selectbox("Status filter", ["Open", "Acknowledged", "Resolved", "Dismissed", "All"])
    warnings = integ.list_warnings(status=None if status_filter == "All" else status_filter)
    df_show(warnings, {
        "id": "ID", "student_number": "Academic ID", "full_name": "Student", "warning_level": "Level",
        "title": "Warning", "details": "Details", "metric_value": "Value", "threshold_value": "Threshold",
        "status": "Status", "detected_at": "Detected"
    }, 560)
    if warnings:
        st.download_button("Export warning register", pd.DataFrame(warnings).to_csv(index=False).encode("utf-8-sig"),
                           "academic_warnings.csv", "text/csv")
        warning_map = {f"#{w['id']} — {w['student_number']} — {w['title']}": w["id"] for w in warnings}
        c1, c2 = st.columns(2)
        selected = c1.selectbox("Warning record", list(warning_map))
        new_status = c2.selectbox("New status", ["Open", "Acknowledged", "Resolved", "Dismissed"])
        if st.button("Update warning status"):
            integ.set_warning_status(user["id"], warning_map[selected], new_status)
            st.success("Warning status updated.")
            st.rerun()


def student_timetable_page(student: dict[str, Any]) -> None:
    hero("My Timetable", "Your linked timetable from approved registration and the institutional timetable system")
    terms = db.list_terms()
    if not terms:
        st.info("No academic term is configured.")
        return
    active = db.get_active_term()
    default_index = next((i for i, t in enumerate(terms) if active and t["id"] == active["id"]), 0)
    term = st.selectbox("Term", terms, index=default_index, format_func=lambda x: x["name"], key="student_tt_term")
    rows = integ.get_student_timetable(student["id"], term["id"])
    conflicts = integ.timetable_conflicts(student["id"], term["id"])
    if conflicts:
        st.error("Your linked timetable contains a conflict. Contact your academic advisor.")
        st.dataframe(pd.DataFrame(conflicts), width="stretch", hide_index=True)
    df_show(rows, {
        "course_code": "Course", "course_name": "Course name", "section": "Section", "day_of_week": "Day",
        "start_time": "Start", "end_time": "End", "room": "Room", "building": "Building", "instructor": "Instructor"
    }, 560)
    if rows:
        st.download_button("Download my timetable", pd.DataFrame(rows).to_csv(index=False).encode("utf-8-sig"),
                           f"my_timetable_{term['id']}.csv", "text/csv")


def student_warnings_page(student: dict[str, Any]) -> None:
    hero("My Academic Warnings", "Active academic notices generated from your official advising record")
    integ.recalculate_student_warnings(student["id"])
    warnings = integ.list_warnings(student["id"])
    active = [w for w in warnings if w["status"] in {"Open", "Acknowledged"}]
    if not active:
        st.success("No active academic warnings are currently recorded.")
    else:
        for warning in active:
            if warning["warning_level"] in {"Critical", "High"}:
                st.error(f"{warning['warning_level']}: {warning['title']} — {warning['details']}")
            else:
                st.warning(f"{warning['warning_level']}: {warning['title']} — {warning['details']}")
    df_show(warnings, {
        "term_name": "Term", "warning_level": "Level", "title": "Warning", "details": "Details",
        "status": "Status", "detected_at": "Detected"
    }, 480)


# ---------------- Student pages ----------------

def student_dashboard(student: dict[str, Any]) -> None:
    hero("Student Dashboard", "Your academic standing, curriculum progress, and registration status")
    snap = db.academic_snapshot(student["id"])
    st.subheader(student["full_name"])
    st.caption(f"{student['faculty_name']} • {student['program_name']}" + (f" • {student['track_name']}" if student.get("track_name") else ""))
    cols = st.columns(5)
    cols[0].metric("GPA", f"{snap['gpa']:.3f}")
    cols[1].metric("Completed", f"{snap['completed_credits']:g} CH")
    cols[2].metric("Remaining", f"{snap['remaining_credits']:g} CH")
    cols[3].metric("Progress", f"{snap['progress_percent']:.1f}%")
    cols[4].metric("Level", snap["level"])
    st.progress(min(1.0, snap["progress_percent"] / 100))
    if snap["probation"]:
        st.warning("Your cumulative GPA is below 2.0. Contact your academic advisor before registration.")
    active = db.get_active_term()
    if active:
        load = db.maximum_credit_load(student["id"], active["term_type"])
        st.info(f"Active term: {active['name']}. Current maximum load: {load['max_credits']:g} CH. {load['reason']}")
    st.subheader("Recent registration requests")
    df_show(db.list_registration_requests(student["id"]), {
        "term_name": "Term", "status": "Status", "course_count": "Courses", "total_credits": "CH",
        "student_note": "Your note", "advisor_note": "Advisor note", "submitted_at": "Submitted"
    }, 300)


def student_plan(student: dict[str, Any]) -> None:
    hero("My Study Plan", "Curriculum courses, prerequisites, requirement slots, and elective pools")
    plan = db.student_course_plan(student["id"])
    semester_options = sorted({x["semester"] for x in plan if x["semester"] is not None})
    semester = st.selectbox("Semester", ["All"] + semester_options)
    rows = plan if semester == "All" else [x for x in plan if x["semester"] == semester]
    df_show(rows, {
        "semester": "Semester", "item_code": "Code/slot", "item_name": "Course or requirement",
        "credit_hours": "CH", "status": "Status", "source_page": "Vol. 4 page"
    }, 580)
    with st.expander("Elective pools"):
        for g in db.list_requirement_groups(student["curriculum_id"]):
            st.markdown(f"**{g['name']}** — {g['required_count']} course(s), {g['required_credits']:g} CH")
            st.write(", ".join(f"{c['code']} {c['name']}" for c in g["courses"]) or "Consult your advisor.")


def student_registration(student: dict[str, Any]) -> None:
    hero("Course Registration", "Submit a proposed schedule for advisor approval")
    term = db.get_active_term()
    if not term:
        st.info("No active academic term is configured.")
        return
    st.subheader(term["name"])
    offerings = db.list_offerings(term["id"], True, student["id"])
    relevant = [o for o in offerings if o.get("in_curriculum")]
    if not relevant:
        st.info("No open offerings from your curriculum are currently published.")
        return
    mapping = {f"{o['course_code']} — {o['name']} — {o['section']} — {o['credit_hours']:g} CH": o["course_code"] for o in relevant}
    selected = st.multiselect("Select courses", list(mapping))
    codes = [mapping[x] for x in selected]
    validation = db.validate_registration(student["id"], term["id"], codes) if codes else None
    if validation:
        st.metric("Selected credits", f"{validation['total_credits']:g} CH")
        if validation["errors"]:
            st.error("\n".join(validation["errors"]))
        if validation["warnings"]:
            st.warning("\n".join(validation["warnings"]))
    note = st.text_area("Note to academic advisor")
    if st.button("Submit registration request", disabled=not codes or not validation or not validation["valid"]):
        try:
            rid = db.submit_registration_request(student["id"], term["id"], codes, note)
            st.success(f"Registration request #{rid} submitted.")
            st.rerun()
        except Exception as exc:
            st.error(str(exc))
    st.subheader("My requests")
    df_show(db.list_registration_requests(student["id"]), {
        "id": "Request", "term_name": "Term", "status": "Status", "course_count": "Courses",
        "total_credits": "CH", "advisor_note": "Advisor note", "submitted_at": "Submitted"
    }, 320)


def student_transcript(student: dict[str, Any]) -> None:
    hero("My Transcript", "Course attempts, grades, semester GPA, and cumulative GPA")
    snap = db.academic_snapshot(student["id"])
    st.metric("Cumulative GPA", f"{snap['gpa']:.3f}")
    df_show(db.transcript_records(student["id"]), {
        "term_name": "Term", "course_code": "Code", "name": "Course", "credit_hours": "CH",
        "grade": "Grade", "numeric_mark": "Mark", "attempt_no": "Attempt", "counts_in_gpa": "Counts in GPA"
    }, 480)
    st.subheader("Semester GPA history")
    df_show(db.calculate_semester_gpas(student["id"]), {
        "name": "Term", "term_type": "Type", "academic_year": "Academic year", "ch": "GPA credits", "gpa": "GPA"
    }, 300)


def student_notes(student: dict[str, Any]) -> None:
    hero("Advising Notes", "Notes your academic advisor has shared with you")
    df_show(db.list_advising_notes(student["id"], True), {
        "created_at": "Date", "advisor_name": "Advisor", "note_text": "Note"
    }, 560)


# ---------------- Main router ----------------

user = user_state()
if not user:
    login_page()
    st.stop()

with st.sidebar:
    st.markdown("### 🎓 NMU Advising")
    st.write(user["full_name"])
    st.caption(user["role"].title())
    if user["role"] == "advisor":
        pages = ["Overview", "Students", "Student Advising", "Registration Requests", "Terms & Offerings", "Timetable", "Academic Warnings", "Integration Hub", "Academic Catalog", "Accounts & Audit", "My Account"]
    else:
        pages = ["Dashboard", "Study Plan", "Registration", "My Timetable", "Academic Warnings", "Transcript", "Advising Notes", "My Account"]
    page = st.radio("Navigation", pages)
    st.divider()
    if st.button("Sign out", width="stretch"):
        logout()

if user["must_change_password"] and page != "My Account":
    st.warning("This account is using a temporary password. Open My Account and change it before real deployment.")

if user["role"] == "advisor":
    {
        "Overview": advisor_overview,
        "Students": lambda: advisor_students(user),
        "Student Advising": lambda: advisor_student_record(user),
        "Registration Requests": lambda: advisor_requests(user),
        "Terms & Offerings": lambda: advisor_terms(user),
        "Timetable": lambda: advisor_timetable(user),
        "Academic Warnings": lambda: advisor_warnings(user),
        "Integration Hub": lambda: advisor_integration_hub(user),
        "Academic Catalog": lambda: advisor_catalog(user),
        "Accounts & Audit": lambda: advisor_accounts(user),
        "My Account": lambda: account_page(user),
    }[page]()
else:
    student = db.get_student_by_user(user["id"])
    if not student:
        st.error("This student account is not linked to a student profile.")
        st.stop()
    {
        "Dashboard": lambda: student_dashboard(student),
        "Study Plan": lambda: student_plan(student),
        "Registration": lambda: student_registration(student),
        "My Timetable": lambda: student_timetable_page(student),
        "Academic Warnings": lambda: student_warnings_page(student),
        "Transcript": lambda: student_transcript(student),
        "Advising Notes": lambda: student_notes(student),
        "My Account": lambda: account_page(user),
    }[page]()
