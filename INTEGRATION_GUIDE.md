# NMU Advising–Timetable–Academic Warning Integration

## Architecture

The three functions share the same durable database:

- Student master and academic records: `users`, `students`, `transcript`, `registration_requests`.
- Timetable integration: `timetable_slots`, `student_timetable_enrollments`.
- Academic warning integration: `academic_warnings`.
- Traceability: `integration_sync_log` and the existing `audit_log`.

The Streamlit application provides advisor and student interfaces. `api_server.py` provides REST endpoints for an external timetable or warning application.

## Security

Temporary student passwords are converted to PBKDF2-SHA256 hashes immediately. Plain-text passwords are not included in student-master exports or synchronization logs. Every imported student is required to change the temporary password after first sign-in.

Set an API key before deploying the REST service:

```bash
export NMU_INTEGRATION_API_KEY="replace-with-a-long-random-secret"
python -m uvicorn api_server:app --host 0.0.0.0 --port 8000
```

Clients must send `X-API-Key` in the request header.

## Timetable CSV columns

`student_number, course_code, section, day_of_week, start_time, end_time, room, building, instructor, external_id`

Times must use 24-hour `HH:MM`. The course code must already exist in the academic catalog. A blank `student_number` imports a general course slot without linking a student. Final-approved registration requests can also be synchronized to timetable enrolments from the Timetable page.

## Warning rules

The initial automated rules are:

- GPA watch: cumulative GPA below 2.30 and not below probation threshold.
- Academic probation: cumulative GPA below 2.00, with severity increased by consecutive low-GPA main terms.
- Repeated course failure: two or more `F` attempts in the same course.
- Disciplinary flag: an active flag in the student profile.

Thresholds can be adjusted from the Academic Warning Centre. These are institutional configuration values and should be aligned with the approved NMU academic regulations before production use.

## Student import assignment

The supplied student cohort was initially assigned to P19 Mechatronics Engineering / C019 because the uploaded package did not contain an explicit program field. Verify and update program/curriculum assignments in the Student Advising page before operational use.
