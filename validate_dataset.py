from __future__ import annotations

import json
from pathlib import Path

DATA_PATH = Path(__file__).resolve().parent / "data" / "nmu_curricula.json"


def main() -> None:
    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    course_codes = {course["code"] for course in data["courses"]}
    program_codes = {program["code"] for program in data["programs"]}
    curricula_by_program = {code: 0 for code in program_codes}
    errors: list[str] = []

    for curriculum in data["curricula"]:
        curricula_by_program[curriculum["program_code"]] += 1
        rows = curriculum["plan_rows"]
        plan_total = sum(float(row["credit_hours"]) for row in rows)
        if abs(plan_total - float(curriculum["total_credits"])) > 1e-6:
            errors.append(
                f"{curriculum['code']}: plan total {plan_total:g} does not match "
                f"degree total {curriculum['total_credits']:g}."
            )
        semesters = sorted({int(row["semester"]) for row in rows})
        expected = list(range(1, int(curriculum["duration_semesters"]) + 1))
        if semesters != expected:
            errors.append(f"{curriculum['code']}: semester sequence {semesters} != {expected}.")
        for row in rows:
            if not row.get("is_placeholder") and row["code"] not in course_codes:
                errors.append(f"{curriculum['code']}: unknown plan course {row['code']}.")
        for group in curriculum["elective_groups"]:
            for code in group["course_codes"]:
                if code not in course_codes:
                    errors.append(f"{curriculum['code']}: unknown elective course {code}.")

    for code, count in curricula_by_program.items():
        if count == 0:
            errors.append(f"Program {code} has no curriculum.")

    expected_counts = {
        "faculties": 14,
        "programs": 53,
        "tracks": 15,
        "curricula": 63,
        "courses": 1762,
    }
    for key, expected in expected_counts.items():
        actual = len(data[key])
        if actual != expected:
            errors.append(f"Expected {expected} {key}, found {actual}.")

    if errors:
        print("Dataset validation FAILED")
        for error in errors:
            print(f"- {error}")
        raise SystemExit(1)

    print("Dataset validation PASSED")
    for key, expected in expected_counts.items():
        print(f"- {key.title()}: {expected}")
    print("- Every program has a curriculum")
    print("- Every curriculum has a complete semester sequence")
    print("- Every curriculum plan total matches its degree total")
    print("- Every plan and elective course resolves to the course catalog")


if __name__ == "__main__":
    main()
