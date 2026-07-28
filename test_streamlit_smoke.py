from __future__ import annotations

import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest


APP_PATH = Path(__file__).resolve().parents[1] / "streamlit_app.py"


class StreamlitSmokeTests(unittest.TestCase):
    def test_login_page_renders(self) -> None:
        app = AppTest.from_file(str(APP_PATH), default_timeout=30).run()
        self.assertFalse(app.exception)
        self.assertEqual([x.label for x in app.text_input], ["Username", "Password"])

    def test_advisor_dashboard_renders_after_login(self) -> None:
        app = AppTest.from_file(str(APP_PATH), default_timeout=30).run()
        app.text_input[0].set_value("advisor@nmu.edu.eg")
        app.text_input[1].set_value("Advisor@123")
        app.button[0].click().run()
        self.assertFalse(app.exception)
        metrics = {m.label: m.value for m in app.metric}
        self.assertEqual(metrics.get("Programs"), "53")
        self.assertEqual(metrics.get("Curricula"), "63")

    def test_all_advisor_pages_render(self) -> None:
        app = AppTest.from_file(str(APP_PATH), default_timeout=45).run()
        app.text_input[0].set_value("advisor@nmu.edu.eg")
        app.text_input[1].set_value("Advisor@123")
        app.button[0].click().run()
        for page in [
            "Overview", "Students", "Student Advising", "Registration Requests",
            "Terms & Offerings", "Academic Catalog", "Accounts & Audit", "My Account",
        ]:
            app.radio[0].set_value(page).run()
            self.assertFalse(app.exception, msg=f"Advisor page failed: {page}")

    def test_all_student_pages_render(self) -> None:
        app = AppTest.from_file(str(APP_PATH), default_timeout=45).run()
        app.text_input[0].set_value("20260001")
        app.text_input[1].set_value("Student@123")
        app.button[0].click().run()
        for page in ["Dashboard", "Study Plan", "Registration", "Transcript", "Advising Notes", "My Account"]:
            app.radio[0].set_value(page).run()
            self.assertFalse(app.exception, msg=f"Student page failed: {page}")

    def test_student_dashboard_renders_after_login(self) -> None:
        app = AppTest.from_file(str(APP_PATH), default_timeout=30).run()
        app.text_input[0].set_value("20260001")
        app.text_input[1].set_value("Student@123")
        app.button[0].click().run()
        self.assertFalse(app.exception)
        metrics = {m.label: m.value for m in app.metric}
        self.assertEqual(metrics.get("Remaining"), "165 CH")
        self.assertEqual(metrics.get("Level"), "1")


if __name__ == "__main__":
    unittest.main()
