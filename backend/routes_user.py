"""Authenticated, owner-scoped project and analysis endpoints."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import mimetypes
import os
import re
import stat
import threading
import zipfile
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path, PurePosixPath
from typing import Any, Generator, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text
from sqlalchemy.exc import SQLAlchemyError

from backend.auth_schema import ensure_auth_schema
from backend.auth_security import auth_secret_is_secure, read_token
from backend.database import engine
from backend.routes_candidates import GenerateRequest, generate_candidates
from modules.code_understanding.parser import parse_code
from modules.energy_detection.detector import detect_smells, summarise_detections
from modules.energy_detection.taxonomy import get_category, get_subcategory

router = APIRouter(prefix="/api/user", tags=["individual"])

_schema_lock = threading.Lock()
_schema_ready = False
_MAX_UPLOAD_BYTES = 20 * 1024 * 1024
_MAX_ZIP_FILES = 300
_MAX_ZIP_EXPANDED_BYTES = 80 * 1024 * 1024
_MAX_PROJECT_FILES = 500
_MAX_PROJECT_STORAGE_BYTES = 500 * 1024 * 1024
_MAX_ANALYSIS_FILES = 100
_MAX_PREVIEW_BYTES = 2 * 1024 * 1024
_MAX_AI_SOURCE_BYTES = 256 * 1024


class ProjectWrite(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    programming_language: str = Field(default="Python", min_length=1, max_length=50)


class ProjectPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    programming_language: str | None = Field(default=None, min_length=1, max_length=50)


class DecisionWrite(BaseModel):
    decision: Literal["ACCEPTED", "REJECTED"]
    feedback: str | None = Field(default=None, max_length=2000)


@contextmanager
def _connection(write: bool = False) -> Generator[Connection, None, None]:
    try:
        if write:
            with engine.begin() as connection:
                yield connection
        else:
            with engine.connect() as connection:
                yield connection
    except SQLAlchemyError as error:
        raise HTTPException(
            status_code=503,
            detail="The project database request failed. Check the PostgreSQL connection and schema.",
        ) from error


def _ensure_user_schema() -> None:
    global _schema_ready
    if _schema_ready:
        return
    with _schema_lock:
        if _schema_ready:
            return
        try:
            ensure_auth_schema()
            with engine.begin() as connection:
                for statement in (
                    "ALTER TABLE public.optimization_candidates ADD COLUMN IF NOT EXISTS strategy TEXT",
                    "ALTER TABLE public.optimization_candidates ADD COLUMN IF NOT EXISTS explanation TEXT",
                    "ALTER TABLE public.optimization_candidates ADD COLUMN IF NOT EXISTS predicted_impact TEXT",
                    "CREATE INDEX IF NOT EXISTS projects_user_created_idx ON public.projects (user_id, created_at DESC)",
                    "CREATE INDEX IF NOT EXISTS analysis_runs_project_created_idx ON public.analysis_runs (project_id, created_at DESC)",
                    "CREATE INDEX IF NOT EXISTS findings_analysis_created_idx ON public.findings (analysis_id, created_at DESC)",
                ):
                    connection.execute(text(statement))
        except SQLAlchemyError as error:
            raise HTTPException(
                status_code=503,
                detail="Could not prepare the individual workspace schema.",
            ) from error
        _schema_ready = True


def _require_individual(
    authorization: str | None = Header(default=None),
) -> dict[str, str]:
    if not auth_secret_is_secure():
        raise HTTPException(
            status_code=503,
            detail="Individual project APIs are disabled until a strong AUTH_SECRET (at least 32 varied characters) is configured.",
        )
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Sign in to access your projects.")
    payload = read_token(authorization.split(" ", 1)[1].strip())
    if payload is None:
        raise HTTPException(status_code=401, detail="Your session is invalid or has expired.")
    try:
        user_id = str(UUID(str(payload.get("sub"))))
    except (ValueError, TypeError, AttributeError) as error:
        raise HTTPException(status_code=401, detail="Your session is invalid or has expired.") from error

    _ensure_user_schema()
    with _connection() as connection:
        user = connection.execute(
            text(
                """
                SELECT id, full_name, email, account_type, is_active
                FROM public.users WHERE id = :id
                """
            ),
            {"id": user_id},
        ).mappings().first()
    if user is None or not user["is_active"]:
        raise HTTPException(status_code=401, detail="This account is unavailable.")
    if user["account_type"] != "individual":
        raise HTTPException(status_code=403, detail="An individual account is required.")
    return {"id": str(user["id"]), "full_name": user["full_name"] or "", "email": user["email"]}


def _storage_root() -> Path:
    configured = os.getenv("OASIS_UPLOAD_DIR")
    return Path(configured).expanduser().resolve() if configured else (Path.home() / ".oasis" / "uploads").resolve()


def _owned_storage_path(path_value: str, user_id: str, project_id: str) -> Path:
    project_root = (_storage_root() / user_id / project_id).resolve()
    path = Path(path_value).resolve()
    try:
        path.relative_to(project_root)
    except ValueError as error:
        raise HTTPException(status_code=500, detail="A stored project file is outside its private storage area.") from error
    return path


def _project(
    connection: Connection,
    project_id: UUID,
    user_id: str,
    *,
    lock: bool = False,
) -> Any:
    lock_clause = " FOR UPDATE" if lock else ""
    row = connection.execute(
        text(
            f"""
            SELECT id, user_id, name, description, programming_language,
                   repository_url, created_at, updated_at
            FROM public.projects
            WHERE id = :project_id AND user_id = :user_id
            {lock_clause}
            """
        ),
        {"project_id": str(project_id), "user_id": user_id},
    ).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    return row


def _project_summary(row: Any) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "name": row["name"],
        "description": row["description"],
        "programming_language": row["programming_language"] or "Python",
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _activity_days(values: dict[str, int]) -> list[dict[str, Any]]:
    today = date.today()
    return [
        {"date": (today - timedelta(days=offset)).isoformat(), "count": values.get((today - timedelta(days=offset)).isoformat(), 0)}
        for offset in range(13, -1, -1)
    ]


def _benchmark_comparisons(
    rows: list[Any],
) -> tuple[float | None, float | None, list[dict[str, Any]]]:
    pairs: dict[str, dict[str, Any]] = {}
    for row in rows:
        candidate_id = row["candidate_id"]
        if not candidate_id:
            continue
        run_type = str(row["run_type"]).lower()
        if run_type in ("original", "baseline"):
            version = "original"
        elif run_type in ("optimized", "candidate", "optimization"):
            version = "optimized"
        else:
            continue
        pair = pairs.setdefault(str(candidate_id), {})
        current = pair.get(version)
        if current is None or row["created_at"] > current["created_at"]:
            pair[version] = row

    comparisons: list[dict[str, Any]] = []
    energy_saved = 0.0
    carbon_reduced = 0.0
    energy_pair_count = 0
    carbon_pair_count = 0
    successful = {"SUCCESS", "SUCCESSFUL", "SUCCEEDED", "COMPLETED", "MEASURED"}
    for candidate_id, pair in pairs.items():
        original = pair.get("original")
        optimized = pair.get("optimized")
        if not original or not optimized:
            continue
        if str(original["status"] or "").upper() not in successful:
            continue
        if str(optimized["status"] or "").upper() not in successful:
            continue
        old_energy = float(original["energy_consumption_kwh"]) if original["energy_consumption_kwh"] is not None else None
        new_energy = float(optimized["energy_consumption_kwh"]) if optimized["energy_consumption_kwh"] is not None else None
        old_carbon = float(original["carbon_emissions_kg"]) if original["carbon_emissions_kg"] is not None else None
        new_carbon = float(optimized["carbon_emissions_kg"]) if optimized["carbon_emissions_kg"] is not None else None
        energy_delta = old_energy - new_energy if old_energy is not None and new_energy is not None else None
        carbon_delta = old_carbon - new_carbon if old_carbon is not None and new_carbon is not None else None
        if energy_delta is not None:
            energy_saved += energy_delta
            energy_pair_count += 1
        if carbon_delta is not None:
            carbon_reduced += carbon_delta
            carbon_pair_count += 1
        comparisons.append(
            {
                "candidate_id": candidate_id,
                "original_execution_time_ms": float(original["execution_time_ms"]) if original["execution_time_ms"] is not None else None,
                "optimized_execution_time_ms": float(optimized["execution_time_ms"]) if optimized["execution_time_ms"] is not None else None,
                "original_energy_kwh": old_energy,
                "optimized_energy_kwh": new_energy,
                "energy_saved_kwh": energy_delta,
                "carbon_reduced_kg": carbon_delta,
                "created_at": optimized["created_at"],
            }
        )
    return (
        energy_saved if energy_pair_count else None,
        carbon_reduced if carbon_pair_count else None,
        comparisons,
    )


@router.get("/dashboard")
def dashboard(user: dict[str, str] = Depends(_require_individual)) -> dict[str, Any]:
    user_id = user["id"]
    with _connection() as connection:
        counts = connection.execute(
            text(
                """
                SELECT
                    (SELECT COUNT(*) FROM public.projects p WHERE p.user_id = :user_id) AS projects,
                    (SELECT COUNT(*) FROM public.analysis_runs ar JOIN public.projects p ON p.id = ar.project_id WHERE p.user_id = :user_id) AS analyses,
                    (SELECT COUNT(*) FROM public.findings f JOIN public.analysis_runs ar ON ar.id = f.analysis_id JOIN public.projects p ON p.id = ar.project_id WHERE p.user_id = :user_id) AS findings,
                    (SELECT COUNT(*) FROM public.optimization_candidates oc JOIN public.findings f ON f.id = oc.finding_id JOIN public.analysis_runs ar ON ar.id = f.analysis_id JOIN public.projects p ON p.id = ar.project_id WHERE p.user_id = :user_id) AS candidates,
                    (SELECT COUNT(*) FROM public.optimization_decisions od JOIN public.optimization_candidates oc ON oc.id = od.candidate_id JOIN public.findings f ON f.id = oc.finding_id JOIN public.analysis_runs ar ON ar.id = f.analysis_id JOIN public.projects p ON p.id = ar.project_id WHERE p.user_id = :user_id AND od.user_id = :user_id AND od.decision = 'ACCEPTED') AS accepted,
                    (SELECT COUNT(*) FROM public.benchmark_runs br JOIN public.projects p ON p.id = br.project_id WHERE p.user_id = :user_id) AS benchmarks
                """
            ),
            {"user_id": user_id},
        ).mappings().one()

        severity_rows = connection.execute(
            text(
                """
                SELECT LOWER(COALESCE(f.severity, 'unknown')) AS severity, COUNT(*) AS count
                FROM public.findings f
                JOIN public.analysis_runs ar ON ar.id = f.analysis_id
                JOIN public.projects p ON p.id = ar.project_id
                WHERE p.user_id = :user_id
                GROUP BY LOWER(COALESCE(f.severity, 'unknown'))
                """
            ),
            {"user_id": user_id},
        ).mappings().all()
        analysis_rows = connection.execute(
            text(
                """
                SELECT TO_CHAR(DATE_TRUNC('day', ar.created_at), 'YYYY-MM-DD') AS day, COUNT(*) AS count
                FROM public.analysis_runs ar JOIN public.projects p ON p.id = ar.project_id
                WHERE p.user_id = :user_id AND ar.created_at >= NOW() - INTERVAL '13 days'
                GROUP BY DATE_TRUNC('day', ar.created_at)
                """
            ),
            {"user_id": user_id},
        ).mappings().all()
        decision_rows = connection.execute(
            text(
                """
                SELECT TO_CHAR(DATE_TRUNC('day', od.decided_at), 'YYYY-MM-DD') AS day,
                       UPPER(od.decision) AS decision, COUNT(*) AS count
                FROM public.optimization_decisions od
                JOIN public.optimization_candidates oc ON oc.id = od.candidate_id
                JOIN public.findings f ON f.id = oc.finding_id
                JOIN public.analysis_runs ar ON ar.id = f.analysis_id
                JOIN public.projects p ON p.id = ar.project_id
                WHERE p.user_id = :user_id AND od.user_id = :user_id
                  AND od.decided_at >= NOW() - INTERVAL '13 days'
                GROUP BY DATE_TRUNC('day', od.decided_at), UPPER(od.decision)
                """
            ),
            {"user_id": user_id},
        ).mappings().all()
        benchmark_rows = connection.execute(
            text(
                """
                SELECT br.candidate_id, br.run_type, br.execution_time_ms,
                       br.energy_consumption_kwh, br.carbon_emissions_kg,
                       br.status, br.created_at
                FROM public.benchmark_runs br
                JOIN public.projects p ON p.id = br.project_id
                WHERE p.user_id = :user_id
                ORDER BY br.created_at DESC LIMIT 2000
                """
            ),
            {"user_id": user_id},
        ).mappings().all()
        energy_rows = connection.execute(
            text(
                """
                SELECT TO_CHAR(DATE_TRUNC('day', br.created_at), 'YYYY-MM-DD') AS day,
                       SUM(br.energy_consumption_kwh) AS energy_kwh,
                       SUM(br.carbon_emissions_kg) AS carbon_kg
                FROM public.benchmark_runs br JOIN public.projects p ON p.id = br.project_id
                WHERE p.user_id = :user_id AND br.created_at >= NOW() - INTERVAL '13 days'
                GROUP BY DATE_TRUNC('day', br.created_at)
                """
            ),
            {"user_id": user_id},
        ).mappings().all()

    severity = {str(row["severity"]): int(row["count"]) for row in severity_rows}
    activity_values = {str(row["day"]): int(row["count"]) for row in analysis_rows}
    decision_values: dict[str, dict[str, int]] = {}
    for row in decision_rows:
        decision_values.setdefault(str(row["day"]), {})[str(row["decision"]).lower()] = int(row["count"])
    energy_values = {str(row["day"]): row for row in energy_rows}
    energy_saved, carbon_reduced, comparisons = _benchmark_comparisons(benchmark_rows)
    return {
        "stats": {
            "projects": int(counts["projects"]),
            "analyses": int(counts["analyses"]),
            "findings": int(counts["findings"]),
            "candidates": int(counts["candidates"]),
            "accepted_optimizations": int(counts["accepted"]),
            "benchmark_runs": int(counts["benchmarks"]),
            "energy_saved_kwh": energy_saved,
            "carbon_reduced_kg": carbon_reduced,
        },
        "analysis_activity": _activity_days(activity_values),
        "optimization_history": [
            {"date": day["date"], **decision_values.get(day["date"], {"accepted": 0, "rejected": 0})}
            for day in _activity_days({})
        ],
        "severity_distribution": severity,
        "energy_history": [
            {
                "date": day["date"],
                "energy_kwh": float(energy_values[day["date"]]["energy_kwh"]) if day["date"] in energy_values and energy_values[day["date"]]["energy_kwh"] is not None else None,
                "carbon_kg": float(energy_values[day["date"]]["carbon_kg"]) if day["date"] in energy_values and energy_values[day["date"]]["carbon_kg"] is not None else None,
            }
            for day in _activity_days({})
        ],
        "benchmark_comparisons": comparisons,
    }


@router.get("/projects")
def list_projects(user: dict[str, str] = Depends(_require_individual)) -> dict[str, Any]:
    with _connection() as connection:
        rows = connection.execute(
            text(
                """
                SELECT p.id, p.name, p.description, p.programming_language, p.created_at, p.updated_at,
                       COUNT(DISTINCT ar.id) AS analysis_count,
                       COUNT(DISTINCT f.id) AS finding_count,
                       (SELECT ar2.status FROM public.analysis_runs ar2
                        WHERE ar2.project_id = p.id ORDER BY ar2.created_at DESC LIMIT 1) AS latest_status,
                       (SELECT ar2.created_at FROM public.analysis_runs ar2
                        WHERE ar2.project_id = p.id ORDER BY ar2.created_at DESC LIMIT 1) AS latest_analysis_at
                FROM public.projects p
                LEFT JOIN public.analysis_runs ar ON ar.project_id = p.id
                LEFT JOIN public.findings f ON f.analysis_id = ar.id
                WHERE p.user_id = :user_id
                GROUP BY p.id
                ORDER BY p.updated_at DESC NULLS LAST, p.created_at DESC
                """
            ),
            {"user_id": user["id"]},
        ).mappings().all()
    projects = []
    for row in rows:
        projects.append(
            {
                **_project_summary(row),
                "analysis_count": int(row["analysis_count"]),
                "finding_count": int(row["finding_count"]),
                "latest_status": row["latest_status"],
                "latest_analysis_at": row["latest_analysis_at"],
            }
        )
    return {"projects": projects, "count": len(projects)}


@router.post("/projects", status_code=201)
def create_project(
    request: ProjectWrite,
    user: dict[str, str] = Depends(_require_individual),
) -> dict[str, Any]:
    name = request.name.strip()
    language = request.programming_language.strip()
    if not name or not language:
        raise HTTPException(status_code=422, detail="Project name and programming language cannot be empty.")
    project_id = uuid4()
    with _connection(write=True) as connection:
        row = connection.execute(
            text(
                """
                INSERT INTO public.projects (id, user_id, name, description, programming_language)
                VALUES (:id, :user_id, :name, :description, :language)
                RETURNING id, name, description, programming_language, created_at, updated_at
                """
            ),
            {
                "id": str(project_id),
                "user_id": user["id"],
                "name": name,
                "description": request.description,
                "language": language,
            },
        ).mappings().one()
    return {"project": _project_summary(row)}


@router.patch("/projects/{project_id}")
def update_project(
    project_id: UUID,
    request: ProjectPatch,
    user: dict[str, str] = Depends(_require_individual),
) -> dict[str, Any]:
    changes = request.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=400, detail="Provide at least one project field to update.")
    if any(changes.get(field) is None for field in ("name", "programming_language") if field in changes):
        raise HTTPException(status_code=422, detail="Project name and programming language cannot be empty.")
    if "name" in changes and changes["name"] is not None:
        changes["name"] = changes["name"].strip()
    if "programming_language" in changes and changes["programming_language"] is not None:
        changes["programming_language"] = changes["programming_language"].strip()
    if any(not changes.get(field) for field in ("name", "programming_language") if field in changes):
        raise HTTPException(status_code=422, detail="Project name and programming language cannot be empty.")
    assignments = []
    parameters: dict[str, Any] = {"project_id": str(project_id), "user_id": user["id"]}
    for field, column in (
        ("name", "name"),
        ("description", "description"),
        ("programming_language", "programming_language"),
    ):
        if field in changes:
            assignments.append(f"{column} = :{field}")
            parameters[field] = changes[field]
    assignments.append("updated_at = NOW()")
    with _connection(write=True) as connection:
        _project(connection, project_id, user["id"])
        row = connection.execute(
            text(
                f"""
                UPDATE public.projects SET {", ".join(assignments)}
                WHERE id = :project_id AND user_id = :user_id
                RETURNING id, name, description, programming_language, created_at, updated_at
                """
            ),
            parameters,
        ).mappings().one()
    return {"project": _project_summary(row)}


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(
    project_id: UUID,
    user: dict[str, str] = Depends(_require_individual),
) -> Response:
    project_id_text = str(project_id)
    with _connection(write=True) as connection:
        _project(connection, project_id, user["id"])
        stored_paths = connection.execute(
            text("SELECT file_path FROM public.project_files WHERE project_id = :project_id"),
            {"project_id": project_id_text},
        ).scalars().all()
        parameters = {"project_id": project_id_text, "user_id": user["id"]}
        connection.execute(
            text(
                """
                DELETE FROM public.optimization_candidates
                WHERE finding_id IN (
                    SELECT f.id FROM public.findings f
                    JOIN public.analysis_runs ar ON ar.id = f.analysis_id
                    WHERE ar.project_id = :project_id
                )
                """
            ),
            parameters,
        )
        connection.execute(
            text(
                """
                DELETE FROM public.llm_generations
                WHERE analysis_id IN (SELECT id FROM public.analysis_runs WHERE project_id = :project_id)
                   OR finding_id IN (
                       SELECT f.id FROM public.findings f
                       JOIN public.analysis_runs ar ON ar.id = f.analysis_id
                       WHERE ar.project_id = :project_id
                   )
                """
            ),
            parameters,
        )
        connection.execute(
            text("DELETE FROM public.ci_pipeline_runs WHERE project_id = :project_id"),
            parameters,
        )
        connection.execute(
            text("DELETE FROM public.benchmark_runs WHERE project_id = :project_id"),
            parameters,
        )
        connection.execute(
            text("DELETE FROM public.analysis_runs WHERE project_id = :project_id"),
            parameters,
        )
        connection.execute(
            text("DELETE FROM public.project_files WHERE project_id = :project_id"),
            parameters,
        )
        connection.execute(
            text("DELETE FROM public.projects WHERE id = :project_id AND user_id = :user_id"),
            parameters,
        )
    for stored_path in stored_paths:
        path = _owned_storage_path(str(stored_path), user["id"], project_id_text)
        path.unlink(missing_ok=True)
    return Response(status_code=204)


def _safe_archive_name(filename: str, *, archive_entry: bool) -> str:
    normalized = filename.replace("\\", "/")
    path = PurePosixPath(normalized)
    if (
        not normalized
        or "\x00" in normalized
        or path.is_absolute()
        or any(part in ("", ".", "..") for part in path.parts)
        or (path.parts and ":" in path.parts[0])
    ):
        raise HTTPException(status_code=400, detail="The upload contains an unsafe file path.")
    result = path.as_posix() if archive_entry else path.name
    if not result or len(result) > 500:
        raise HTTPException(status_code=400, detail="File names must be between 1 and 500 characters.")
    return result


def _zip_entries(payload: bytes) -> list[tuple[str, bytes]]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(payload))
    except (zipfile.BadZipFile, OSError) as error:
        raise HTTPException(status_code=400, detail="The ZIP file is invalid or cannot be read.") from error
    with archive:
        entries = [item for item in archive.infolist() if not item.is_dir()]
        if not entries:
            raise HTTPException(status_code=400, detail="The ZIP archive contains no files.")
        if len(entries) > _MAX_ZIP_FILES:
            raise HTTPException(status_code=413, detail=f"ZIP archives may contain at most {_MAX_ZIP_FILES} files.")
        if sum(item.file_size for item in entries) > _MAX_ZIP_EXPANDED_BYTES:
            raise HTTPException(status_code=413, detail="The expanded ZIP archive exceeds the 80 MiB limit.")
        result: list[tuple[str, bytes]] = []
        expanded_size = 0
        for item in entries:
            name = _safe_archive_name(item.filename, archive_entry=True)
            if stat.S_ISLNK(item.external_attr >> 16):
                raise HTTPException(status_code=400, detail="ZIP archives may not contain symbolic links.")
            if item.file_size > _MAX_UPLOAD_BYTES:
                raise HTTPException(status_code=413, detail=f"{name} exceeds the 20 MiB per-file limit.")
            try:
                content = bytearray()
                with archive.open(item) as extracted:
                    while True:
                        chunk = extracted.read(min(1024 * 1024, _MAX_UPLOAD_BYTES + 1 - len(content)))
                        if not chunk:
                            break
                        content.extend(chunk)
                        if len(content) > _MAX_UPLOAD_BYTES:
                            raise HTTPException(status_code=413, detail=f"{name} exceeds the 20 MiB per-file limit.")
                        if expanded_size + len(content) > _MAX_ZIP_EXPANDED_BYTES:
                            raise HTTPException(status_code=413, detail="The expanded ZIP archive exceeds the 80 MiB limit.")
            except HTTPException:
                raise
            except (zipfile.BadZipFile, RuntimeError, OSError, EOFError) as error:
                raise HTTPException(status_code=400, detail=f"Could not extract {name} from the ZIP archive.") from error
            if len(content) != item.file_size:
                raise HTTPException(status_code=400, detail=f"The ZIP entry {name} has an inconsistent size.")
            expanded_size += len(content)
            result.append((name, bytes(content)))
        return result


@router.post("/projects/{project_id}/files", status_code=201)
async def upload_project_files(
    project_id: UUID,
    request: Request,
    filename: str = Query(min_length=1, max_length=500),
    user: dict[str, str] = Depends(_require_individual),
) -> dict[str, Any]:
    with _connection() as connection:
        _project(connection, project_id, user["id"])
    payload_buffer = bytearray()
    async for chunk in request.stream():
        if len(payload_buffer) + len(chunk) > _MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Uploads are limited to 20 MiB.")
        payload_buffer.extend(chunk)
    payload = bytes(payload_buffer)
    if not payload:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")
    if len(payload) > _MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Uploads are limited to 20 MiB.")
    if filename.lower().endswith(".zip"):
        entries = _zip_entries(payload)
    else:
        entries = [(_safe_archive_name(filename, archive_entry=False), payload)]

    project_id_text = str(project_id)
    project_folder = _storage_root() / user["id"] / project_id_text
    created_paths: list[Path] = []
    file_records: list[dict[str, Any]] = []
    upload_completed = False
    try:
        with _connection(write=True) as connection:
            _project(connection, project_id, user["id"], lock=True)
            existing = connection.execute(
                text(
                    """
                    SELECT COUNT(*) AS file_count, COALESCE(SUM(file_size), 0) AS total_bytes
                    FROM public.project_files WHERE project_id = :project_id
                    """
                ),
                {"project_id": project_id_text},
            ).mappings().one()
            if int(existing["file_count"]) + len(entries) > _MAX_PROJECT_FILES:
                raise HTTPException(
                    status_code=413,
                    detail=f"Projects may contain at most {_MAX_PROJECT_FILES} files.",
                )
            incoming_bytes = sum(len(content) for _, content in entries)
            if int(existing["total_bytes"]) + incoming_bytes > _MAX_PROJECT_STORAGE_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail="A project's uploaded files may use at most 500 MiB.",
                )
            project_folder.mkdir(parents=True, exist_ok=True)
            for original_name, content in entries:
                file_id = uuid4()
                suffix = Path(original_name).suffix[:20]
                stored_path = (project_folder / f"{file_id}{suffix}").resolve()
                try:
                    stored_path.relative_to(project_folder.resolve())
                except ValueError as error:
                    raise HTTPException(status_code=400, detail="The upload path is invalid.") from error
                stored_path.write_bytes(content)
                created_paths.append(stored_path)
                file_type = mimetypes.guess_type(original_name)[0] or Path(original_name).suffix.lstrip(".") or "text/plain"
                row = connection.execute(
                    text(
                        """
                        INSERT INTO public.project_files
                            (id, project_id, file_name, file_path, file_type, file_size, file_hash)
                        VALUES (:id, :project_id, :file_name, :file_path, :file_type, :file_size, :file_hash)
                        RETURNING id, file_name, file_type, file_size, file_hash, uploaded_at
                        """
                    ),
                    {
                        "id": str(file_id),
                        "project_id": project_id_text,
                        "file_name": original_name,
                        "file_path": str(stored_path),
                        "file_type": file_type[:50],
                        "file_size": len(content),
                        "file_hash": hashlib.sha256(content).hexdigest(),
                    },
                ).mappings().one()
                file_records.append(
                    {
                        "id": str(row["id"]),
                        "file_name": row["file_name"],
                        "file_type": row["file_type"],
                        "file_size": row["file_size"],
                        "file_hash": row["file_hash"],
                        "uploaded_at": row["uploaded_at"],
                    }
                )
            connection.execute(
                text("UPDATE public.projects SET updated_at = NOW() WHERE id = :project_id"),
                {"project_id": project_id_text},
            )
        upload_completed = True
    finally:
        if not upload_completed:
            for created_path in created_paths:
                created_path.unlink(missing_ok=True)
    return {"files": file_records, "count": len(file_records)}


@router.delete("/projects/{project_id}/files/{file_id}", status_code=204)
def remove_project_file(
    project_id: UUID,
    file_id: UUID,
    user: dict[str, str] = Depends(_require_individual),
) -> Response:
    project_id_text = str(project_id)
    file_id_text = str(file_id)
    with _connection(write=True) as connection:
        _project(connection, project_id, user["id"])
        row = connection.execute(
            text(
                """
                SELECT pf.file_path FROM public.project_files pf
                WHERE pf.id = :file_id AND pf.project_id = :project_id
                """
            ),
            {"file_id": file_id_text, "project_id": project_id_text},
        ).mappings().first()
        if row is None:
            raise HTTPException(status_code=404, detail="Project file not found.")
        analysis_ids = connection.execute(
            text("SELECT DISTINCT analysis_id FROM public.findings WHERE file_id = :file_id"),
            {"file_id": file_id_text},
        ).scalars().all()
        if analysis_ids:
            connection.execute(
                text("DELETE FROM public.optimization_candidates WHERE finding_id IN (SELECT id FROM public.findings WHERE file_id = :file_id)"),
                {"file_id": file_id_text},
            )
            connection.execute(
                text("DELETE FROM public.llm_generations WHERE finding_id IN (SELECT id FROM public.findings WHERE file_id = :file_id)"),
                {"file_id": file_id_text},
            )
            connection.execute(
                text("DELETE FROM public.findings WHERE file_id = :file_id"),
                {"file_id": file_id_text},
            )
            for analysis_id in analysis_ids:
                remaining = connection.execute(
                    text("SELECT COUNT(*) FROM public.findings WHERE analysis_id = :analysis_id"),
                    {"analysis_id": analysis_id},
                ).scalar_one()
                connection.execute(
                    text(
                        """
                        UPDATE public.analysis_runs
                        SET total_findings = :remaining,
                            summary = jsonb_set(COALESCE(summary, '{}'::jsonb), '{finding_count}', to_jsonb(CAST(:remaining AS integer)), true)
                        WHERE id = :analysis_id
                        """
                    ),
                    {"remaining": int(remaining), "analysis_id": analysis_id},
                )
        connection.execute(
            text("DELETE FROM public.project_files WHERE id = :file_id AND project_id = :project_id"),
            {"file_id": file_id_text, "project_id": project_id_text},
        )
        connection.execute(
            text("UPDATE public.projects SET updated_at = NOW() WHERE id = :project_id"),
            {"project_id": project_id_text},
        )
    path = _owned_storage_path(str(row["file_path"]), user["id"], project_id_text)
    path.unlink(missing_ok=True)
    return Response(status_code=204)


def _ensure_taxonomy(connection: Connection, detection: dict[str, Any]) -> int:
    category_name = str(detection.get("category_name") or "Uncategorized")[:150]
    subcategory_name = str(detection.get("subcategory_name") or "Unclassified")[:150]
    category = get_category(str(detection.get("category_id") or ""))
    subcategory = get_subcategory(str(detection.get("subcategory_id") or ""))
    category_description = category.description if category else "Platform category for a detected issue."
    subcategory_description = subcategory.description if subcategory else "Platform subcategory for a detected issue."
    category_id = connection.execute(
        text(
            """
            INSERT INTO public.issue_categories (name, description)
            VALUES (:name, :description)
            ON CONFLICT (name) DO UPDATE
                SET description = COALESCE(issue_categories.description, EXCLUDED.description)
            RETURNING id
            """
        ),
        {"name": category_name, "description": category_description},
    ).scalar_one()
    return int(
        connection.execute(
            text(
                """
                INSERT INTO public.issue_subcategories (category_id, name, description)
                VALUES (:category_id, :name, :description)
                ON CONFLICT (category_id, name) DO UPDATE
                    SET description = COALESCE(issue_subcategories.description, EXCLUDED.description)
                RETURNING id
                """
            ),
            {
                "category_id": category_id,
                "name": subcategory_name,
                "description": subcategory_description,
            },
        ).scalar_one()
    )


@router.post("/projects/{project_id}/analyze", status_code=201)
def analyze_project(
    project_id: UUID,
    user: dict[str, str] = Depends(_require_individual),
) -> dict[str, Any]:
    project_id_text = str(project_id)
    with _connection() as connection:
        _project(connection, project_id, user["id"])
        files = connection.execute(
            text(
                """
                SELECT id, file_name, file_path, file_hash
                FROM public.project_files
                WHERE project_id = :project_id
                ORDER BY file_name
                """
            ),
            {"project_id": project_id_text},
        ).mappings().all()
    if not files:
        raise HTTPException(status_code=409, detail="Upload source files before starting an analysis.")
    if len(files) > _MAX_ANALYSIS_FILES:
        raise HTTPException(
            status_code=413,
            detail=f"An analysis is limited to {_MAX_ANALYSIS_FILES} project files; remove some files and retry.",
        )

    analysis_id = uuid4()
    with _connection(write=True) as connection:
        connection.execute(
            text(
                """
                INSERT INTO public.analysis_runs (id, project_id, status, started_at, total_files, total_findings)
                VALUES (:id, :project_id, 'RUNNING', NOW(), 0, 0)
                """
            ),
            {"id": str(analysis_id), "project_id": project_id_text},
        )

    findings: list[dict[str, Any]] = []
    warnings: list[str] = []
    analyzed_files = 0
    for file in files:
        file_name = str(file["file_name"])
        if Path(file_name).suffix.lower() != ".py":
            warnings.append(f"{file_name}: energy-smell detection currently supports Python files only.")
            continue
        path = _owned_storage_path(str(file["file_path"]), user["id"], project_id_text)
        try:
            source = path.read_text(encoding="utf-8")
            state = parse_code(source, path=file_name, language="python")
            detections = detect_smells(state, source, "python")
        except (OSError, UnicodeError, ValueError) as error:
            warnings.append(f"{file_name}: {error}")
            continue
        analyzed_files += 1
        lines = source.splitlines()
        for detection in detections:
            location = detection.get("location") or {}
            line_number = location.get("line")
            start = max(0, int(line_number) - 2) if line_number else 0
            end = min(len(lines), int(line_number) + 1) if line_number else min(len(lines), 3)
            snippet = "\n".join(lines[start:end])[:4000]
            description = str(detection.get("description") or "")
            suggestion = str(detection.get("suggestion") or "")
            if suggestion:
                description = f"{description}\nSuggested optimization: {suggestion}"
            subcategory_id = str(detection.get("subcategory_id") or "")
            findings.append(
                {
                    "file_id": str(file["id"]),
                    "category_id": str(detection.get("category_id") or ""),
                    "category_name": str(detection.get("category_name") or "Uncategorized"),
                    "subcategory_id": subcategory_id,
                    "subcategory_name": str(detection.get("subcategory_name") or "Unclassified"),
                    "title": str(detection.get("subcategory_name") or "Energy smell")[:255],
                    "description": description,
                    "severity": str(detection.get("severity") or "low").lower(),
                    "line_start": int(line_number) if line_number else None,
                    "line_end": int(line_number) if line_number else None,
                    "code_snippet": snippet,
                    "fingerprint": f"{file['file_hash'] or ''}:{subcategory_id}:{line_number or 0}",
                    "detection": detection,
                }
            )

    if analyzed_files == 0:
        summary = {
            "analyzed_files": 0,
            "finding_count": 0,
            "by_severity": {},
            "warnings": warnings,
        }
        with _connection(write=True) as connection:
            connection.execute(
                text(
                    """
                    UPDATE public.analysis_runs
                    SET status = 'FAILED', completed_at = NOW(), total_files = :total_files,
                        total_findings = 0, summary = CAST(:summary AS jsonb)
                    WHERE id = :analysis_id
                    """
                ),
                {
                    "analysis_id": str(analysis_id),
                    "total_files": len(files),
                    "summary": json.dumps(summary),
                },
            )
            connection.execute(
                text("UPDATE public.projects SET updated_at = NOW() WHERE id = :project_id"),
                {"project_id": project_id_text},
            )
        raise HTTPException(
            status_code=422,
            detail="No Python files could be analyzed. " + " ".join(warnings),
        )

    summary = summarise_detections([item["detection"] for item in findings])
    summary.update(
        {
            "analyzed_files": analyzed_files,
            "finding_count": len(findings),
            "warnings": warnings,
        }
    )
    with _connection(write=True) as connection:
        for finding in findings:
            subcategory_pk = _ensure_taxonomy(connection, finding["detection"])
            connection.execute(
                text(
                    """
                    INSERT INTO public.findings
                        (analysis_id, file_id, subcategory_id, title, description, severity,
                         line_start, line_end, code_snippet, fingerprint)
                    VALUES
                        (:analysis_id, :file_id, :subcategory_id, :title, :description, :severity,
                         :line_start, :line_end, :code_snippet, :fingerprint)
                    """
                ),
                {
                    **{key: value for key, value in finding.items() if key != "detection"},
                    "analysis_id": str(analysis_id),
                    "subcategory_id": subcategory_pk,
                },
            )
        connection.execute(
            text(
                """
                UPDATE public.analysis_runs
                SET status = :status, completed_at = NOW(), total_files = :total_files,
                    total_findings = :total_findings, summary = CAST(:summary AS jsonb)
                WHERE id = :analysis_id
                """
            ),
            {
                "analysis_id": str(analysis_id),
                "status": "PARTIAL" if warnings else "COMPLETED",
                "total_files": len(files),
                "total_findings": len(findings),
                "summary": json.dumps(summary),
            },
        )
        connection.execute(
            text("UPDATE public.projects SET updated_at = NOW() WHERE id = :project_id"),
            {"project_id": project_id_text},
        )
    return {
        "analysis_id": str(analysis_id),
        "status": "PARTIAL" if warnings else "COMPLETED",
        "analyzed_files": analyzed_files,
        "total_files": len(files),
        "finding_count": len(findings),
        "summary": summary,
        "warnings": warnings,
    }


@router.get("/projects/{project_id}")
def project_detail(
    project_id: UUID,
    user: dict[str, str] = Depends(_require_individual),
) -> dict[str, Any]:
    with _connection() as connection:
        project = _project(connection, project_id, user["id"])
        files = connection.execute(
            text(
                """
                SELECT id, file_name, file_type, file_size, file_hash, uploaded_at
                FROM public.project_files WHERE project_id = :project_id
                ORDER BY uploaded_at DESC
                """
            ),
            {"project_id": str(project_id)},
        ).mappings().all()
        analyses = connection.execute(
            text(
                """
                SELECT id, status, started_at, completed_at, total_files, total_findings, summary, created_at
                FROM public.analysis_runs WHERE project_id = :project_id
                ORDER BY created_at DESC LIMIT 50
                """
            ),
            {"project_id": str(project_id)},
        ).mappings().all()
        findings = connection.execute(
            text(
                """
                SELECT f.id, f.analysis_id, f.file_id, pf.file_name, f.title, f.description,
                       f.severity, f.line_start, f.line_end, f.code_snippet, f.fingerprint,
                       f.created_at, sc.name AS subcategory_name, c.name AS category_name
                FROM public.findings f
                JOIN public.analysis_runs ar ON ar.id = f.analysis_id
                JOIN public.projects p ON p.id = ar.project_id
                LEFT JOIN public.project_files pf ON pf.id = f.file_id
                LEFT JOIN public.issue_subcategories sc ON sc.id = f.subcategory_id
                LEFT JOIN public.issue_categories c ON c.id = sc.category_id
                WHERE p.id = :project_id AND p.user_id = :user_id
                ORDER BY f.created_at DESC LIMIT 500
                """
            ),
            {"project_id": str(project_id), "user_id": user["id"]},
        ).mappings().all()
        candidates = connection.execute(
            text(
                """
                SELECT oc.id, oc.finding_id, oc.original_code, oc.optimized_code, oc.ranking_score,
                       oc.verification_status, oc.execution_status, oc.strategy, oc.explanation,
                       oc.predicted_impact, oc.created_at, f.title AS finding_title,
                       pf.file_name, od.decision, od.feedback, od.decided_at
                FROM public.optimization_candidates oc
                JOIN public.findings f ON f.id = oc.finding_id
                JOIN public.analysis_runs ar ON ar.id = f.analysis_id
                JOIN public.projects p ON p.id = ar.project_id
                LEFT JOIN public.project_files pf ON pf.id = f.file_id
                LEFT JOIN public.optimization_decisions od
                    ON od.candidate_id = oc.id AND od.user_id = :user_id
                WHERE p.id = :project_id AND p.user_id = :user_id
                ORDER BY oc.created_at DESC LIMIT 100
                """
            ),
            {"project_id": str(project_id), "user_id": user["id"]},
        ).mappings().all()
        benchmarks = connection.execute(
            text(
                """
                SELECT br.id, br.candidate_id, br.run_type, br.execution_time_ms,
                       br.cpu_usage_percent, br.memory_usage_mb, br.energy_consumption_kwh,
                       br.carbon_emissions_kg, br.status, br.started_at, br.completed_at, br.created_at
                FROM public.benchmark_runs br
                JOIN public.projects p ON p.id = br.project_id
                WHERE p.id = :project_id AND p.user_id = :user_id
                ORDER BY br.created_at DESC LIMIT 100
                """
            ),
            {"project_id": str(project_id), "user_id": user["id"]},
        ).mappings().all()

    return {
        "project": _project_summary(project),
        "files": [
            {
                "id": str(row["id"]),
                "file_name": row["file_name"],
                "file_type": row["file_type"],
                "file_size": row["file_size"],
                "file_hash": row["file_hash"],
                "uploaded_at": row["uploaded_at"],
            }
            for row in files
        ],
        "analyses": [
            {
                "id": str(row["id"]),
                "status": row["status"],
                "started_at": row["started_at"],
                "completed_at": row["completed_at"],
                "total_files": row["total_files"],
                "total_findings": row["total_findings"],
                "summary": row["summary"],
                "created_at": row["created_at"],
            }
            for row in analyses
        ],
        "findings": [
            {
                "id": str(row["id"]),
                "analysis_id": str(row["analysis_id"]),
                "file_id": str(row["file_id"]) if row["file_id"] else None,
                "file_name": row["file_name"],
                "title": row["title"],
                "description": row["description"],
                "severity": row["severity"],
                "line_start": row["line_start"],
                "line_end": row["line_end"],
                "code_snippet": row["code_snippet"],
                "fingerprint": row["fingerprint"],
                "category_name": row["category_name"],
                "subcategory_name": row["subcategory_name"],
                "created_at": row["created_at"],
            }
            for row in findings
        ],
        "candidates": [
            {
                "id": str(row["id"]),
                "finding_id": str(row["finding_id"]),
                "original_code": row["original_code"],
                "optimized_code": row["optimized_code"],
                "ranking_score": float(row["ranking_score"]) if row["ranking_score"] is not None else None,
                "verification_status": row["verification_status"],
                "execution_status": row["execution_status"],
                "strategy": row["strategy"],
                "explanation": row["explanation"],
                "predicted_impact": row["predicted_impact"],
                "finding_title": row["finding_title"],
                "file_name": row["file_name"],
                "decision": row["decision"],
                "feedback": row["feedback"],
                "created_at": row["created_at"],
            }
            for row in candidates
        ],
        "benchmarks": [dict(row) for row in benchmarks],
    }


@router.post("/projects/{project_id}/findings/{finding_id}/candidates", status_code=201)
def generate_finding_candidates(
    project_id: UUID,
    finding_id: UUID,
    user: dict[str, str] = Depends(_require_individual),
) -> dict[str, Any]:
    with _connection() as connection:
        _project(connection, project_id, user["id"])
        finding = connection.execute(
            text(
                """
                SELECT f.id, f.analysis_id, f.file_id, f.description, f.severity, f.line_start,
                       f.fingerprint, f.file_id, pf.file_path, pf.file_name,
                       sc.name AS subcategory_name, c.name AS category_name
                FROM public.findings f
                JOIN public.analysis_runs ar ON ar.id = f.analysis_id
                JOIN public.projects p ON p.id = ar.project_id
                LEFT JOIN public.project_files pf ON pf.id = f.file_id
                LEFT JOIN public.issue_subcategories sc ON sc.id = f.subcategory_id
                LEFT JOIN public.issue_categories c ON c.id = sc.category_id
                WHERE f.id = :finding_id AND p.id = :project_id AND p.user_id = :user_id
                """
            ),
            {
                "finding_id": str(finding_id),
                "project_id": str(project_id),
                "user_id": user["id"],
            },
        ).mappings().first()
    if finding is None or not finding["file_path"]:
        raise HTTPException(status_code=404, detail="Finding or its source file was not found.")
    path = _owned_storage_path(str(finding["file_path"]), user["id"], str(project_id))
    if not path.is_file():
        raise HTTPException(status_code=410, detail="The finding's source file is no longer available.")
    match = re.search(r":(C\d+(?:\.S\d+)?):\d+$", str(finding["fingerprint"] or ""))
    subcategory_code = match.group(1) if match else ""
    description = str(finding["description"] or "")
    issue_description, separator, suggestion = description.partition("\nSuggested optimization: ")
    detection = {
        "category_id": subcategory_code.split(".", 1)[0] if subcategory_code else "",
        "category_name": finding["category_name"] or "Uncategorized",
        "subcategory_id": subcategory_code,
        "subcategory_name": finding["subcategory_name"] or finding["title"],
        "description": issue_description,
        "suggestion": suggestion if separator else "Review this pattern and optimize it without changing behavior.",
        "severity": finding["severity"] or "low",
        "location": {"line": finding["line_start"], "file": finding["file_name"]},
    }
    try:
        if path.stat().st_size > _MAX_AI_SOURCE_BYTES:
            raise HTTPException(
                status_code=413,
                detail="AI candidate generation is limited to source files of 256 KiB or less.",
            )
        original_code = path.read_text(encoding="utf-8")
    except HTTPException:
        raise
    except UnicodeError as error:
        raise HTTPException(status_code=415, detail="The source file is not valid UTF-8 text.") from error
    except OSError as error:
        raise HTTPException(status_code=410, detail="The source file is no longer available.") from error
    try:
        result = generate_candidates(
            GenerateRequest(
                file_path=str(path),
                language="python",
                detections=[detection],
                num_candidates=3,
            )
        )
        generated = result.get("candidates", [])
        if not generated:
            raise HTTPException(status_code=502, detail="The model did not return any optimization candidates.")
        if any(not str(candidate.get("source_code") or "").strip() for candidate in generated):
            raise HTTPException(status_code=502, detail="The model returned an empty optimization candidate.")
    except HTTPException as error:
        with _connection(write=True) as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO public.llm_generations
                        (analysis_id, finding_id, original_code, model_name, status, error_message)
                    VALUES (:analysis_id, :finding_id, :original_code, :model_name, 'FAILED', :error)
                    """
                ),
                {
                    "analysis_id": str(finding["analysis_id"]),
                    "finding_id": str(finding_id),
                    "original_code": original_code,
                    "model_name": None,
                    "error": error.detail if isinstance(error.detail, str) else str(error.detail),
                },
            )
        raise

    stored_candidates = []
    with _connection(write=True) as connection:
        for candidate in generated:
            generated_code = str(candidate.get("source_code") or "")
            generation_id = uuid4()
            candidate_id = uuid4()
            connection.execute(
                text(
                    """
                    INSERT INTO public.llm_generations
                        (id, analysis_id, finding_id, original_code, generated_code, model_name, status)
                    VALUES (:id, :analysis_id, :finding_id, :original_code, :generated_code, :model_name, 'SUCCEEDED')
                    """
                ),
                {
                    "id": str(generation_id),
                    "analysis_id": str(finding["analysis_id"]),
                    "finding_id": str(finding_id),
                    "original_code": original_code,
                    "generated_code": generated_code,
                    "model_name": result.get("model"),
                },
            )
            connection.execute(
                text(
                    """
                    INSERT INTO public.optimization_candidates
                        (id, finding_id, generation_id, original_code, optimized_code, ranking_score,
                         verification_status, execution_status, strategy, explanation, predicted_impact)
                    VALUES
                        (:id, :finding_id, :generation_id, :original_code, :optimized_code, :ranking_score,
                         'UNVERIFIED', 'NOT_RUN', :strategy, :explanation, :predicted_impact)
                    """
                ),
                {
                    "id": str(candidate_id),
                    "finding_id": str(finding_id),
                    "generation_id": str(generation_id),
                    "original_code": original_code,
                    "optimized_code": generated_code,
                    "ranking_score": candidate.get("score"),
                    "strategy": candidate.get("strategy"),
                    "explanation": candidate.get("explanation"),
                    "predicted_impact": candidate.get("predicted_impact"),
                },
            )
            stored_candidates.append(
                {
                    "id": str(candidate_id),
                    "finding_id": str(finding_id),
                    "original_code": original_code,
                    "optimized_code": generated_code,
                    "ranking_score": candidate.get("score"),
                    "verification_status": "UNVERIFIED",
                    "execution_status": "NOT_RUN",
                    "strategy": candidate.get("strategy"),
                    "explanation": candidate.get("explanation"),
                    "predicted_impact": candidate.get("predicted_impact"),
                }
            )
    return {"candidates": stored_candidates, "count": len(stored_candidates), "model": result.get("model")}


