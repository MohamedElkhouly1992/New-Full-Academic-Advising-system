# NMU Academic Advising System - Full Multi-Program Version

A ready-to-run, role-based academic advising and controlled course-registration prototype for **all study programs represented in the supplied New Mansoura University documents**.

The package uses **Streamlit + SQLite** and includes:

- 14 faculties
- 53 study programs
- 15 tracks/specializations
- 63 curriculum variants
- 1,762 catalog courses
- Semester-by-semester study plans
- Course prerequisites
- University compulsory and elective requirements
- Program-specific elective groups
- Advisor and limited student accounts

The program and curriculum data are stored in `data/nmu_curricula.json` and seeded automatically into the local database.

## 1. Access roles

### Advisor - full application access

An advisor can:

- Register students and create their limited login accounts.
- Select the student's faculty, program, track, curriculum version, admission year, and assigned advisor.
- Create additional advisor accounts.
- View and update student academic records.
- Review GPA, completed credits, level, probation status, curriculum progress, and graduation audit.
- Add, correct, or remove transcript attempts.
- Configure academic terms and course offerings.
- Publish a complete curriculum semester as course offerings.
- Review, approve, finalize, return, or reject registration requests.
- Record a documented policy override.
- Search and maintain the course catalog and prerequisite rules.
- Add private or student-visible advising notes.
- Reset passwords, activate/deactivate accounts, and review the audit log.

### Student - limited access

A student can only:

- View their own dashboard and academic standing.
- View their assigned program, track, and study plan.
- Review course eligibility and prerequisite blocks.
- Select from open offerings and submit a registration request.
- View advisor decisions and comments.
- View their own transcript and semester GPA history.
- View advising notes explicitly shared with them.
- Change their own password.

Students cannot access another student's data, change grades, edit curricula, administer accounts, publish offerings, or approve registration.

## 2. Academic rules implemented

The rules engine includes:

- Main-semester load limits:
  - GPA `>= 3.0`: maximum `21 CH`.
  - GPA `>= 2.0 and < 3.0`: maximum `18 CH`.
  - GPA `< 2.0`: maximum `14 CH` and probation warning.
- Summer registration: up to `9 CH` or two courses, whichever is greater.
- Prerequisite validation using passed courses and minimum grades.
- Duplicate-selection and previously-passed-course warnings.
- Course-to-curriculum validation.
- Advisor override with stored rationale.
- Cumulative and semester GPA calculations.
- Completed-credit, remaining-credit, level, and progress calculations.
- Consecutive probation-term monitoring.
- Program-specific graduation auditing for:
  - Mandatory study-plan courses.
  - Zero-credit university requirements.
  - Arabic-language alternative requirement.
  - Fixed university compulsory requirements.
  - University electives.
  - Program-specific elective groups.
  - Degree credit total.
  - Minimum cumulative GPA of 2.0.

## 3. Demo accounts

| Role | Username | Password |
|---|---|---|
| Advisor | `advisor@nmu.edu.eg` | `Advisor@123` |
| Student | `20260001` | `Student@123` |

The demo student is assigned to Petroleum & Gas Engineering. Both accounts are marked for password change.

## 4. Run locally

### Windows

```powershell
cd nmu_academic_advising_system
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m streamlit run streamlit_app.py
```

Alternatively, double-click `run_app.bat` after installing the requirements.

### Linux / macOS

```bash
cd nmu_academic_advising_system
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
./run_app.sh
```

The local application normally opens at `http://localhost:8501`.

## 5. Reset the database

```bash
python reset_database.py
```

This recreates the local database from `data/nmu_curricula.json` and restores the demo accounts.

## 6. Validate the curriculum dataset

```bash
python validate_dataset.py
```

This checks coverage counts, program-to-curriculum links, semester continuity, curriculum credit totals, and catalog resolution for mandatory and elective courses.

## 7. Run automated tests

```bash
python -m unittest discover -s tests -v
```

The tests verify:

- All 14 faculties, 53 programs, 15 tracks, 63 curricula, and 1,762 courses are seeded.
- Every program has at least one curriculum.
- Every curriculum has a complete semester sequence.
- Every curriculum plan total matches its stored degree-credit total.
- Authentication and role accounts.
- Prerequisite enforcement.
- GPA-based load bands.
- Summer registration rules.
- Registration approval workflow.

## 8. Main files

- `streamlit_app.py` - role-specific user interface.
- `database.py` - database schema, seed logic, security, academic rules, and data access.
- `data/nmu_curricula.json` - university-wide curriculum dataset.
- `academic_advising.db` - seeded SQLite database.
- `reset_database.py` - database reset utility.
- `validate_dataset.py` - standalone university-wide data validation.
- `PROGRAM_COVERAGE.md` - complete list of faculties, programs, tracks, curriculum totals, and source-page ranges.
- `SYSTEM_SPECIFICATION.md` - detailed functional and technical specification.
- `tests/test_rules.py` - automated validation tests.

## 9. Important institutional note

This package is a **full multi-program prototype**, not a replacement for the authoritative registrar or student-information system. Before live university use, the registrar and program coordinators should verify curriculum amendments, equivalencies, substitutions, transfer credits, elective choices, section capacity, timetable conflicts, and regulations issued after the supplied documents.

For concurrent institutional deployment, migrate SQLite to PostgreSQL and add university SSO/MFA, HTTPS, managed secrets, backups, fine-grained staff roles, privacy controls, accessibility testing, penetration testing, and integration with the official student-information system.

## Integrated student master, timetable, and academic warning modules

This release adds:

- a bulk student-master importer with immediate PBKDF2 password hashing;
- a timetable database and CSV synchronization interface;
- student-level timetable display and conflict detection;
- an academic warning centre with configurable GPA/failure rules;
- student-facing timetable and warning pages;
- a REST integration service in `api_server.py`;
- synchronization logs and CSV exports.

The supplied 17-student cohort is already merged into `academic_advising.db`. Because the source list did not include a program column, the accounts were provisionally assigned to P19 Mechatronics Engineering and curriculum C019. Confirm these assignments before production use.

See `INTEGRATION_GUIDE.md` for deployment and data-exchange details.
