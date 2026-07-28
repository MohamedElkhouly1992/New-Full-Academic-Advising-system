# System Specification - NMU University-Wide Academic Advising

## 1. Purpose

The system provides a single multi-program platform for student account creation, academic advising, curriculum assignment, course eligibility, registration approval, transcript maintenance, GPA monitoring, academic-standing alerts, and graduation auditing.

The packaged data covers 14 faculties, 53 study programs, 15 tracks, 63 curriculum variants, and 1,762 courses extracted and structured from the supplied NMU documents.

## 2. Organizational data model

```text
Faculty
  -> Program
      -> Track / specialization (optional)
          -> Curriculum version
              -> Semester plan
              -> Mandatory courses
              -> Elective requirement groups
              -> Course prerequisites
```

A student is assigned to one program, an optional track, one curriculum version, an admission year, and an academic advisor.

## 3. Access-control matrix

| Capability | Advisor | Student |
|---|:---:|:---:|
| View all students | Yes | No |
| Register students and create accounts | Yes | No |
| Assign faculty/program/track/curriculum | Yes | No |
| Create advisor accounts | Yes | No |
| Maintain terms and offerings | Yes | No |
| Maintain catalog and prerequisites | Yes | No |
| Add or correct transcript attempts | Yes | No |
| Approve registration | Yes | No |
| Apply documented policy override | Yes | No |
| Add private advising notes | Yes | No |
| View own profile and plan | Yes | Yes |
| Submit own registration request | No | Yes |
| View own transcript and shared notes | No restriction | Yes |
| View another student's record | Yes | No |

## 4. Core workflow

1. An advisor creates a student account.
2. The advisor selects the faculty, program, optional track, curriculum version, admission year, and assigned advisor.
3. The system links the student to the correct semester plan, elective pools, degree total, and prerequisite graph.
4. An advisor creates an academic term and publishes offerings manually or from a selected curriculum semester.
5. The student views only open offerings relevant to the assigned curriculum.
6. The student submits a proposed schedule.
7. The system validates duplicates, prerequisite completion, prior passing, curriculum membership, and credit-load limits.
8. The advisor records one of four decisions:
   - Advisor Approved
   - Final Approved
   - Returned for Revision
   - Rejected
9. At the end of the term, the advisor records grades and identifies the attempt counted in GPA.
10. Dashboards recalculate GPA, semester GPA, completed credits, remaining credits, level, probation status, progress, and graduation eligibility.

## 5. Curriculum and requirement model

Each curriculum stores:

- Program and optional track.
- Version and effective year.
- Degree credit total.
- Expected number of semesters.
- Semester-by-semester rows.
- Fixed courses and requirement placeholders.
- Program elective groups with required course count and credit count.
- Source-page ranges for auditability.

University-level requirements are stored separately so they can be applied consistently across programs while remaining configurable:

- Zero-credit requirements.
- Arabic-language alternatives.
- Fixed university compulsory courses.
- University elective pool and required count.

## 6. GPA and academic-standing model

Course quality points are:

```text
credit hours x grade points
```

Cumulative GPA is:

```text
sum of quality points / sum of GPA-counted credit hours
```

Grades such as withdrawal, incomplete, audit, and pass-only results do not contribute grade points where configured. All attempts remain in the transcript; the advisor controls which attempt is counted in GPA.

The academic snapshot reports:

- Cumulative GPA.
- Completed and remaining credits.
- Progress percentage.
- Estimated academic level.
- Probation flag below GPA 2.0.
- Consecutive main-term probation count.

## 7. Registration controls

- Main-term credit limits based on cumulative GPA.
- Summer rule allowing 9 credits or two courses.
- Prerequisite mode `ALL` or `ANY`.
- Minimum prerequisite grade.
- Duplicate-course rejection.
- Previously passed-course warning.
- Curriculum-membership warning.
- Advisor policy override with rationale.
- Traceable status and decision history.

## 8. Graduation audit

The audit evaluates the student's assigned curriculum rather than applying one universal degree structure. It checks:

- Completion of mandatory plan courses.
- Zero-credit university requirements.
- Arabic-language alternative.
- Fixed university compulsory courses.
- Required number of university electives.
- Each program-specific elective group.
- Completion of the assigned curriculum's degree-credit total.
- Cumulative GPA of at least 2.0.

## 9. Database model

Primary tables:

- `faculties`
- `programs`
- `tracks`
- `curricula`
- `courses`
- `course_prerequisites`
- `curriculum_plan`
- `requirement_groups`
- `requirement_group_courses`
- `university_requirements`
- `users`
- `students`
- `terms`
- `course_offerings`
- `transcript`
- `registration_requests`
- `registration_items`
- `advising_notes`
- `audit_log`

SQLite foreign keys are enabled. Student user accounts are linked one-to-one with student profiles.

## 10. Prototype security controls

- Salted PBKDF2-SHA256 password hashing.
- Active/inactive account control.
- Forced password-change flag.
- Role-specific navigation and operations.
- Student records resolved from the authenticated user link, not an arbitrary student ID supplied by the student.
- Audit logging of account, catalog, grade, offering, advising, and registration actions.

## 11. Data-quality controls

The packaged automated tests confirm:

- All programs have curricula.
- All curriculum variants contain non-empty plans.
- Semester sequences are complete.
- Plan credit totals match degree-credit totals.
- All plan and elective course codes resolve to catalog courses.
- Reference program totals and durations are preserved.

The source prerequisite wording is retained alongside parsed prerequisite codes to support institutional review.

## 12. Production hardening

Before institutional deployment:

- Replace SQLite with PostgreSQL.
- Integrate university SSO and multi-factor authentication.
- Separate administrator, registrar, program coordinator, advisor, auditor, and read-only roles.
- Add row-level authorization in a service/API layer.
- Add timetable-conflict, co-requisite, capacity, wait-list, and section-locking controls.
- Integrate official student, finance, identity, and learning-management systems.
- Add transfer-credit, equivalency, substitution, leave, and readmission workflows.
- Establish backups, disaster recovery, retention schedules, and encryption standards.
- Perform accessibility, privacy, penetration, and load testing.