@router.post("/projects/{project_id}/candidates/{candidate_id}/decision")
def record_candidate_decision(
    project_id: UUID,
    candidate_id: UUID,
    request: DecisionWrite,
    user: dict[str, str] = Depends(_require_individual),
) -> dict[str, Any]:
    with _connection(write=True) as connection:
        _project(connection, project_id, user["id"])
        candidate = connection.execute(
            text(
                """
                SELECT oc.id FROM public.optimization_candidates oc
                JOIN public.findings f ON f.id = oc.finding_id
                JOIN public.analysis_runs ar ON ar.id = f.analysis_id
                JOIN public.projects p ON p.id = ar.project_id
                WHERE oc.id = :candidate_id AND p.id = :project_id AND p.user_id = :user_id
                """
            ),
            {
                "candidate_id": str(candidate_id),
                "project_id": str(project_id),
                "user_id": user["id"],
            },
        ).first()
        if candidate is None:
            raise HTTPException(status_code=404, detail="Optimization candidate not found.")
        existing = connection.execute(
            text(
                """
                SELECT id FROM public.optimization_decisions
                WHERE candidate_id = :candidate_id AND user_id = :user_id
                ORDER BY decided_at DESC LIMIT 1
                """
            ),
            {"candidate_id": str(candidate_id), "user_id": user["id"]},
        ).scalar()
        if existing:
            decision = connection.execute(
                text(
                    """
                    UPDATE public.optimization_decisions
                    SET decision = :decision, feedback = :feedback, decided_at = NOW()
                    WHERE id = :id
                    RETURNING id, decision, feedback, decided_at
                    """
                ),
                {
                    "id": existing,
                    "decision": request.decision,
                    "feedback": request.feedback,
                },
            ).mappings().one()
        else:
            decision = connection.execute(
                text(
                    """
                    INSERT INTO public.optimization_decisions (candidate_id, user_id, decision, feedback)
                    VALUES (:candidate_id, :user_id, :decision, :feedback)
                    RETURNING id, decision, feedback, decided_at
                    """
                ),
                {
                    "candidate_id": str(candidate_id),
                    "user_id": user["id"],
                    "decision": request.decision,
                    "feedback": request.feedback,
                },
            ).mappings().one()
    return {
        "id": str(decision["id"]),
        "decision": decision["decision"],
        "feedback": decision["feedback"],
        "decided_at": decision["decided_at"],
    }


