from __future__ import annotations

import os
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

import database as db
import integrations as integ

app = FastAPI(title="NMU Academic Integration API", version="1.0.0")
db.initialize_database()
integ.initialize_integration_tables()


def require_api_key(x_api_key: str = Header(default="")) -> None:
    expected = os.getenv("NMU_INTEGRATION_API_KEY", "change-me-before-deployment")
    if not x_api_key or x_api_key != expected:
        raise HTTPException(status_code=401, detail="Invalid API key")


class TimetableRow(BaseModel):
    student_number: str | None = None
    course_code: str
    section: str = "A"
    day_of_week: str
    start_time: str
    end_time: str
    room: str | None = None
    building: str | None = None
    instructor: str | None = None
    external_id: str | None = None


class TimetableImport(BaseModel):
    term_id: int
    rows: list[TimetableRow]
    source_system: str = "External Timetable System"


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/students", dependencies=[Depends(require_api_key)])
def students() -> list[dict[str, Any]]:
    return integ.public_student_master()


@app.get("/api/students/{student_number}/timetable", dependencies=[Depends(require_api_key)])
def student_timetable(student_number: str, term_id: int | None = None) -> list[dict[str, Any]]:
    with db.connect() as conn:
        row = conn.execute("SELECT id FROM students WHERE student_number=? COLLATE NOCASE", (student_number,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Student not found")
    return integ.get_student_timetable(int(row["id"]), term_id)


@app.get("/api/students/{student_number}/warnings", dependencies=[Depends(require_api_key)])
def student_warnings(student_number: str) -> list[dict[str, Any]]:
    with db.connect() as conn:
        row = conn.execute("SELECT id FROM students WHERE student_number=? COLLATE NOCASE", (student_number,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Student not found")
    return integ.list_warnings(int(row["id"]))


@app.post("/api/timetable/import", dependencies=[Depends(require_api_key)])
def import_timetable(payload: TimetableImport) -> dict[str, Any]:
    return integ.upsert_timetable_rows(1, payload.term_id, [r.model_dump() for r in payload.rows], payload.source_system)


@app.post("/api/warnings/recalculate", dependencies=[Depends(require_api_key)])
def recalculate_warnings() -> dict[str, int]:
    return integ.recalculate_all_warnings()
