from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import database as db


class AdvisingRulesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "test.db"
        db.initialize_database(self.db_path, reset=True)
        self.student_id = db.list_students(self.db_path)[0]["id"]
        self.actor_id = db.list_users("advisor", self.db_path)[0]["id"]
        self.active_term = db.get_active_term(self.db_path)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_full_university_dataset_is_seeded(self) -> None:
        metrics = db.dashboard_metrics(self.db_path)
        self.assertEqual(metrics["faculties"], 14)
        self.assertEqual(metrics["programs"], 53)
        self.assertEqual(metrics["tracks"], 15)
        self.assertEqual(metrics["curricula"], 63)
        self.assertEqual(metrics["courses"], 1762)

    def test_every_program_has_a_curriculum(self) -> None:
        for faculty in db.list_faculties(self.db_path):
            for program in db.list_programs(faculty["id"], self.db_path):
                curricula = db.list_curricula(program["id"], db_path=self.db_path)
                self.assertTrue(curricula, msg=f"No curriculum for {program['name']}")

    def test_seeded_reference_program_totals(self) -> None:
        programs = {p["name"]: p for p in db.list_programs(db_path=self.db_path)}
        expected = {
            "Petroleum & Gas Engineering Program": (165.0, 10),
            "Medicine & Surgery Program": (210.0, 10),
            "Nursing Science Program": (145.0, 8),
        }
        for name, (credits, semesters) in expected.items():
            curriculum = db.list_curricula(programs[name]["id"], db_path=self.db_path)[0]
            self.assertEqual(float(curriculum["total_credits"]), credits)
            self.assertEqual(int(curriculum["duration_semesters"]), semesters)

    def test_all_curriculum_totals_and_semesters_are_complete(self) -> None:
        for curriculum in db.list_curricula(db_path=self.db_path):
            plan = db.list_curriculum_plan(curriculum["id"], db_path=self.db_path)
            total = sum(float(row["credit_hours"]) for row in plan)
            semesters = sorted({int(row["semester"]) for row in plan})
            self.assertAlmostEqual(total, float(curriculum["total_credits"]), places=6)
            self.assertEqual(semesters, list(range(1, int(curriculum["duration_semesters"]) + 1)))

    def test_default_accounts_authenticate(self) -> None:
        advisor = db.authenticate("advisor@nmu.edu.eg", "Advisor@123", self.db_path)
        student = db.authenticate("20260001", "Student@123", self.db_path)
        self.assertEqual(advisor["role"], "advisor")
        self.assertEqual(student["role"], "student")

    def test_first_term_limit_and_plan(self) -> None:
        rule = db.maximum_credit_load(self.student_id, "Fall", self.db_path)
        self.assertEqual(rule["max_credits"], 18)
        result = db.validate_registration(
            self.student_id,
            self.active_term["id"],
            ["MEC011", "PHY111", "MAT122", "MAT111", "LAN011", "LAN114", "MGT301"],
            db_path=self.db_path,
        )
        self.assertTrue(result["valid"])
        self.assertEqual(result["total_credits"], 17)

    def test_prerequisite_enforcement(self) -> None:
        before = db.course_eligibility(self.student_id, "MEC012", self.db_path)
        self.assertFalse(before["eligible"])
        self.assertIn("MEC011", before["missing_prerequisites"])

        db.add_transcript_record(
            self.actor_id,
            self.student_id,
            self.active_term["id"],
            "MEC011",
            "B",
            82,
            db_path=self.db_path,
        )
        after = db.course_eligibility(self.student_id, "MEC012", self.db_path)
        self.assertTrue(after["eligible"])

    def test_gpa_credit_limit_bands(self) -> None:
        db.add_transcript_record(
            self.actor_id, self.student_id, self.active_term["id"], "MEC011", "A", 95,
            db_path=self.db_path,
        )
        self.assertEqual(db.maximum_credit_load(self.student_id, "Spring", self.db_path)["max_credits"], 21)

        db.add_transcript_record(
            self.actor_id, self.student_id, self.active_term["id"], "PHY111", "D", 62,
            db_path=self.db_path,
        )
        self.assertAlmostEqual(db.calculate_gpa(self.student_id, self.db_path), 2.2)
        self.assertEqual(db.maximum_credit_load(self.student_id, "Spring", self.db_path)["max_credits"], 18)

        db.add_transcript_record(
            self.actor_id, self.student_id, self.active_term["id"], "MAT122", "F", 45,
            db_path=self.db_path,
        )
        self.assertLess(db.calculate_gpa(self.student_id, self.db_path), 2.0)
        self.assertEqual(db.maximum_credit_load(self.student_id, "Spring", self.db_path)["max_credits"], 14)

    def test_summer_two_course_alternative(self) -> None:
        term_id = db.create_term(
            self.actor_id,
            {
                "academic_year": "2026-2027",
                "term_type": "Summer",
                "name": "Summer 2027",
                "is_active": False,
            },
            self.db_path,
        )
        for code in ["PGE231", "PGE232", "MAT111"]:
            db.add_offering(self.actor_id, term_id, code, db_path=self.db_path)

        two_courses = db.validate_registration(
            self.student_id, term_id, ["PGE231", "PGE232"], db_path=self.db_path
        )
        self.assertTrue(two_courses["valid"])
        self.assertEqual(two_courses["total_credits"], 8)

        three_courses = db.validate_registration(
            self.student_id, term_id, ["PGE231", "PGE232", "MAT111"], db_path=self.db_path
        )
        self.assertFalse(three_courses["valid"])
        self.assertEqual(three_courses["total_credits"], 11)

    def test_registration_workflow(self) -> None:
        request_id = db.submit_registration_request(
            self.student_id,
            self.active_term["id"],
            ["MEC011", "PHY111"],
            "First-semester request",
            self.db_path,
        )
        request = db.get_registration_request(request_id, self.db_path)
        self.assertEqual(request["status"], "Submitted")
        db.decide_registration_request(
            self.actor_id,
            request_id,
            "Final Approved",
            "Approved after review.",
            False,
            self.db_path,
        )
        approved = db.get_registration_request(request_id, self.db_path)
        self.assertEqual(approved["status"], "Final Approved")


if __name__ == "__main__":
    unittest.main()