@router.get("/projects/{project_id}/report.csv")
def project_report(
    project_id: UUID,
    user: dict[str, str] = Depends(_require_individual),
) -> Response:
    details = project_detail(project_id, user)
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["record_type", "project", "timestamp", "status", "file", "category", "issue", "severity", "line", "details"])
    project = details["project"]
    for analysis in details["analyses"]:
        writer.writerow(["analysis", project["name"], analysis["created_at"], analysis["status"], "", "", "", "", "", json.dumps(analysis["summary"] or {})])
    for finding in details["findings"]:
        writer.writerow(["finding", project["name"], finding["created_at"], "", finding["file_name"], finding["category_name"], finding["subcategory_name"], finding["severity"], finding["line_start"], finding["description"]])
    for candidate in details["candidates"]:
        writer.writerow(["candidate", project["name"], candidate["created_at"], candidate["decision"] or candidate["verification_status"], candidate["file_name"], "", candidate["finding_title"], "", "", candidate["explanation"] or candidate["strategy"] or ""])
    for benchmark in details["benchmarks"]:
        writer.writerow(["benchmark", project["name"], benchmark["created_at"], benchmark["status"], "", "", benchmark["run_type"], "", "", json.dumps({"energy_kwh": benchmark["energy_consumption_kwh"], "carbon_kg": benchmark["carbon_emissions_kg"], "execution_time_ms": benchmark["execution_time_ms"]})])
    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="oasis-project-{project_id}.csv"'},
    )


@router.get("/projects/{project_id}/files/{file_id}/content")
def read_project_file(
    project_id: UUID,
    file_id: UUID,
    user: dict[str, str] = Depends(_require_individual),
) -> PlainTextResponse:
    with _connection() as connection:
        _project(connection, project_id, user["id"])
        row = connection.execute(
            text(
                """
                SELECT file_name, file_path FROM public.project_files
                WHERE id = :file_id AND project_id = :project_id
                """
            ),
            {"file_id": str(file_id), "project_id": str(project_id)},
        ).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Project file not found.")
    path = _owned_storage_path(str(row["file_path"]), user["id"], str(project_id))
    try:
        if path.stat().st_size > _MAX_PREVIEW_BYTES:
            raise HTTPException(status_code=413, detail="Previews are limited to 2 MiB; the uploaded file is unchanged.")
        source = path.read_text(encoding="utf-8")
    except HTTPException:
        raise
    except UnicodeError as error:
        raise HTTPException(status_code=415, detail="This file is not valid UTF-8 text.") from error
    except OSError as error:
        raise HTTPException(status_code=410, detail="The stored source file is unavailable.") from error
    return PlainTextResponse(source, headers={"Content-Disposition": "inline"})
