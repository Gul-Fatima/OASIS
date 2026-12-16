"""Organization-scoped company dashboard, team, projects, analytics and CI APIs."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import mimetypes
import os
import re
import secrets
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Generator, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field, HttpUrl
from sqlalchemy import Connection, text
from sqlalchemy.exc import SQLAlchemyError

from backend.auth_security import auth_secret_is_secure, read_token
from backend.company_schema import ensure_company_schema
from backend.database import engine
from backend.routes_candidates import GenerateRequest, generate_candidates
from backend.routes_user import (
    _MAX_AI_SOURCE_BYTES,
    _MAX_PROJECT_FILES,
    _MAX_PROJECT_STORAGE_BYTES,
    _MAX_UPLOAD_BYTES,
    _benchmark_comparisons,
    _ensure_taxonomy,
    _project_summary,
    _safe_archive_name,
    _zip_entries,
)
from modules.code_understanding.parser import parse_code
from modules.energy_detection.detector import detect_smells, summarise_detections

router = APIRouter(prefix="/api/company", tags=["company"])
_schema_lock = threading.Lock()
_schema_ready = False


class OrganizationPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    contact_email: str | None = Field(default=None, max_length=255)
    contact_phone: str | None = Field(default=None, max_length=50)
    website: str | None = Field(default=None, max_length=500)
    energy_warning_threshold: float | None = Field(default=None, ge=0, le=100)
    energy_failure_threshold: float | None = Field(default=None, ge=0, le=100)


class InvitationWrite(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    role: Literal["manager", "developer", "viewer"] = "developer"


class RoleWrite(BaseModel):
    role: Literal["owner", "manager", "developer", "viewer"]


class ProjectWrite(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    programming_language: str = Field(default="Python", min_length=1, max_length=50)
    repository_url: str | None = Field(default=None, max_length=2000)


class ProjectPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    programming_language: str | None = Field(default=None, min_length=1, max_length=50)
    repository_url: str | None = Field(default=None, max_length=2000)


class AssignmentWrite(BaseModel):
    user_id: UUID
    role: Literal["developer", "viewer"] = "developer"


class DecisionWrite(BaseModel):
    decision: Literal["ACCEPTED", "REJECTED"]
    feedback: str | None = Field(default=None, max_length=2000)


class CIIntegrationWrite(BaseModel):
    repository_url: HttpUrl
    branch_name: str = Field(default="main", min_length=1, max_length=255)
    warning_threshold: int = Field(default=1, ge=0, le=10000)
    failure_threshold: int = Field(default=5, ge=1, le=10000)
    is_enabled: bool = True


class CIFinding(BaseModel):
    fingerprint: str | None = Field(default=None, max_length=255)
    file: str = Field(min_length=1, max_length=500)
    title: str = Field(min_length=1, max_length=255)
    severity: str = Field(default="medium", max_length=30)
    category: str | None = Field(default=None, max_length=150)
    line: int | None = Field(default=None, ge=1)


class CIIngestRequest(BaseModel):
    pipeline_name: str = Field(default="GitHub Actions", max_length=200)
    commit_hash: str | None = Field(default=None, max_length=255)
    branch_name: str | None = Field(default=None, max_length=255)
    findings: list[CIFinding] = Field(default_factory=list, max_length=5000)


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
            detail="The company workspace database request failed. Check the PostgreSQL connection and schema.",
        ) from error


def _ensure_schema() -> None:
    global _schema_ready
    if _schema_ready:
        return
    with _schema_lock:
        if not _schema_ready:
            try:
                ensure_company_schema()
                with engine.begin() as connection:
                    connection.execute(
                        text(
                            """
                            DO $$
                            BEGIN
                                IF NOT EXISTS (
                                    SELECT 1 FROM pg_constraint
                                    WHERE conname = 'ci_pipeline_runs_integration_id_fkey'
                                      AND conrelid = 'public.ci_pipeline_runs'::regclass
                                ) THEN
                                    ALTER TABLE public.ci_pipeline_runs
                                        ADD CONSTRAINT ci_pipeline_runs_integration_id_fkey
                                        FOREIGN KEY (integration_id)
                                        REFERENCES public.company_ci_integrations(id) ON DELETE SET NULL;
                                END IF;
                            END
                            $$
                            """
                        )
                    )
            except SQLAlchemyError as error:
                raise HTTPException(
                    status_code=503,
                    detail="Could not prepare organization tables. Check PostgreSQL permissions and connectivity.",
                ) from error
            _schema_ready = True


def _require_company(
    authorization: str | None = Header(default=None),
    x_organization_id: str | None = Header(default=None),
) -> dict[str, str]:
    if not auth_secret_is_secure():
        raise HTTPException(
            status_code=503,
            detail="Company access is disabled until a strong AUTH_SECRET is configured.",
        )
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Sign in to access your organization.")
    payload = read_token(authorization.split(" ", 1)[1].strip())
    if payload is None:
        raise HTTPException(status_code=401, detail="Your session is invalid or has expired.")
    try:
        user_id = str(UUID(str(payload.get("sub"))))
        requested_org_id = str(UUID(x_organization_id)) if x_organization_id else None
    except (ValueError, TypeError, AttributeError) as error:
        raise HTTPException(status_code=401, detail="Your session is invalid or has expired.") from error

    _ensure_schema()
    with _connection() as connection:
        user = connection.execute(
            text("SELECT id, email, full_name, is_active FROM public.users WHERE id = :id"),
            {"id": user_id},
        ).mappings().first()
        if user is None or not user["is_active"]:
            raise HTTPException(status_code=401, detail="This account is unavailable.")
        memberships = connection.execute(
            text(
                """
                SELECT o.id AS organization_id, o.name AS organization_name,
                       o.is_active AS organization_active, om.role
                FROM public.organization_members om
                JOIN public.organizations o ON o.id = om.organization_id
                WHERE om.user_id = :user_id AND om.is_active
                ORDER BY o.created_at, o.id
                """
            ),
            {"user_id": user_id},
        ).mappings().all()
    active_memberships = [row for row in memberships if row["organization_active"]]
    if requested_org_id:
        membership = next((row for row in active_memberships if str(row["organization_id"]) == requested_org_id), None)
    elif len(active_memberships) == 1:
        membership = active_memberships[0]
    elif len(active_memberships) > 1:
        raise HTTPException(status_code=400, detail="Select an organization using the X-Organization-ID header.")
    else:
        membership = None
    if membership is None:
        raise HTTPException(status_code=403, detail="You are not an active member of this organization.")
    return {
        "id": user_id,
        "full_name": user["full_name"] or "",
        "email": user["email"],
        "organization_id": str(membership["organization_id"]),
        "organization_name": membership["organization_name"],
        "role": membership["role"],
    }


def _require_any_user(authorization: str | None = Header(default=None)) -> dict[str, str]:
    if not auth_secret_is_secure():
        raise HTTPException(status_code=503, detail="Company access is disabled until a strong AUTH_SECRET is configured.")
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Sign in to accept an organization invitation.")
    payload = read_token(authorization.split(" ", 1)[1].strip())
    if payload is None:
        raise HTTPException(status_code=401, detail="Your session is invalid or has expired.")
    try:
        user_id = str(UUID(str(payload.get("sub"))))
    except (ValueError, TypeError, AttributeError) as error:
        raise HTTPException(status_code=401, detail="Your session is invalid or has expired.") from error
    _ensure_schema()
    with _connection() as connection:
        user = connection.execute(
            text("SELECT id, email, full_name, is_active FROM public.users WHERE id = :id"),
            {"id": user_id},
        ).mappings().first()
    if user is None or not user["is_active"]:
        raise HTTPException(status_code=401, detail="This account is unavailable.")
    return {"id": user_id, "email": user["email"], "full_name": user["full_name"] or ""}


def _require_role(context: dict[str, str], *roles: str) -> None:
    if context["role"] not in roles:
        raise HTTPException(status_code=403, detail="Your organization role does not allow this action.")


def _audit(connection: Connection, context: dict[str, str], action: str, target_type: str, target_id: str | None, details: dict[str, Any]) -> None:
    connection.execute(
        text(
            """
            INSERT INTO public.organization_activity_logs
                (id, organization_id, actor_id, action, target_type, target_id, details)
            VALUES (:id, :organization_id, :actor_id, :action, :target_type, :target_id, CAST(:details AS jsonb))
            """
        ),
        {
            "id": str(uuid4()),
            "organization_id": context["organization_id"],
            "actor_id": context["id"],
            "action": action,
            "target_type": target_type,
            "target_id": target_id,
            "details": json.dumps(details),
        },
    )


def _project(connection: Connection, project_id: UUID, context: dict[str, str], *, write: bool = False) -> Any:
    row = connection.execute(
        text(
            """
            SELECT p.id, p.user_id, p.organization_id, p.name, p.description,
                   p.programming_language, p.repository_url, p.organization_status,
                   p.archived_at, p.created_at, p.updated_at
            FROM public.projects p
            WHERE p.id = :project_id AND p.organization_id = :organization_id
            """
        ),
        {"project_id": str(project_id), "organization_id": context["organization_id"]},
    ).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Company project not found.")
    if row["archived_at"] is not None and write:
        raise HTTPException(status_code=409, detail="Archived projects are read-only.")
    if context["role"] in {"developer", "viewer"}:
        assignment = connection.execute(
            text(
                """
                SELECT 1 FROM public.project_assignments
                WHERE project_id = :project_id AND user_id = :user_id
                  AND (:write = FALSE OR role = 'developer')
                """
            ),
            {"project_id": str(project_id), "user_id": context["id"], "write": write},
        ).first()
        if not assignment:
            raise HTTPException(status_code=403, detail="You are not assigned to this project with the required permissions.")
    if write and context["role"] == "viewer":
        raise HTTPException(status_code=403, detail="Viewer access is read-only.")
    return row


def _storage_root() -> Path:
    configured = os.getenv("OASIS_UPLOAD_DIR")
    return Path(configured).expanduser().resolve() if configured else (Path.home() / ".oasis" / "uploads").resolve()


def _company_file_path(path_value: str, organization_id: str, project_id: str) -> Path:
    root = (_storage_root() / "organizations" / organization_id / project_id).resolve()
    path = Path(path_value).resolve()
    try:
        path.relative_to(root)
    except ValueError as error:
        raise HTTPException(status_code=500, detail="A stored source file is outside the organization's private storage.") from error
    return path


def _project_summary_company(row: Any) -> dict[str, Any]:
    result = _project_summary(row)
    result.update(
        {
            "repository_url": row["repository_url"],
            "status": "archived" if row["archived_at"] else row["organization_status"],
            "archived_at": row["archived_at"],
            "created_by": str(row["user_id"]),
        }
    )
    return result


def _email(value: str) -> str:
    result = value.strip().lower()
    if "@" not in result or "." not in result.rsplit("@", 1)[-1]:
        raise HTTPException(status_code=422, detail="Enter a valid email address.")
    return result


def _org_rollup(connection: Connection, org_id: str) -> dict[str, Any]:
    row = connection.execute(
        text(
            """
            SELECT
                (SELECT COUNT(*) FROM public.organization_members om
                 JOIN public.users u ON u.id = om.user_id
                 WHERE om.organization_id = :org_id AND om.is_active AND u.is_active) AS members,
                (SELECT COUNT(*) FROM public.organization_members om
                 JOIN public.users u ON u.id = om.user_id
                 WHERE om.organization_id = :org_id AND om.is_active AND u.is_active
                   AND om.role = 'developer') AS developers,
                (SELECT COUNT(*) FROM public.projects p
                 WHERE p.organization_id = :org_id AND p.archived_at IS NULL) AS projects,
                (SELECT COUNT(*) FROM public.analysis_runs ar JOIN public.projects p ON p.id = ar.project_id
                 WHERE p.organization_id = :org_id) AS analyses,
                (SELECT COUNT(*) FROM public.findings f JOIN public.analysis_runs ar ON ar.id = f.analysis_id
                 JOIN public.projects p ON p.id = ar.project_id WHERE p.organization_id = :org_id) AS findings,
                (SELECT COUNT(*) FROM public.optimization_candidates oc JOIN public.findings f ON f.id = oc.finding_id
                 JOIN public.analysis_runs ar ON ar.id = f.analysis_id JOIN public.projects p ON p.id = ar.project_id
                 WHERE p.organization_id = :org_id) AS candidates,
                (SELECT COUNT(*) FROM public.optimization_decisions od
                 JOIN public.optimization_candidates oc ON oc.id = od.candidate_id
                 JOIN public.findings f ON f.id = oc.finding_id JOIN public.analysis_runs ar ON ar.id = f.analysis_id
                 JOIN public.projects p ON p.id = ar.project_id
                 WHERE p.organization_id = :org_id AND od.decision = 'ACCEPTED') AS accepted,
                (SELECT COUNT(*) FROM public.benchmark_runs br JOIN public.projects p ON p.id = br.project_id
                 WHERE p.organization_id = :org_id) AS benchmarks
            """
        ),
        {"org_id": org_id},
    ).mappings().one()
    return {key: int(row[key]) for key in row.keys()}


def _last_days(values: dict[str, int], count: int = 14) -> list[dict[str, Any]]:
    today = datetime.now(timezone.utc).date()
    return [
        {"date": (today - timedelta(days=offset)).isoformat(), "count": values.get((today - timedelta(days=offset)).isoformat(), 0)}
        for offset in range(count - 1, -1, -1)
    ]


def _org_benchmark_metrics(
    connection: Connection,
    org_id: str,
) -> tuple[
    float | None,
    float | None,
    list[dict[str, Any]],
    list[dict[str, Any]],
    dict[str, float | None],
    dict[str, dict[str, float]],
]:
    rows = connection.execute(
        text(
            """
            SELECT br.project_id, p.name AS project_name, br.candidate_id, br.run_type,
                   br.execution_time_ms, br.cpu_usage_percent, br.memory_usage_mb,
                   br.energy_consumption_kwh, br.carbon_emissions_kg, br.status, br.created_at
            FROM public.benchmark_runs br
            JOIN public.projects p ON p.id = br.project_id
            WHERE p.organization_id = :org_id
            ORDER BY br.created_at DESC LIMIT 5000
            """
        ),
        {"org_id": org_id},
    ).mappings().all()
    savings, carbon, comparisons = _benchmark_comparisons(rows)
    project_by_candidate = {
        str(row["candidate_id"]): str(row["project_name"])
        for row in rows
        if row["candidate_id"] is not None
    }
    for comparison in comparisons:
        comparison["project_name"] = project_by_candidate.get(str(comparison["candidate_id"]), "Unknown project")
    energy_by_project: dict[str, dict[str, Any]] = {}
    metric_fields = ("execution_time_ms", "cpu_usage_percent", "memory_usage_mb")
    metric_values: dict[str, list[float]] = {field: [] for field in metric_fields}
    savings_by_day: dict[str, dict[str, float]] = {}
    for row in rows:
        if str(row["status"] or "").upper() not in {"SUCCESS", "SUCCESSFUL", "SUCCEEDED", "COMPLETED", "MEASURED"}:
            continue
        entry = energy_by_project.setdefault(
            str(row["project_id"]),
            {
                "project_id": str(row["project_id"]),
                "project_name": row["project_name"],
                "energy_kwh": 0.0,
                "carbon_kg": 0.0,
                "runs": 0,
                **{f"_{field}": [] for field in metric_fields},
            },
        )
        if row["energy_consumption_kwh"] is not None:
            entry["energy_kwh"] += float(row["energy_consumption_kwh"])
        if row["carbon_emissions_kg"] is not None:
            entry["carbon_kg"] += float(row["carbon_emissions_kg"])
        entry["runs"] += 1
        for field in metric_fields:
            if row[field] is not None:
                value = float(row[field])
                metric_values[field].append(value)
                entry[f"_{field}"].append(value)

    def mean(values: list[float]) -> float | None:
        return sum(values) / len(values) if values else None

    for entry in energy_by_project.values():
        for field in metric_fields:
            entry[field] = mean(entry.pop(f"_{field}"))
    for comparison in comparisons:
        created_at = comparison.get("created_at")
        if created_at is None:
            continue
        day = created_at.date().isoformat()
        totals = savings_by_day.setdefault(day, {"energy_saved_kwh": 0.0, "carbon_reduced_kg": 0.0})
        if comparison["energy_saved_kwh"] is not None:
            totals["energy_saved_kwh"] += comparison["energy_saved_kwh"]
        if comparison["carbon_reduced_kg"] is not None:
            totals["carbon_reduced_kg"] += comparison["carbon_reduced_kg"]
    return (
        savings,
        carbon,
        comparisons,
        list(energy_by_project.values()),
        {field: mean(values) for field, values in metric_values.items()},
        savings_by_day,
    )


def _project_finding_breakdown(connection: Connection, org_id: str) -> list[dict[str, Any]]:
    rows = connection.execute(
        text(
            """
            SELECT p.id AS project_id, p.name AS project_name, COUNT(f.id)::int AS findings,
                   COUNT(*) FILTER (WHERE lower(COALESCE(f.severity, '')) IN ('critical', 'high'))::int AS high_findings,
                   COUNT(*) FILTER (WHERE lower(COALESCE(f.severity, '')) = 'medium')::int AS medium_findings,
                   COUNT(*) FILTER (WHERE lower(COALESCE(f.severity, '')) = 'low')::int AS low_findings
            FROM public.projects p
            LEFT JOIN public.analysis_runs ar ON ar.project_id = p.id
            LEFT JOIN public.findings f ON f.analysis_id = ar.id
            WHERE p.organization_id = :org_id AND p.archived_at IS NULL
            GROUP BY p.id, p.name ORDER BY findings DESC, p.name
            """
        ),
        {"org_id": org_id},
    ).mappings().all()
    return [dict(row) for row in rows]


@router.get("/context")
def company_context(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    if not auth_secret_is_secure():
        raise HTTPException(status_code=503, detail="Company access is disabled until a strong AUTH_SECRET is configured.")
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Sign in to view company memberships.")
    payload = read_token(authorization.split(" ", 1)[1].strip())
    if payload is None:
        raise HTTPException(status_code=401, detail="Your session is invalid or has expired.")
    try:
        user_id = str(UUID(str(payload.get("sub"))))
    except (ValueError, TypeError, AttributeError) as error:
        raise HTTPException(status_code=401, detail="Your session is invalid or has expired.") from error
    _ensure_schema()
    with _connection() as connection:
        user = connection.execute(
            text("SELECT is_active FROM public.users WHERE id = :id"),
            {"id": user_id},
        ).mappings().first()
        if user is None or not user["is_active"]:
            raise HTTPException(status_code=401, detail="This account is unavailable.")
        rows = connection.execute(
            text(
                """
                SELECT o.id, o.name, o.is_active AS organization_active, om.role
                FROM public.organization_members om JOIN public.organizations o ON o.id = om.organization_id
                WHERE om.user_id = :user_id AND om.is_active AND o.is_active
                ORDER BY o.created_at, o.id
                """
            ),
            {"user_id": user_id},
        ).mappings().all()
    return {
        "organizations": [
            {"id": str(row["id"]), "name": row["name"], "role": row["role"]}
            for row in rows
        ]
    }


@router.get("/dashboard")
def company_dashboard(context: dict[str, str] = Depends(_require_company)) -> dict[str, Any]:
    org_id = context["organization_id"]
    with _connection() as connection:
        stats = _org_rollup(connection, org_id)
        severity_rows = connection.execute(
            text(
                """
                SELECT lower(COALESCE(f.severity, 'unknown')) AS severity, COUNT(*)::int AS count
                FROM public.findings f JOIN public.analysis_runs ar ON ar.id = f.analysis_id
                JOIN public.projects p ON p.id = ar.project_id
                WHERE p.organization_id = :org_id GROUP BY lower(COALESCE(f.severity, 'unknown'))
                """
            ),
            {"org_id": org_id},
        ).mappings().all()
        analysis_rows = connection.execute(
            text(
                """
                SELECT TO_CHAR(DATE_TRUNC('day', ar.created_at), 'YYYY-MM-DD') AS day, COUNT(*)::int AS count
                FROM public.analysis_runs ar JOIN public.projects p ON p.id = ar.project_id
                WHERE p.organization_id = :org_id AND ar.created_at >= NOW() - INTERVAL '13 days'
                GROUP BY DATE_TRUNC('day', ar.created_at)
                """
            ),
            {"org_id": org_id},
        ).mappings().all()
        team_activity_rows = connection.execute(
            text(
                """
                SELECT u.id AS user_id, u.full_name, u.email, COUNT(ar.id)::int AS analyses,
                       MAX(ar.created_at) AS last_activity
                FROM public.organization_members om
                JOIN public.users u ON u.id = om.user_id
                LEFT JOIN public.projects p ON p.organization_id = om.organization_id
                    AND (p.created_by = u.id OR EXISTS (
                        SELECT 1 FROM public.project_assignments pa
                        WHERE pa.project_id = p.id AND pa.user_id = u.id
                    ))
                LEFT JOIN public.analysis_runs ar ON ar.project_id = p.id AND ar.created_at >= NOW() - INTERVAL '13 days'
                WHERE om.organization_id = :org_id AND om.is_active AND u.is_active
                GROUP BY u.id, u.full_name, u.email
                ORDER BY analyses DESC, last_activity DESC NULLS LAST LIMIT 20
                """
            ),
            {"org_id": org_id},
        ).mappings().all()
        optimization_rows = connection.execute(
            text(
                """
                SELECT TO_CHAR(DATE_TRUNC('day', od.decided_at), 'YYYY-MM-DD') AS day,
                       lower(od.decision) AS decision, COUNT(*)::int AS count
                FROM public.optimization_decisions od
                JOIN public.optimization_candidates oc ON oc.id = od.candidate_id
                JOIN public.findings f ON f.id = oc.finding_id
                JOIN public.analysis_runs ar ON ar.id = f.analysis_id
                JOIN public.projects p ON p.id = ar.project_id
                WHERE p.organization_id = :org_id AND od.decided_at >= NOW() - INTERVAL '13 days'
                GROUP BY DATE_TRUNC('day', od.decided_at), lower(od.decision)
                """
            ),
            {"org_id": org_id},
        ).mappings().all()
        savings, carbon, comparisons, project_energy, benchmark_metrics, savings_by_day = _org_benchmark_metrics(connection, org_id)
        project_findings = _project_finding_breakdown(connection, org_id)
        recent_activity = connection.execute(
            text(
                """
                SELECT l.id, l.action, l.target_type, l.target_id, l.details,
                       u.full_name AS actor_name, l.created_at
                FROM public.organization_activity_logs l LEFT JOIN public.users u ON u.id = l.actor_id
                WHERE l.organization_id = :org_id ORDER BY l.created_at DESC LIMIT 15
                """
            ),
            {"org_id": org_id},
        ).mappings().all()
        project_activity = connection.execute(
            text(
                """
                SELECT TO_CHAR(DATE_TRUNC('day', ar.created_at), 'YYYY-MM-DD') AS day, COUNT(*)::int AS count
                FROM public.analysis_runs ar JOIN public.projects p ON p.id = ar.project_id
                WHERE p.organization_id = :org_id AND ar.created_at >= NOW() - INTERVAL '13 days'
                GROUP BY DATE_TRUNC('day', ar.created_at)
                """
            ),
            {"org_id": org_id},
        ).mappings().all()

    severity = {str(row["severity"]): int(row["count"]) for row in severity_rows}
    activity_values = {str(row["day"]): int(row["count"]) for row in analysis_rows}
    project_activity_values = {str(row["day"]): int(row["count"]) for row in project_activity}
    optimization_values: dict[str, dict[str, int]] = {}
    for row in optimization_rows:
        optimization_values.setdefault(str(row["day"]), {})[str(row["decision"])] = int(row["count"])
    return {
        "organization": {
            "id": org_id,
            "name": context["organization_name"],
            "role": context["role"],
        },
        "stats": {
            **stats,
            "energy_saved_kwh": savings,
            "carbon_reduced_kg": carbon,
            "average_execution_time_ms": benchmark_metrics["execution_time_ms"],
            "average_cpu_usage_percent": benchmark_metrics["cpu_usage_percent"],
            "average_memory_usage_mb": benchmark_metrics["memory_usage_mb"],
        },
        "charts": {
            "project_energy": project_energy,
            "project_performance": project_energy,
            "project_findings": project_findings,
            "optimization_performance": [
                {"date": day["date"], **optimization_values.get(day["date"], {"accepted": 0, "rejected": 0})}
                for day in _last_days({})
            ],
            "team_project_activity": [dict(row) for row in team_activity_rows],
            "project_activity": _last_days(project_activity_values),
            "analysis_activity": _last_days(activity_values),
            "energy_savings": [
                {
                    "date": day["date"],
                    "energy_saved_kwh": savings_by_day.get(day["date"], {}).get("energy_saved_kwh"),
                    "carbon_reduced_kg": savings_by_day.get(day["date"], {}).get("carbon_reduced_kg"),
                }
                for day in _last_days({})
            ],
            "issue_severity": severity,
            "benchmark_comparisons": comparisons,
        },
        "recent_activity": [dict(row) for row in recent_activity],
        "savings_basis": "Verified benchmark comparisons only. Predicted model impact is not included.",
    }


@router.get("/organization")
def get_organization(context: dict[str, str] = Depends(_require_company)) -> dict[str, Any]:
    with _connection() as connection:
        row = connection.execute(
            text(
                """
                SELECT id, name, description, contact_email, contact_phone, website, created_at,
                       updated_at, energy_warning_threshold, energy_failure_threshold
                FROM public.organizations WHERE id = :id
                """
            ),
            {"id": context["organization_id"]},
        ).mappings().one()
        stats = _org_rollup(connection, context["organization_id"])
    return {"organization": {**dict(row), "id": str(row["id"]), "role": context["role"]}, "stats": stats}


@router.patch("/organization")
def update_organization(
    request: OrganizationPatch,
    context: dict[str, str] = Depends(_require_company),
) -> dict[str, Any]:
    _require_role(context, "owner", "manager")
    values = request.model_dump(exclude_unset=True)
    if not values:
        raise HTTPException(status_code=400, detail="Provide at least one organization field to update.")
    if any(values.get(field) is None for field in ("name",) if field in values):
        raise HTTPException(status_code=422, detail="Organization name cannot be empty.")
    if "name" in values:
        values["name"] = values["name"].strip()
        if not values["name"]:
            raise HTTPException(status_code=422, detail="Organization name cannot be empty.")
    with _connection(write=True) as connection:
        current = connection.execute(
            text("SELECT energy_warning_threshold, energy_failure_threshold FROM public.organizations WHERE id = :id FOR UPDATE"),
            {"id": context["organization_id"]},
        ).mappings().one()
        warning = values.get("energy_warning_threshold", current["energy_warning_threshold"])
        failure = values.get("energy_failure_threshold", current["energy_failure_threshold"])
        if failure < warning:
            raise HTTPException(status_code=422, detail="The failure threshold must be at least the warning threshold.")
        assignments = [f"{key} = :{key}" for key in values]
        assignments.append("updated_at = NOW()")
        connection.execute(
            text(f"UPDATE public.organizations SET {', '.join(assignments)} WHERE id = :id"),
            {"id": context["organization_id"], **values},
        )
        if "name" in values:
            connection.execute(
                text(
                    """
                    UPDATE public.users SET company_name = :name
                    WHERE id IN (SELECT user_id FROM public.organization_members WHERE organization_id = :id)
                    """
                ),
                {"name": values["name"], "id": context["organization_id"]},
            )
        _audit(connection, context, "organization.updated", "organization", context["organization_id"], values)
    return get_organization(context)


@router.get("/team")
def list_team(context: dict[str, str] = Depends(_require_company)) -> dict[str, Any]:
    with _connection() as connection:
        members = connection.execute(
            text(
                """
                SELECT u.id, u.full_name, u.email, u.is_active AS user_active, u.created_at,
                       om.role, om.is_active AS membership_active, om.joined_at,
                       COUNT(DISTINCT pa.project_id)::int AS assigned_projects,
                       COUNT(DISTINCT ar.id)::int AS analyses,
                       MAX(ar.created_at) AS last_activity
                FROM public.organization_members om
                JOIN public.users u ON u.id = om.user_id
                LEFT JOIN public.project_assignments pa ON pa.user_id = u.id
                    AND pa.project_id IN (SELECT id FROM public.projects WHERE organization_id = :org_id)
                LEFT JOIN public.analysis_runs ar ON ar.project_id = pa.project_id
                WHERE om.organization_id = :org_id
                GROUP BY u.id, om.role, om.is_active, om.joined_at
                ORDER BY CASE om.role WHEN 'owner' THEN 0 WHEN 'manager' THEN 1 WHEN 'developer' THEN 2 ELSE 3 END,
                         u.full_name, u.email
                """
            ),
            {"org_id": context["organization_id"]},
        ).mappings().all()
        invitations = connection.execute(
            text(
                """
                SELECT i.id, i.email, i.role, i.status, i.expires_at, i.created_at,
                       u.full_name AS invited_by_name
                FROM public.organization_invitations i LEFT JOIN public.users u ON u.id = i.invited_by
                WHERE i.organization_id = :org_id AND i.status IN ('pending', 'accepted', 'expired')
                ORDER BY i.created_at DESC LIMIT 200
                """
            ),
            {"org_id": context["organization_id"]},
        ).mappings().all()
    now = datetime.now(timezone.utc)
    return {
        "members": [
            {
                "id": str(row["id"]),
                "full_name": row["full_name"] or "",
                "email": row["email"],
                "role": row["role"],
                "is_active": bool(row["user_active"] and row["membership_active"]),
                "joined_at": row["joined_at"],
                "assigned_projects": row["assigned_projects"],
                "analyses": row["analyses"],
                "last_activity": row["last_activity"],
            }
            for row in members
        ],
        "invitations": [
            {
                "id": str(row["id"]),
                "email": row["email"],
                "role": row["role"],
                "status": "expired" if row["status"] == "pending" and row["expires_at"] <= now else row["status"],
                "expires_at": row["expires_at"],
                "created_at": row["created_at"],
                "invited_by_name": row["invited_by_name"],
            }
            for row in invitations
        ],
    }


@router.post("/invitations", status_code=201)
def invite_member(
    request: InvitationWrite,
    context: dict[str, str] = Depends(_require_company),
) -> dict[str, Any]:
    _require_role(context, "owner", "manager")
    email = _email(request.email)
    if email == context["email"].lower() and request.role != "owner":
        raise HTTPException(status_code=409, detail="You are already an organization member.")
    raw_token = secrets.token_urlsafe(36)
    token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
    invitation_id = uuid4()
    with _connection(write=True) as connection:
        existing_member = connection.execute(
            text(
                """
                SELECT 1 FROM public.organization_members om
                JOIN public.users u ON u.id = om.user_id
                WHERE om.organization_id = :org_id AND lower(u.email) = :email AND om.is_active
                """
            ),
            {"org_id": context["organization_id"], "email": email},
        ).first()
        if existing_member:
            raise HTTPException(status_code=409, detail="This email already belongs to an active team member.")
        existing_invitation = connection.execute(
            text(
                """
                SELECT id FROM public.organization_invitations
                WHERE organization_id = :org_id AND lower(email) = :email AND status = 'pending'
                """
            ),
            {"org_id": context["organization_id"], "email": email},
        ).first()
        if existing_invitation:
            raise HTTPException(status_code=409, detail="A pending invitation already exists for this email.")
        row = connection.execute(
            text(
                """
                INSERT INTO public.organization_invitations
                    (id, organization_id, email, role, token_hash, invited_by, expires_at)
                VALUES (:id, :org_id, :email, :role, :token_hash, :invited_by, NOW() + INTERVAL '7 days')
                RETURNING id, email, role, status, expires_at, created_at
                """
            ),
            {
                "id": str(invitation_id),
                "org_id": context["organization_id"],
                "email": email,
                "role": request.role,
                "token_hash": token_hash,
                "invited_by": context["id"],
            },
        ).mappings().one()
        _audit(connection, context, "member.invited", "invitation", str(invitation_id), {"email": email, "role": request.role})
    return {
        "invitation": {**dict(row), "id": str(row["id"])},
        "invitation_token": raw_token,
        "email_delivery": "not_configured",
    }


@router.post("/invitations/accept")
def accept_invitation(
    token: str = Query(min_length=32, max_length=128),
    user: dict[str, str] = Depends(_require_any_user),
) -> dict[str, Any]:
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    with _connection(write=True) as connection:
        invitation = connection.execute(
            text(
                """
                SELECT id, organization_id, role, email, status, expires_at
                FROM public.organization_invitations
                WHERE token_hash = :token_hash FOR UPDATE
                """
            ),
            {"token_hash": token_hash},
        ).mappings().first()
        if invitation is None or invitation["status"] != "pending" or invitation["expires_at"] <= datetime.now(timezone.utc):
            raise HTTPException(status_code=400, detail="This invitation is invalid or expired.")
        if invitation["email"].lower() != user["email"].lower():
            raise HTTPException(status_code=403, detail="Sign in using the email address this invitation was sent to.")
        connection.execute(
            text(
                """
                INSERT INTO public.organization_members (organization_id, user_id, role, is_active)
                VALUES (:org_id, :user_id, :role, TRUE)
                ON CONFLICT (organization_id, user_id) DO UPDATE SET role = EXCLUDED.role, is_active = TRUE
                """
            ),
            {
                "org_id": str(invitation["organization_id"]),
                "user_id": user["id"],
                "role": invitation["role"],
            },
        )
        connection.execute(
            text(
                """
                UPDATE public.organization_invitations SET status = 'accepted', accepted_at = NOW()
                WHERE id = :id
                """
            ),
            {"id": str(invitation["id"])},
        )
        org = connection.execute(
            text("SELECT name FROM public.organizations WHERE id = :id"),
            {"id": str(invitation["organization_id"])},
        ).mappings().one()
        _audit(
            connection,
            {
                "organization_id": str(invitation["organization_id"]),
                "id": user["id"],
            },
            "member.joined",
            "user",
            user["id"],
            {"email": user["email"], "role": invitation["role"]},
        )
    return {"organization_id": str(invitation["organization_id"]), "organization_name": org["name"], "role": invitation["role"]}


@router.delete("/invitations/{invitation_id}", status_code=204)
def revoke_invitation(
    invitation_id: UUID,
    context: dict[str, str] = Depends(_require_company),
) -> Response:
    _require_role(context, "owner", "manager")
    with _connection(write=True) as connection:
        row = connection.execute(
            text(
                """
                UPDATE public.organization_invitations SET status = 'revoked'
                WHERE id = :id AND organization_id = :org_id AND status = 'pending'
                RETURNING email, role
                """
            ),
            {"id": str(invitation_id), "org_id": context["organization_id"]},
        ).mappings().first()
        if row is None:
            raise HTTPException(status_code=404, detail="Pending invitation not found.")
        _audit(connection, context, "invitation.revoked", "invitation", str(invitation_id), dict(row))
    return Response(status_code=204)


@router.patch("/team/{user_id}/role")
def update_member_role(
    user_id: UUID,
    request: RoleWrite,
    context: dict[str, str] = Depends(_require_company),
) -> dict[str, Any]:
    if context["role"] == "owner":
        allowed = {"owner", "manager", "developer", "viewer"}
    elif context["role"] == "manager":
        allowed = {"developer", "viewer"}
    else:
        allowed = set()
    if request.role not in allowed:
        raise HTTPException(status_code=403, detail="Your role cannot assign that organization role.")
    if str(user_id) == context["id"] and request.role != "owner":
        raise HTTPException(status_code=409, detail="You cannot remove your own owner role.")
    with _connection(write=True) as connection:
        row = connection.execute(
            text(
                """
                SELECT om.role, u.email FROM public.organization_members om
                JOIN public.users u ON u.id = om.user_id
                WHERE om.organization_id = :org_id AND om.user_id = :user_id
                FOR UPDATE
                """
            ),
            {"org_id": context["organization_id"], "user_id": str(user_id)},
        ).mappings().first()
        if row is None:
            raise HTTPException(status_code=404, detail="Organization member not found.")
        if row["role"] == "owner" and context["role"] != "owner":
            raise HTTPException(status_code=403, detail="Only an owner can change an owner's role.")
        connection.execute(
            text(
                """
                UPDATE public.organization_members SET role = :role
                WHERE organization_id = :org_id AND user_id = :user_id
                """
            ),
            {"role": request.role, "org_id": context["organization_id"], "user_id": str(user_id)},
        )
        _audit(connection, context, "member.role_changed", "user", str(user_id), {"email": row["email"], "from": row["role"], "to": request.role})
    return {"user_id": str(user_id), "role": request.role}


@router.delete("/team/{user_id}", status_code=204)
def remove_member(
    user_id: UUID,
    context: dict[str, str] = Depends(_require_company),
) -> Response:
    _require_role(context, "owner", "manager")
    if str(user_id) == context["id"]:
        raise HTTPException(status_code=409, detail="You cannot remove yourself from this organization.")
    with _connection(write=True) as connection:
        member = connection.execute(
            text(
                """
                SELECT om.role, u.email FROM public.organization_members om
                JOIN public.users u ON u.id = om.user_id
                WHERE om.organization_id = :org_id AND om.user_id = :user_id FOR UPDATE
                """
            ),
            {"org_id": context["organization_id"], "user_id": str(user_id)},
        ).mappings().first()
        if member is None:
            raise HTTPException(status_code=404, detail="Organization member not found.")
        if member["role"] == "owner":
            raise HTTPException(status_code=409, detail="Transfer or change the owner's role before removing them.")
        if context["role"] == "manager" and member["role"] == "manager":
            raise HTTPException(status_code=403, detail="Managers cannot remove other managers.")
        connection.execute(
            text(
                """
                UPDATE public.organization_members SET is_active = FALSE
                WHERE organization_id = :org_id AND user_id = :user_id
                """
            ),
            {"org_id": context["organization_id"], "user_id": str(user_id)},
        )
        connection.execute(
            text(
                """
                DELETE FROM public.project_assignments pa USING public.projects p
                WHERE pa.project_id = p.id AND p.organization_id = :org_id AND pa.user_id = :user_id
                """
            ),
            {"org_id": context["organization_id"], "user_id": str(user_id)},
        )
        _audit(connection, context, "member.removed", "user", str(user_id), {"email": member["email"], "role": member["role"]})
    return Response(status_code=204)


@router.get("/projects")
def company_projects(
    include_archived: bool = False,
    context: dict[str, str] = Depends(_require_company),
) -> dict[str, Any]:
    with _connection() as connection:
        filters = ["p.organization_id = :org_id"]
        params: dict[str, Any] = {"org_id": context["organization_id"], "user_id": context["id"]}
        if not include_archived:
            filters.append("p.archived_at IS NULL")
        if context["role"] in {"developer", "viewer"}:
            filters.append(
                "EXISTS (SELECT 1 FROM public.project_assignments pa WHERE pa.project_id = p.id AND pa.user_id = :user_id)"
            )
        rows = connection.execute(
            text(
                f"""
                SELECT p.id, p.user_id, p.name, p.description, p.programming_language,
                       p.repository_url, p.organization_status, p.archived_at, p.created_at, p.updated_at,
                       COUNT(DISTINCT ar.id)::int AS analysis_count,
                       COUNT(DISTINCT f.id)::int AS finding_count,
                       (SELECT ar2.status FROM public.analysis_runs ar2 WHERE ar2.project_id = p.id
                        ORDER BY ar2.created_at DESC LIMIT 1) AS latest_status,
                       (SELECT ar2.created_at FROM public.analysis_runs ar2 WHERE ar2.project_id = p.id
                        ORDER BY ar2.created_at DESC LIMIT 1) AS last_analysis
                FROM public.projects p LEFT JOIN public.analysis_runs ar ON ar.project_id = p.id
                LEFT JOIN public.findings f ON f.analysis_id = ar.id
                WHERE {' AND '.join(filters)}
                GROUP BY p.id ORDER BY p.updated_at DESC NULLS LAST, p.created_at DESC
                """
            ),
            params,
        ).mappings().all()
    return {
        "projects": [
            {
                **_project_summary_company(row),
                "analysis_count": row["analysis_count"],
                "finding_count": row["finding_count"],
                "latest_analysis_status": row["latest_status"],
                "last_analysis": row["last_analysis"],
            }
            for row in rows
        ],
        "count": len(rows),
    }


@router.post("/projects", status_code=201)
def create_company_project(
    request: ProjectWrite,
    context: dict[str, str] = Depends(_require_company),
) -> dict[str, Any]:
    _require_role(context, "owner", "manager")
    name = request.name.strip()
    language = request.programming_language.strip()
    if not name or not language:
        raise HTTPException(status_code=422, detail="Project name and programming language cannot be empty.")
    repository = str(request.repository_url) if request.repository_url else None
    project_id = uuid4()
    with _connection(write=True) as connection:
        row = connection.execute(
            text(
                """
                INSERT INTO public.projects
                    (id, user_id, organization_id, created_by, name, description, programming_language, repository_url)
                VALUES (:id, :user_id, :org_id, :created_by, :name, :description, :language, :repository)
                RETURNING id, user_id, name, description, programming_language, repository_url,
                          organization_status, archived_at, created_at, updated_at
                """
            ),
            {
                "id": str(project_id),
                "user_id": context["id"],
                "org_id": context["organization_id"],
                "created_by": context["id"],
                "name": name,
                "description": request.description,
                "language": language,
                "repository": repository,
            },
        ).mappings().one()
        if context["role"] in {"developer", "viewer"}:
            connection.execute(
                text(
                    """
                    INSERT INTO public.project_assignments (project_id, user_id, role, assigned_by)
                    VALUES (:project_id, :user_id, :role, :assigned_by)
                    """
                ),
                {
                    "project_id": str(project_id),
                    "user_id": context["id"],
                    "role": "developer" if context["role"] == "developer" else "viewer",
                    "assigned_by": context["id"],
                },
            )
        _audit(connection, context, "project.created", "project", str(project_id), {"name": name})
    return {"project": _project_summary_company(row)}


@router.patch("/projects/{project_id}")
def update_company_project(
    project_id: UUID,
    request: ProjectPatch,
    context: dict[str, str] = Depends(_require_company),
) -> dict[str, Any]:
    _require_role(context, "owner", "manager")
    values = request.model_dump(exclude_unset=True)
    if not values:
        raise HTTPException(status_code=400, detail="Provide a project field to update.")
    if "name" in values:
        values["name"] = (values["name"] or "").strip()
        if not values["name"]:
            raise HTTPException(status_code=422, detail="Project name cannot be empty.")
    if "programming_language" in values:
        values["programming_language"] = (values["programming_language"] or "").strip()
        if not values["programming_language"]:
            raise HTTPException(status_code=422, detail="Programming language cannot be empty.")
    if values.get("repository_url"):
        values["repository_url"] = str(values["repository_url"])
    assignments = [f"{field} = :{field}" for field in values]
    assignments.append("updated_at = NOW()")
    with _connection(write=True) as connection:
        _project(connection, project_id, context, write=True)
        row = connection.execute(
            text(
                f"""
                UPDATE public.projects SET {', '.join(assignments)}
                WHERE id = :project_id AND organization_id = :org_id
                RETURNING id, user_id, name, description, programming_language, repository_url,
                          organization_status, archived_at, created_at, updated_at
                """
            ),
            {"project_id": str(project_id), "org_id": context["organization_id"], **values},
        ).mappings().one()
        _audit(connection, context, "project.updated", "project", str(project_id), values)
    return {"project": _project_summary_company(row)}


@router.post("/projects/{project_id}/archive")
def archive_project(
    project_id: UUID,
    archived: bool = True,
    context: dict[str, str] = Depends(_require_company),
) -> dict[str, Any]:
    _require_role(context, "owner", "manager")
    with _connection(write=True) as connection:
        row = connection.execute(
            text(
                """
                UPDATE public.projects
                SET archived_at = CASE WHEN :archived THEN NOW() ELSE NULL END,
                    organization_status = CASE WHEN :archived THEN 'archived' ELSE 'active' END,
                    updated_at = NOW()
                WHERE id = :project_id AND organization_id = :org_id
                RETURNING id, name, archived_at, organization_status
                """
            ),
            {"project_id": str(project_id), "org_id": context["organization_id"], "archived": archived},
        ).mappings().first()
        if row is None:
            raise HTTPException(status_code=404, detail="Company project not found.")
        _audit(connection, context, "project.archived" if archived else "project.restored", "project", str(project_id), {"name": row["name"]})
    return {"project_id": str(row["id"]), "status": row["organization_status"], "archived_at": row["archived_at"]}


@router.delete("/projects/{project_id}", status_code=204)
def delete_company_project(
    project_id: UUID,
    context: dict[str, str] = Depends(_require_company),
) -> Response:
    _require_role(context, "owner")
    project_id_text = str(project_id)
    with _connection(write=True) as connection:
        project = _project(connection, project_id, context)
        file_paths = connection.execute(
            text("SELECT file_path FROM public.project_files WHERE project_id = :id"),
            {"id": project_id_text},
        ).scalars().all()
        params = {"project_id": project_id_text}
        connection.execute(
            text("DELETE FROM public.optimization_candidates WHERE finding_id IN (SELECT id FROM public.findings WHERE analysis_id IN (SELECT id FROM public.analysis_runs WHERE project_id = :project_id))"),
            params,
        )
        connection.execute(
            text("DELETE FROM public.llm_generations WHERE analysis_id IN (SELECT id FROM public.analysis_runs WHERE project_id = :project_id)"),
            params,
        )
        connection.execute(text("DELETE FROM public.ci_pipeline_runs WHERE project_id = :project_id"), params)
        connection.execute(text("DELETE FROM public.benchmark_runs WHERE project_id = :project_id"), params)
        connection.execute(text("DELETE FROM public.analysis_runs WHERE project_id = :project_id"), params)
        connection.execute(text("DELETE FROM public.project_files WHERE project_id = :project_id"), params)
        connection.execute(
            text("DELETE FROM public.projects WHERE id = :project_id AND organization_id = :org_id"),
            {"project_id": project_id_text, "org_id": context["organization_id"]},
        )
        _audit(connection, context, "project.deleted", "project", project_id_text, {"name": project["name"]})
    for value in file_paths:
        _company_file_path(str(value), context["organization_id"], project_id_text).unlink(missing_ok=True)
    return Response(status_code=204)


@router.get("/projects/{project_id}/assignments")
def list_assignments(
    project_id: UUID,
    context: dict[str, str] = Depends(_require_company),
) -> dict[str, Any]:
    with _connection() as connection:
        _project(connection, project_id, context)
        rows = connection.execute(
            text(
                """
                SELECT pa.user_id, u.full_name, u.email, om.role AS organization_role,
                       pa.role AS project_role, pa.created_at
                FROM public.project_assignments pa
                JOIN public.users u ON u.id = pa.user_id
                JOIN public.organization_members om ON om.user_id = pa.user_id
                    AND om.organization_id = :org_id AND om.is_active
                WHERE pa.project_id = :project_id
                ORDER BY u.full_name, u.email
                """
            ),
            {"project_id": str(project_id), "org_id": context["organization_id"]},
        ).mappings().all()
    return {
        "assignments": [
            {
                "user_id": str(row["user_id"]),
                "full_name": row["full_name"] or "",
                "email": row["email"],
                "organization_role": row["organization_role"],
                "role": row["project_role"],
                "assigned_at": row["created_at"],
            }
            for row in rows
        ]
    }


@router.put("/projects/{project_id}/assignments")
def assign_project_member(
    project_id: UUID,
    request: AssignmentWrite,
    context: dict[str, str] = Depends(_require_company),
) -> dict[str, Any]:
    _require_role(context, "owner", "manager")
    with _connection(write=True) as connection:
        _project(connection, project_id, context, write=True)
        member = connection.execute(
            text(
                """
                SELECT role FROM public.organization_members
                WHERE organization_id = :org_id AND user_id = :user_id AND is_active
                """
            ),
            {"org_id": context["organization_id"], "user_id": str(request.user_id)},
        ).first()
        if member is None:
            raise HTTPException(status_code=404, detail="Active organization member not found.")
        connection.execute(
            text(
                """
                INSERT INTO public.project_assignments (project_id, user_id, role, assigned_by)
                VALUES (:project_id, :user_id, :role, :assigned_by)
                ON CONFLICT (project_id, user_id) DO UPDATE
                    SET role = EXCLUDED.role, assigned_by = EXCLUDED.assigned_by, created_at = NOW()
                """
            ),
            {
                "project_id": str(project_id),
                "user_id": str(request.user_id),
                "role": request.role,
                "assigned_by": context["id"],
            },
        )
        _audit(connection, context, "project.member_assigned", "project", str(project_id), {"user_id": str(request.user_id), "role": request.role})
    return {"project_id": str(project_id), "user_id": str(request.user_id), "role": request.role}


@router.delete("/projects/{project_id}/assignments/{user_id}", status_code=204)
def unassign_project_member(
    project_id: UUID,
    user_id: UUID,
    context: dict[str, str] = Depends(_require_company),
) -> Response:
    _require_role(context, "owner", "manager")
    with _connection(write=True) as connection:
        _project(connection, project_id, context, write=True)
        result = connection.execute(
            text(
                """
                DELETE FROM public.project_assignments pa USING public.projects p
                WHERE pa.project_id = p.id AND p.id = :project_id
                  AND p.organization_id = :org_id AND pa.user_id = :user_id
                """
            ),
            {"project_id": str(project_id), "org_id": context["organization_id"], "user_id": str(user_id)},
        )
        if result.rowcount == 0:
            raise HTTPException(status_code=404, detail="Project assignment not found.")
        _audit(connection, context, "project.member_unassigned", "project", str(project_id), {"user_id": str(user_id)})
    return Response(status_code=204)


@router.get("/projects/{project_id}")
def company_project_detail(
    project_id: UUID,
    context: dict[str, str] = Depends(_require_company),
) -> dict[str, Any]:
    with _connection() as connection:
        project = _project(connection, project_id, context)
        files = connection.execute(
            text(
                """
                SELECT id, file_name, file_type, file_size, file_hash, uploaded_at
                FROM public.project_files WHERE project_id = :project_id ORDER BY uploaded_at DESC
                """
            ),
            {"project_id": str(project_id)},
        ).mappings().all()
        analyses = connection.execute(
            text(
                """
                SELECT id, status, started_at, completed_at, total_files, total_findings, summary, created_at
                FROM public.analysis_runs WHERE project_id = :project_id ORDER BY created_at DESC LIMIT 100
                """
            ),
            {"project_id": str(project_id)},
        ).mappings().all()
        findings = connection.execute(
            text(
                """
                SELECT f.id, f.analysis_id, f.file_id, pf.file_name, f.title, f.description,
                       f.severity, f.line_start, f.line_end, f.code_snippet, f.fingerprint, f.created_at,
                       sc.name AS subcategory_name, c.name AS category_name
                FROM public.findings f JOIN public.analysis_runs ar ON ar.id = f.analysis_id
                JOIN public.projects p ON p.id = ar.project_id
                LEFT JOIN public.project_files pf ON pf.id = f.file_id
                LEFT JOIN public.issue_subcategories sc ON sc.id = f.subcategory_id
                LEFT JOIN public.issue_categories c ON c.id = sc.category_id
                WHERE p.id = :project_id AND p.organization_id = :org_id
                ORDER BY f.created_at DESC LIMIT 1000
                """
            ),
            {"project_id": str(project_id), "org_id": context["organization_id"]},
        ).mappings().all()
        candidates = connection.execute(
            text(
                """
                SELECT oc.id, oc.finding_id, oc.original_code, oc.optimized_code, oc.ranking_score,
                       oc.verification_status, oc.execution_status, oc.strategy, oc.explanation, oc.predicted_impact,
                       oc.created_at, f.title AS finding_title, pf.file_name, od.decision, od.feedback, od.decided_at
                FROM public.optimization_candidates oc JOIN public.findings f ON f.id = oc.finding_id
                JOIN public.analysis_runs ar ON ar.id = f.analysis_id JOIN public.projects p ON p.id = ar.project_id
                LEFT JOIN public.project_files pf ON pf.id = f.file_id
                LEFT JOIN public.optimization_decisions od ON od.candidate_id = oc.id AND od.user_id = :user_id
                WHERE p.id = :project_id AND p.organization_id = :org_id
                ORDER BY oc.created_at DESC LIMIT 200
                """
            ),
            {"project_id": str(project_id), "org_id": context["organization_id"], "user_id": context["id"]},
        ).mappings().all()
        benchmarks = connection.execute(
            text(
                """
                SELECT id, candidate_id, run_type, execution_time_ms, cpu_usage_percent, memory_usage_mb,
                       energy_consumption_kwh, carbon_emissions_kg, status, started_at, completed_at, created_at
                FROM public.benchmark_runs WHERE project_id = :project_id ORDER BY created_at DESC LIMIT 500
                """
            ),
            {"project_id": str(project_id)},
        ).mappings().all()
        assignments = connection.execute(
            text(
                """
                SELECT pa.user_id, u.full_name, u.email, pa.role
                FROM public.project_assignments pa JOIN public.users u ON u.id = pa.user_id
                JOIN public.organization_members om ON om.organization_id = :org_id
                    AND om.user_id = u.id AND om.is_active
                WHERE pa.project_id = :project_id ORDER BY u.full_name
                """
            ),
            {"project_id": str(project_id), "org_id": context["organization_id"]},
        ).mappings().all()
    def candidate_dict(row: Any) -> dict[str, Any]:
        return {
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
    return {
        "project": _project_summary_company(project),
        "role": context["role"],
        "files": [{**dict(row), "id": str(row["id"])} for row in files],
        "analyses": [{**dict(row), "id": str(row["id"])} for row in analyses],
        "findings": [{**dict(row), "id": str(row["id"]), "analysis_id": str(row["analysis_id"]), "file_id": str(row["file_id"]) if row["file_id"] else None} for row in findings],
        "candidates": [candidate_dict(row) for row in candidates],
        "benchmarks": [{**dict(row), "id": str(row["id"]), "candidate_id": str(row["candidate_id"]) if row["candidate_id"] else None} for row in benchmarks],
        "assignments": [{**dict(row), "user_id": str(row["user_id"])} for row in assignments],
    }


@router.post("/projects/{project_id}/files", status_code=201)
async def upload_company_files(
    project_id: UUID,
    request: Request,
    filename: str = Query(min_length=1, max_length=500),
    context: dict[str, str] = Depends(_require_company),
) -> dict[str, Any]:
    with _connection() as connection:
        _project(connection, project_id, context, write=True)
    payload_buffer = bytearray()
    async for chunk in request.stream():
        if len(payload_buffer) + len(chunk) > _MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Uploads are limited to 20 MiB.")
        payload_buffer.extend(chunk)
    payload = bytes(payload_buffer)
    if not payload:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")
    entries = _zip_entries(payload) if filename.lower().endswith(".zip") else [(_safe_archive_name(filename, archive_entry=False), payload)]
    org_id = context["organization_id"]
    project_id_text = str(project_id)
    folder = (_storage_root() / "organizations" / org_id / project_id_text).resolve()
    created_paths: list[Path] = []
    records: list[dict[str, Any]] = []
    completed = False
    try:
        with _connection(write=True) as connection:
            _project(connection, project_id, context, write=True)
            existing = connection.execute(
                text("SELECT COUNT(*) AS count, COALESCE(SUM(file_size), 0) AS bytes FROM public.project_files WHERE project_id = :id"),
                {"id": project_id_text},
            ).mappings().one()
            if int(existing["count"]) + len(entries) > _MAX_PROJECT_FILES:
                raise HTTPException(status_code=413, detail=f"Projects may contain at most {_MAX_PROJECT_FILES} files.")
            if int(existing["bytes"]) + sum(len(content) for _, content in entries) > _MAX_PROJECT_STORAGE_BYTES:
                raise HTTPException(status_code=413, detail="A project's uploaded files may use at most 500 MiB.")
            folder.mkdir(parents=True, exist_ok=True)
            for name, content in entries:
                file_id = uuid4()
                path = (folder / f"{file_id}{Path(name).suffix[:20]}").resolve()
                try:
                    path.relative_to(folder)
                except ValueError as error:
                    raise HTTPException(status_code=400, detail="The upload path is invalid.") from error
                path.write_bytes(content)
                created_paths.append(path)
                file_type = mimetypes.guess_type(name)[0] or Path(name).suffix.lstrip(".") or "text/plain"
                row = connection.execute(
                    text(
                        """
                        INSERT INTO public.project_files
                            (id, project_id, file_name, file_path, file_type, file_size, file_hash)
                        VALUES (:id, :project_id, :name, :path, :type, :size, :hash)
                        RETURNING id, file_name, file_type, file_size, file_hash, uploaded_at
                        """
                    ),
                    {
                        "id": str(file_id), "project_id": project_id_text, "name": name, "path": str(path),
                        "type": file_type[:50], "size": len(content), "hash": hashlib.sha256(content).hexdigest(),
                    },
                ).mappings().one()
                records.append({**dict(row), "id": str(row["id"])})
            connection.execute(text("UPDATE public.projects SET updated_at = NOW() WHERE id = :id"), {"id": project_id_text})
            _audit(connection, context, "project.files_uploaded", "project", project_id_text, {"count": len(records)})
        completed = True
    finally:
        if not completed:
            for path in created_paths:
                path.unlink(missing_ok=True)
    return {"files": records, "count": len(records)}


@router.delete("/projects/{project_id}/files/{file_id}", status_code=204)
def remove_company_file(
    project_id: UUID,
    file_id: UUID,
    context: dict[str, str] = Depends(_require_company),
) -> Response:
    with _connection(write=True) as connection:
        _project(connection, project_id, context, write=True)
        row = connection.execute(
            text("SELECT file_path FROM public.project_files WHERE id = :file_id AND project_id = :project_id"),
            {"file_id": str(file_id), "project_id": str(project_id)},
        ).first()
        if row is None:
            raise HTTPException(status_code=404, detail="Project file not found.")
        analysis_ids = connection.execute(
            text("SELECT DISTINCT analysis_id FROM public.findings WHERE file_id = :id"),
            {"id": str(file_id)},
        ).scalars().all()
        connection.execute(
            text("DELETE FROM public.optimization_candidates WHERE finding_id IN (SELECT id FROM public.findings WHERE file_id = :id)"),
            {"id": str(file_id)},
        )
        connection.execute(
            text("DELETE FROM public.llm_generations WHERE finding_id IN (SELECT id FROM public.findings WHERE file_id = :id)"),
            {"id": str(file_id)},
        )
        connection.execute(text("DELETE FROM public.findings WHERE file_id = :id"), {"id": str(file_id)})
        for analysis_id in analysis_ids:
            remaining = int(connection.execute(text("SELECT COUNT(*) FROM public.findings WHERE analysis_id = :id"), {"id": analysis_id}).scalar_one())
            connection.execute(
                text(
                    """
                    UPDATE public.analysis_runs SET total_findings = :count,
                    summary = jsonb_set(COALESCE(summary, '{}'::jsonb), '{finding_count}', to_jsonb(CAST(:count AS integer)), true)
                    WHERE id = :id
                    """
                ),
                {"count": remaining, "id": analysis_id},
            )
        connection.execute(text("DELETE FROM public.project_files WHERE id = :id"), {"id": str(file_id)})
        connection.execute(text("UPDATE public.projects SET updated_at = NOW() WHERE id = :id"), {"id": str(project_id)})
    _company_file_path(str(row[0]), context["organization_id"], str(project_id)).unlink(missing_ok=True)
    return Response(status_code=204)


@router.get("/projects/{project_id}/files/{file_id}/content")
def company_file_content(
    project_id: UUID,
    file_id: UUID,
    context: dict[str, str] = Depends(_require_company),
) -> PlainTextResponse:
    with _connection() as connection:
        _project(connection, project_id, context)
        row = connection.execute(
            text("SELECT file_path FROM public.project_files WHERE id = :file_id AND project_id = :project_id"),
            {"file_id": str(file_id), "project_id": str(project_id)},
        ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Project file not found.")
    path = _company_file_path(str(row[0]), context["organization_id"], str(project_id))
    try:
        if path.stat().st_size > 2 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Source previews are limited to 2 MiB.")
        source = path.read_text(encoding="utf-8")
    except HTTPException:
        raise
    except UnicodeError as error:
        raise HTTPException(status_code=415, detail="This file is not valid UTF-8 text.") from error
    except OSError as error:
        raise HTTPException(status_code=410, detail="The stored source file is unavailable.") from error
    return PlainTextResponse(source)


@router.post("/projects/{project_id}/analyze", status_code=201)
def analyze_company_project(
    project_id: UUID,
    context: dict[str, str] = Depends(_require_company),
) -> dict[str, Any]:
    project_id_text = str(project_id)
    with _connection() as connection:
        _project(connection, project_id, context, write=True)
        files = connection.execute(
            text("SELECT id, file_name, file_path, file_hash FROM public.project_files WHERE project_id = :id ORDER BY file_name"),
            {"id": project_id_text},
        ).mappings().all()
    if not files:
        raise HTTPException(status_code=409, detail="Upload source files before starting an analysis.")
    if len(files) > 100:
        raise HTTPException(status_code=413, detail="A company analysis is limited to 100 files.")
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
        name = str(file["file_name"])
        if Path(name).suffix.lower() != ".py":
            warnings.append(f"{name}: current energy-smell detection supports Python only.")
            continue
        path = _company_file_path(str(file["file_path"]), context["organization_id"], project_id_text)
        try:
            source = path.read_text(encoding="utf-8")
            state = parse_code(source, path=name, language="python")
            detections = detect_smells(state, source, "python")
        except (OSError, UnicodeError, ValueError) as error:
            warnings.append(f"{name}: {error}")
            continue
        analyzed_files += 1
        lines = source.splitlines()
        for detection in detections:
            location = detection.get("location") or {}
            line = location.get("line")
            start = max(0, int(line) - 2) if line else 0
            end = min(len(lines), int(line) + 1) if line else min(len(lines), 3)
            description = str(detection.get("description") or "")
            suggestion = str(detection.get("suggestion") or "")
            if suggestion:
                description += f"\nSuggested optimization: {suggestion}"
            subcategory = str(detection.get("subcategory_id") or "")
            findings.append(
                {
                    "file_id": str(file["id"]),
                    "title": str(detection.get("subcategory_name") or "Energy smell")[:255],
                    "description": description,
                    "severity": str(detection.get("severity") or "low").lower(),
                    "line_start": int(line) if line else None,
                    "line_end": int(line) if line else None,
                    "code_snippet": "\n".join(lines[start:end])[:4000],
                    "fingerprint": f"{file['file_hash'] or ''}:{subcategory}:{line or 0}",
                    "detection": detection,
                }
            )
    if analyzed_files == 0:
        summary = {"analyzed_files": 0, "finding_count": 0, "warnings": warnings}
        with _connection(write=True) as connection:
            connection.execute(
                text(
                    """
                    UPDATE public.analysis_runs SET status = 'FAILED', completed_at = NOW(),
                        total_files = :files, summary = CAST(:summary AS jsonb)
                    WHERE id = :id
                    """
                ),
                {"files": len(files), "summary": json.dumps(summary), "id": str(analysis_id)},
            )
        raise HTTPException(status_code=422, detail="No Python files could be analyzed. " + " ".join(warnings))
    summary = summarise_detections([item["detection"] for item in findings])
    summary.update({"analyzed_files": analyzed_files, "finding_count": len(findings), "warnings": warnings})
    with _connection(write=True) as connection:
        for finding in findings:
            subcategory_id = _ensure_taxonomy(connection, finding["detection"])
            connection.execute(
                text(
                    """
                    INSERT INTO public.findings
                        (analysis_id, file_id, subcategory_id, title, description, severity,
                         line_start, line_end, code_snippet, fingerprint)
                    VALUES (:analysis_id, :file_id, :subcategory_id, :title, :description, :severity,
                            :line_start, :line_end, :code_snippet, :fingerprint)
                    """
                ),
                {**{key: value for key, value in finding.items() if key != "detection"}, "analysis_id": str(analysis_id), "subcategory_id": subcategory_id},
            )
        connection.execute(
            text(
                """
                UPDATE public.analysis_runs SET status = :status, completed_at = NOW(),
                    total_files = :files, total_findings = :findings, summary = CAST(:summary AS jsonb)
                WHERE id = :id
                """
            ),
            {
                "status": "PARTIAL" if warnings else "COMPLETED",
                "files": len(files),
                "findings": len(findings),
                "summary": json.dumps(summary),
                "id": str(analysis_id),
            },
        )
        connection.execute(text("UPDATE public.projects SET updated_at = NOW() WHERE id = :id"), {"id": project_id_text})
        _audit(connection, context, "project.analysis_completed", "analysis", str(analysis_id), {"finding_count": len(findings), "status": "PARTIAL" if warnings else "COMPLETED"})
    return {
        "analysis_id": str(analysis_id),
        "status": "PARTIAL" if warnings else "COMPLETED",
        "analyzed_files": analyzed_files,
        "total_files": len(files),
        "finding_count": len(findings),
        "summary": summary,
        "warnings": warnings,
    }


@router.post("/projects/{project_id}/findings/{finding_id}/candidates", status_code=201)
def generate_company_candidates(
    project_id: UUID,
    finding_id: UUID,
    context: dict[str, str] = Depends(_require_company),
) -> dict[str, Any]:
    with _connection() as connection:
        _project(connection, project_id, context, write=True)
        finding = connection.execute(
            text(
                """
                SELECT f.id, f.analysis_id, f.description, f.severity, f.line_start, f.fingerprint,
                       pf.file_path, pf.file_name, sc.name AS subcategory_name, c.name AS category_name
                FROM public.findings f JOIN public.analysis_runs ar ON ar.id = f.analysis_id
                JOIN public.projects p ON p.id = ar.project_id
                LEFT JOIN public.project_files pf ON pf.id = f.file_id
                LEFT JOIN public.issue_subcategories sc ON sc.id = f.subcategory_id
                LEFT JOIN public.issue_categories c ON c.id = sc.category_id
                WHERE f.id = :finding_id AND p.id = :project_id AND p.organization_id = :org_id
                """
            ),
            {"finding_id": str(finding_id), "project_id": str(project_id), "org_id": context["organization_id"]},
        ).mappings().first()
    if finding is None or not finding["file_path"]:
        raise HTTPException(status_code=404, detail="Finding or source file not found.")
    path = _company_file_path(str(finding["file_path"]), context["organization_id"], str(project_id))
    if not path.is_file() or path.stat().st_size > _MAX_AI_SOURCE_BYTES:
        raise HTTPException(status_code=413, detail="AI candidate generation requires an available source file of 256 KiB or less.")
    try:
        source = path.read_text(encoding="utf-8")
    except UnicodeError as error:
        raise HTTPException(status_code=415, detail="The source file is not valid UTF-8 text.") from error
    match = re.search(r":(C\d+(?:\.S\d+)?):\d+$", str(finding["fingerprint"] or ""))
    taxonomy_id = match.group(1) if match else ""
    description, separator, suggestion = str(finding["description"] or "").partition("\nSuggested optimization: ")
    detection = {
        "category_id": taxonomy_id.split(".", 1)[0] if taxonomy_id else "",
        "category_name": finding["category_name"] or "Uncategorized",
        "subcategory_id": taxonomy_id,
        "subcategory_name": finding["subcategory_name"] or "Detected issue",
        "description": description,
        "suggestion": suggestion if separator else "Review and optimize this pattern without changing behavior.",
        "severity": finding["severity"] or "low",
        "location": {"line": finding["line_start"], "file": finding["file_name"]},
    }
    try:
        result = generate_candidates(GenerateRequest(file_path=str(path), language="python", detections=[detection], num_candidates=3))
    except HTTPException as error:
        with _connection(write=True) as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO public.llm_generations (analysis_id, finding_id, original_code, status, error_message)
                    VALUES (:analysis_id, :finding_id, :source, 'FAILED', :error)
                    """
                ),
                {"analysis_id": str(finding["analysis_id"]), "finding_id": str(finding_id), "source": source, "error": str(error.detail)},
            )
        raise
    generated = result.get("candidates", [])
    if not generated or any(not str(candidate.get("source_code") or "").strip() for candidate in generated):
        raise HTTPException(status_code=502, detail="The model did not return complete optimization candidates.")
    created: list[dict[str, Any]] = []
    with _connection(write=True) as connection:
        for candidate in generated:
            candidate_id = uuid4()
            generation_id = uuid4()
            generated_code = str(candidate["source_code"])
            connection.execute(
                text(
                    """
                    INSERT INTO public.llm_generations
                        (id, analysis_id, finding_id, original_code, generated_code, model_name, status)
                    VALUES (:id, :analysis_id, :finding_id, :source, :generated, :model, 'SUCCEEDED')
                    """
                ),
                {"id": str(generation_id), "analysis_id": str(finding["analysis_id"]), "finding_id": str(finding_id), "source": source, "generated": generated_code, "model": result.get("model")},
            )
            connection.execute(
                text(
                    """
                    INSERT INTO public.optimization_candidates
                        (id, finding_id, generation_id, original_code, optimized_code, ranking_score,
                         verification_status, execution_status, strategy, explanation, predicted_impact)
                    VALUES (:id, :finding_id, :generation_id, :source, :generated, :score,
                            'UNVERIFIED', 'NOT_RUN', :strategy, :explanation, :impact)
                    """
                ),
                {
                    "id": str(candidate_id), "finding_id": str(finding_id), "generation_id": str(generation_id),
                    "source": source, "generated": generated_code, "score": candidate.get("score"),
                    "strategy": candidate.get("strategy"), "explanation": candidate.get("explanation"),
                    "impact": candidate.get("predicted_impact"),
                },
            )
            created.append(
                {
                    "id": str(candidate_id),
                    "finding_id": str(finding_id),
                    "original_code": source,
                    "optimized_code": generated_code,
                    "ranking_score": candidate.get("score"),
                    "verification_status": "UNVERIFIED",
                    "execution_status": "NOT_RUN",
                    "strategy": candidate.get("strategy"),
                    "explanation": candidate.get("explanation"),
                    "predicted_impact": candidate.get("predicted_impact"),
                }
            )
        _audit(connection, context, "optimization.candidates_generated", "finding", str(finding_id), {"count": len(created), "model": result.get("model")})
    return {"candidates": created, "count": len(created), "model": result.get("model")}


@router.post("/projects/{project_id}/candidates/{candidate_id}/verify")
def syntax_verify_company_candidate(
    project_id: UUID,
    candidate_id: UUID,
    context: dict[str, str] = Depends(_require_company),
) -> dict[str, Any]:
    with _connection(write=True) as connection:
        _project(connection, project_id, context, write=True)
        candidate = connection.execute(
            text(
                """
                SELECT oc.id, oc.optimized_code, f.title
                FROM public.optimization_candidates oc JOIN public.findings f ON f.id = oc.finding_id
                JOIN public.analysis_runs ar ON ar.id = f.analysis_id JOIN public.projects p ON p.id = ar.project_id
                WHERE oc.id = :candidate_id AND p.id = :project_id AND p.organization_id = :org_id
                """
            ),
            {"candidate_id": str(candidate_id), "project_id": str(project_id), "org_id": context["organization_id"]},
        ).mappings().first()
        if candidate is None:
            raise HTTPException(status_code=404, detail="Optimization candidate not found.")
        try:
            compile(candidate["optimized_code"], "<candidate>", "exec")
            status = "SYNTAX_VALID"
            syntax_ok = True
            error = None
        except SyntaxError as syntax_error:
            status = "SYNTAX_FAILED"
            syntax_ok = False
            error = f"Syntax error on line {syntax_error.lineno}: {syntax_error.msg}"
        connection.execute(
            text("UPDATE public.optimization_candidates SET verification_status = :status WHERE id = :id"),
            {"status": status, "id": str(candidate_id)},
        )
        _audit(connection, context, "optimization.syntax_checked", "candidate", str(candidate_id), {"status": status})
    return {
        "status": status,
        "syntax_ok": syntax_ok,
        "behavior_verified": False,
        "message": "Syntax is checked without executing submitted code. Behavioral verification requires an isolated sandbox.",
        "error": error,
    }


@router.post("/projects/{project_id}/candidates/{candidate_id}/decision")
def decide_company_candidate(
    project_id: UUID,
    candidate_id: UUID,
    request: DecisionWrite,
    context: dict[str, str] = Depends(_require_company),
) -> dict[str, Any]:
    with _connection(write=True) as connection:
        _project(connection, project_id, context, write=True)
        row = connection.execute(
            text(
                """
                SELECT oc.id FROM public.optimization_candidates oc JOIN public.findings f ON f.id = oc.finding_id
                JOIN public.analysis_runs ar ON ar.id = f.analysis_id JOIN public.projects p ON p.id = ar.project_id
                WHERE oc.id = :candidate_id AND p.id = :project_id AND p.organization_id = :org_id
                """
            ),
            {"candidate_id": str(candidate_id), "project_id": str(project_id), "org_id": context["organization_id"]},
        ).first()
        if row is None:
            raise HTTPException(status_code=404, detail="Optimization candidate not found.")
        existing = connection.execute(
            text(
                """
                SELECT id FROM public.optimization_decisions
                WHERE candidate_id = :candidate AND user_id = :user ORDER BY decided_at DESC LIMIT 1
                """
            ),
            {"candidate": str(candidate_id), "user": context["id"]},
        ).scalar()
        if existing:
            decision = connection.execute(
                text(
                    """
                    UPDATE public.optimization_decisions SET decision = :decision, feedback = :feedback, decided_at = NOW()
                    WHERE id = :id RETURNING id, decision, feedback, decided_at
                    """
                ),
                {"id": existing, "decision": request.decision, "feedback": request.feedback},
            ).mappings().one()
        else:
            decision = connection.execute(
                text(
                    """
                    INSERT INTO public.optimization_decisions (candidate_id, user_id, decision, feedback)
                    VALUES (:candidate, :user, :decision, :feedback)
                    RETURNING id, decision, feedback, decided_at
                    """
                ),
                {"candidate": str(candidate_id), "user": context["id"], "decision": request.decision, "feedback": request.feedback},
            ).mappings().one()
        _audit(connection, context, "optimization.decision_recorded", "candidate", str(candidate_id), {"decision": request.decision})
    return {**dict(decision), "id": str(decision["id"])}


@router.get("/analytics")
def company_analytics(context: dict[str, str] = Depends(_require_company)) -> dict[str, Any]:
    dashboard = company_dashboard(context)
    return {"organization": dashboard["organization"], "stats": dashboard["stats"], "charts": dashboard["charts"]}


@router.get("/reports/organization.csv")
def organization_report(context: dict[str, str] = Depends(_require_company)) -> Response:
    with _connection() as connection:
        projects = connection.execute(
            text(
                """
                SELECT p.id, p.name, p.programming_language, p.organization_status, p.archived_at,
                       COUNT(DISTINCT ar.id)::int AS analyses, COUNT(DISTINCT f.id)::int AS findings,
                       COUNT(DISTINCT oc.id)::int AS candidates,
                       COUNT(DISTINCT od.candidate_id) FILTER (WHERE od.decision = 'ACCEPTED')::int AS accepted,
                       COUNT(DISTINCT br.id)::int AS benchmarks,
                       (SELECT SUM(br2.energy_consumption_kwh) FROM public.benchmark_runs br2
                        WHERE br2.project_id = p.id AND upper(COALESCE(br2.status,'')) IN ('SUCCESS','SUCCESSFUL','SUCCEEDED','COMPLETED','MEASURED')) AS energy_kwh,
                       (SELECT SUM(br2.carbon_emissions_kg) FROM public.benchmark_runs br2
                        WHERE br2.project_id = p.id AND upper(COALESCE(br2.status,'')) IN ('SUCCESS','SUCCESSFUL','SUCCEEDED','COMPLETED','MEASURED')) AS carbon_kg
                FROM public.projects p LEFT JOIN public.analysis_runs ar ON ar.project_id = p.id
                LEFT JOIN public.findings f ON f.analysis_id = ar.id
                LEFT JOIN public.optimization_candidates oc ON oc.finding_id = f.id
                LEFT JOIN public.optimization_decisions od ON od.candidate_id = oc.id
                LEFT JOIN public.benchmark_runs br ON br.project_id = p.id
                WHERE p.organization_id = :org_id
                GROUP BY p.id ORDER BY p.name
                """
            ),
            {"org_id": context["organization_id"]},
        ).mappings().all()
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["project", "language", "status", "analyses", "findings", "candidates", "accepted", "benchmark_runs", "measured_energy_kwh", "measured_carbon_kg"])
    for row in projects:
        writer.writerow([row["name"], row["programming_language"], "archived" if row["archived_at"] else row["organization_status"], row["analyses"], row["findings"], row["candidates"], row["accepted"], row["benchmarks"], row["energy_kwh"], row["carbon_kg"]])
    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="oasis-company-report.csv"'},
    )


@router.get("/reports/optimizations.csv")
def optimization_report(context: dict[str, str] = Depends(_require_company)) -> Response:
    with _connection() as connection:
        rows = connection.execute(
            text(
                """
                SELECT p.name AS project_name, pf.file_name, f.title AS finding, f.severity,
                       oc.id AS candidate_id, oc.ranking_score, oc.verification_status, oc.execution_status,
                       od.decision, od.feedback, od.decided_at, oc.created_at
                FROM public.optimization_candidates oc JOIN public.findings f ON f.id = oc.finding_id
                JOIN public.analysis_runs ar ON ar.id = f.analysis_id JOIN public.projects p ON p.id = ar.project_id
                LEFT JOIN public.project_files pf ON pf.id = f.file_id
                LEFT JOIN public.optimization_decisions od ON od.candidate_id = oc.id
                WHERE p.organization_id = :org_id ORDER BY oc.created_at DESC
                """
            ),
            {"org_id": context["organization_id"]},
        ).mappings().all()
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["project", "file", "finding", "severity", "candidate_id", "ranking_score", "verification_status", "execution_status", "decision", "feedback", "decision_date", "created_at"])
    for row in rows:
        writer.writerow(list(row.values()))
    return Response(content=output.getvalue(), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="oasis-optimization-history.csv"'})


@router.get("/ci")
def list_ci_integrations(context: dict[str, str] = Depends(_require_company)) -> dict[str, Any]:
    with _connection() as connection:
        integrations = connection.execute(
            text(
                """
                SELECT ci.id, ci.project_id, p.name AS project_name, ci.repository_url, ci.branch_name,
                       ci.is_enabled, ci.warning_threshold, ci.failure_threshold, ci.created_at, ci.updated_at
                FROM public.company_ci_integrations ci JOIN public.projects p ON p.id = ci.project_id
                WHERE ci.organization_id = :org_id ORDER BY p.name
                """
            ),
            {"org_id": context["organization_id"]},
        ).mappings().all()
        runs = connection.execute(
            text(
                """
                SELECT ci.id, ci.integration_id, ci.project_id, p.name AS project_name,
                       ci.pipeline_name, ci.commit_hash, ci.branch_name, ci.status, ci.policy_result,
                       ci.started_at, ci.completed_at, ci.created_at,
                       COUNT(*) FILTER (WHERE cc.comparison_status = 'NEW')::int AS new_findings,
                       COUNT(*) FILTER (WHERE cc.comparison_status = 'EXISTING')::int AS existing_findings,
                       COUNT(*) FILTER (WHERE cc.comparison_status = 'RESOLVED')::int AS resolved_findings,
                       COUNT(*) FILTER (WHERE cc.comparison_status = 'MODIFIED')::int AS modified_findings
                FROM public.ci_pipeline_runs ci JOIN public.projects p ON p.id = ci.project_id
                LEFT JOIN public.ci_finding_comparisons cc ON cc.pipeline_run_id = ci.id
                WHERE p.organization_id = :org_id
                GROUP BY ci.id, p.name ORDER BY ci.created_at DESC LIMIT 200
                """
            ),
            {"org_id": context["organization_id"]},
        ).mappings().all()
    return {
        "integrations": [{**dict(row), "id": str(row["id"]), "project_id": str(row["project_id"])} for row in integrations],
        "runs": [{**dict(row), "id": str(row["id"]), "integration_id": str(row["integration_id"]) if row["integration_id"] else None, "project_id": str(row["project_id"])} for row in runs],
    }


def _validate_github_url(value: str) -> str:
    parsed = re.fullmatch(r"https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?", value.strip(), re.IGNORECASE)
    if not parsed:
        raise HTTPException(status_code=422, detail="Enter a GitHub repository URL such as https://github.com/owner/repository.")
    return f"https://github.com/{parsed.group(1)}/{parsed.group(2)}"


@router.get("/ci/instructions")
def ci_instructions(context: dict[str, str] = Depends(_require_company)) -> dict[str, Any]:
    return {
        "endpoint": "/api/company/ci/ingest",
        "authentication": "Send the project token in the X-OASIS-CI-TOKEN header. Configure it as the OASIS_CI_TOKEN secret in the GitHub repository.",
        "workflow": [
            "Run the OASIS static analysis in your trusted GitHub Actions runner.",
            "POST a JSON body containing pipeline_name, commit_hash, branch_name, and findings.",
            "Each finding contains file, title, severity, optional category, line, and a stable fingerprint.",
            "Use the returned policy_result (PASS, WARNING, or FAIL) as a workflow step outcome if desired.",
            "OASIS records results only; it never commits, merges, deploys, or changes repository files.",
        ],
        "example": {
            "pipeline_name": "GitHub Actions",
            "commit_hash": "GITHUB_SHA",
            "branch_name": "main",
            "findings": [
                {
                    "file": "src/module.py",
                    "title": "Inefficient iteration construct",
                    "severity": "low",
                    "category": "Inefficient Iteration Patterns",
                    "line": 12,
                    "fingerprint": "stable-id-from-your-analysis",
                }
            ],
        },
        "organization_id": context["organization_id"],
    }


@router.put("/projects/{project_id}/ci")
def configure_ci(
    project_id: UUID,
    request: CIIntegrationWrite,
    context: dict[str, str] = Depends(_require_company),
) -> dict[str, Any]:
    _require_role(context, "owner", "manager")
    repository_url = _validate_github_url(str(request.repository_url))
    if request.failure_threshold <= request.warning_threshold:
        raise HTTPException(status_code=422, detail="The failure threshold must be greater than the warning threshold.")
    with _connection(write=True) as connection:
        _project(connection, project_id, context, write=True)
        current = connection.execute(
            text("SELECT id, repository_url, branch_name, is_enabled, warning_threshold, failure_threshold FROM public.company_ci_integrations WHERE project_id = :id FOR UPDATE"),
            {"id": str(project_id)},
        ).mappings().first()
        if current:
            connection.execute(
                text(
                    """
                    UPDATE public.company_ci_integrations
                    SET repository_url = :repository, branch_name = :branch, is_enabled = :enabled,
                        warning_threshold = :warning, failure_threshold = :failure, updated_at = NOW()
                    WHERE id = :id
                    """
                ),
                {
                    "repository": repository_url, "branch": request.branch_name.strip(), "enabled": request.is_enabled,
                    "warning": request.warning_threshold, "failure": request.failure_threshold, "id": str(current["id"]),
                },
            )
            integration_id = str(current["id"])
        else:
            integration_id = str(uuid4())
            secret = secrets.token_urlsafe(36)
            connection.execute(
                text(
                    """
                    INSERT INTO public.company_ci_integrations
                        (id, organization_id, project_id, repository_url, branch_name, is_enabled,
                         warning_threshold, failure_threshold, token_hash, created_by)
                    VALUES (:id, :org_id, :project_id, :repository, :branch, :enabled,
                            :warning, :failure, :token_hash, :user_id)
                    """
                ),
                {
                    "id": integration_id, "org_id": context["organization_id"], "project_id": str(project_id),
                    "repository": repository_url, "branch": request.branch_name.strip(), "enabled": request.is_enabled,
                    "warning": request.warning_threshold, "failure": request.failure_threshold,
                    "token_hash": hashlib.sha256(secret.encode()).hexdigest(), "user_id": context["id"],
                },
            )
        _audit(connection, context, "ci.integration_configured", "ci_integration", integration_id, {"repository": repository_url, "enabled": request.is_enabled})
    return {
        "integration_id": integration_id,
        "project_id": str(project_id),
        "repository_url": repository_url,
        "branch_name": request.branch_name.strip(),
        "is_enabled": request.is_enabled,
        "warning_threshold": request.warning_threshold,
        "failure_threshold": request.failure_threshold,
        "token": secret if not current else None,
        "token_note": "The CI token is shown only once. Store it as the OASIS_CI_TOKEN secret in your GitHub repository.",
    }


@router.post("/ci/integrations/{integration_id}/rotate-token")
def rotate_ci_token(
    integration_id: UUID,
    context: dict[str, str] = Depends(_require_company),
) -> dict[str, str]:
    _require_role(context, "owner", "manager")
    secret = secrets.token_urlsafe(36)
    with _connection(write=True) as connection:
        row = connection.execute(
            text(
                """
                UPDATE public.company_ci_integrations SET token_hash = :hash, updated_at = NOW()
                WHERE id = :id AND organization_id = :org_id RETURNING project_id
                """
            ),
            {"id": str(integration_id), "org_id": context["organization_id"], "hash": hashlib.sha256(secret.encode()).hexdigest()},
        ).first()
        if row is None:
            raise HTTPException(status_code=404, detail="CI integration not found.")
        _audit(connection, context, "ci.token_rotated", "ci_integration", str(integration_id), {})
    return {"token": secret, "token_note": "This CI token is shown once. Update the OASIS_CI_TOKEN secret in GitHub."}


@router.delete("/ci/integrations/{integration_id}", status_code=204)
def remove_ci_integration(
    integration_id: UUID,
    context: dict[str, str] = Depends(_require_company),
) -> Response:
    _require_role(context, "owner", "manager")
    with _connection(write=True) as connection:
        row = connection.execute(
            text("DELETE FROM public.company_ci_integrations WHERE id = :id AND organization_id = :org_id RETURNING project_id"),
            {"id": str(integration_id), "org_id": context["organization_id"]},
        ).first()
        if row is None:
            raise HTTPException(status_code=404, detail="CI integration not found.")
        connection.execute(
            text("UPDATE public.ci_pipeline_runs SET integration_id = NULL WHERE integration_id = :id"),
            {"id": str(integration_id)},
        )
        _audit(connection, context, "ci.integration_removed", "ci_integration", str(integration_id), {"project_id": str(row[0])})
    return Response(status_code=204)


def _require_ci_integration(token: str | None = Header(default=None, alias="X-OASIS-CI-TOKEN")) -> dict[str, Any]:
    if not token:
        raise HTTPException(status_code=401, detail="Provide the project CI token in X-OASIS-CI-TOKEN.")
    _ensure_schema()
    with _connection() as connection:
        row = connection.execute(
            text(
                """
                SELECT ci.id, ci.organization_id, ci.project_id, ci.repository_url, ci.branch_name,
                      ci.warning_threshold, ci.failure_threshold, ci.is_enabled,
                      o.is_active AS org_active, ci.created_by
                FROM public.company_ci_integrations ci JOIN public.organizations o ON o.id = ci.organization_id
                WHERE ci.token_hash = :hash
                """
            ),
            {"hash": hashlib.sha256(token.encode()).hexdigest()},
        ).mappings().first()
    if row is None or not row["is_enabled"] or not row["org_active"]:
        raise HTTPException(status_code=401, detail="The CI integration token is invalid or disabled.")
    return {**dict(row), "id": str(row["id"]), "organization_id": str(row["organization_id"]), "project_id": str(row["project_id"])}


@router.post("/ci/ingest", status_code=201)
def ingest_ci_run(
    request: CIIngestRequest,
    integration: dict[str, Any] = Depends(_require_ci_integration),
) -> dict[str, Any]:
    normalized: dict[str, dict[str, Any]] = {}
    for item in request.findings:
        fingerprint = item.fingerprint or hashlib.sha256(
            f"{item.file.casefold()}|{(item.category or '').casefold()}|{item.title.casefold()}".encode()
        ).hexdigest()
        if fingerprint in normalized:
            continue
        normalized[fingerprint] = item.model_dump()

    run_id = uuid4()
    with _connection(write=True) as connection:
        previous_run = connection.execute(
            text(
                """
                SELECT id FROM public.ci_pipeline_runs
                WHERE integration_id = :integration_id
                ORDER BY created_at DESC LIMIT 1
                """
            ),
            {"integration_id": integration["id"]},
        ).scalar()
        previous_rows = []
        if previous_run:
            previous_rows = connection.execute(
                text(
                    """
                    SELECT fingerprint, current_severity AS severity, details
                    FROM public.ci_finding_comparisons
                    WHERE pipeline_run_id = :run_id AND comparison_status IN ('NEW','EXISTING','MODIFIED')
                    """
                ),
                {"run_id": previous_run},
            ).mappings().all()
        previous = {str(row["fingerprint"]): {"severity": row["severity"], "details": row["details"] or {}} for row in previous_rows if row["fingerprint"]}
        new_count = 0
        changes: list[dict[str, Any]] = []
        for fingerprint, finding in normalized.items():
            old = previous.pop(fingerprint, None)
            if old is None:
                status = "NEW"
                previous_severity = None
                new_count += 1
            else:
                old_details = old["details"] if isinstance(old["details"], dict) else {}
                previous_severity = old["severity"]
                changed = (
                    str(previous_severity or "").lower() != finding["severity"].lower()
                    or str(old_details.get("title", "")).casefold() != finding["title"].casefold()
                    or str(old_details.get("file", "")).casefold() != finding["file"].casefold()
                )
                status = "MODIFIED" if changed else "EXISTING"
            changes.append(
                {
                    "fingerprint": fingerprint,
                    "status": status,
                    "previous_severity": previous_severity,
                    "current_severity": finding["severity"],
                    "details": finding,
                }
            )
        for fingerprint, old in previous.items():
            details = old["details"] if isinstance(old["details"], dict) else {}
            changes.append(
                {
                    "fingerprint": fingerprint,
                    "status": "RESOLVED",
                    "previous_severity": old["severity"],
                    "current_severity": None,
                    "details": details,
                }
            )
        if new_count >= int(integration["failure_threshold"]):
            policy = "FAIL"
        elif new_count > 0 and new_count >= int(integration["warning_threshold"]):
            policy = "WARNING"
        else:
            policy = "PASS"
        connection.execute(
            text(
                """
                INSERT INTO public.ci_pipeline_runs
                    (id, project_id, pipeline_name, commit_hash, branch_name, status,
                     policy_result, started_at, completed_at, integration_id)
                VALUES (:id, :project_id, :pipeline, :commit_hash, :branch, 'COMPLETED',
                        :policy, NOW(), NOW(), :integration_id)
                """
            ),
            {
                "id": str(run_id), "project_id": integration["project_id"], "pipeline": request.pipeline_name,
                "commit_hash": request.commit_hash, "branch": request.branch_name or integration["branch_name"],
                "policy": policy, "integration_id": integration["id"],
            },
        )
        for change in changes:
            connection.execute(
                text(
                    """
                    INSERT INTO public.ci_finding_comparisons
                        (pipeline_run_id, finding_id, fingerprint, comparison_status,
                         previous_severity, current_severity, details)
                    VALUES (:run_id, NULL, :fingerprint, :status, :previous_severity,
                            :current_severity, CAST(:details AS jsonb))
                    """
                ),
                {
                    "run_id": str(run_id),
                    "fingerprint": change["fingerprint"],
                    "status": change["status"],
                    "previous_severity": change["previous_severity"],
                    "current_severity": change["current_severity"],
                    "details": json.dumps(change["details"]),
                },
            )
        _audit(
            connection,
            {
                "organization_id": integration["organization_id"],
                "id": integration.get("created_by", ""),
            },
            "ci.pipeline_ingested",
            "ci_pipeline_run",
            str(run_id),
            {"new_findings": new_count, "policy": policy, "commit": request.commit_hash},
        )
    return {
        "run_id": str(run_id),
        "status": "COMPLETED",
        "policy_result": policy,
        "new_findings": sum(item["status"] == "NEW" for item in changes),
        "existing_findings": sum(item["status"] == "EXISTING" for item in changes),
        "resolved_findings": sum(item["status"] == "RESOLVED" for item in changes),
        "modified_findings": sum(item["status"] == "MODIFIED" for item in changes),
        "thresholds": {"warning": integration["warning_threshold"], "failure": integration["failure_threshold"]},
    }


@router.get("/ci/runs/{run_id}/findings")
def ci_run_findings(
    run_id: UUID,
    context: dict[str, str] = Depends(_require_company),
) -> dict[str, Any]:
    with _connection() as connection:
        run = connection.execute(
            text(
                """
                SELECT ci.id, ci.project_id FROM public.ci_pipeline_runs ci
                JOIN public.projects p ON p.id = ci.project_id
                WHERE ci.id = :run_id AND p.organization_id = :org_id
                """
            ),
            {"run_id": str(run_id), "org_id": context["organization_id"]},
        ).first()
        if run is None:
            raise HTTPException(status_code=404, detail="Pipeline run not found.")
        rows = connection.execute(
            text(
                """
                SELECT fingerprint, comparison_status, previous_severity, current_severity,
                       details, created_at
                FROM public.ci_finding_comparisons WHERE pipeline_run_id = :run_id
                ORDER BY comparison_status, created_at
                """
            ),
            {"run_id": str(run_id)},
        ).mappings().all()
    return {"findings": [dict(row) for row in rows]}


@router.get("/reports/project/{project_id}.csv")
def company_project_report(
    project_id: UUID,
    context: dict[str, str] = Depends(_require_company),
) -> Response:
    details = company_project_detail(project_id, context)
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["record_type", "project", "timestamp", "status", "file", "category", "issue", "severity", "line", "details"])
    project_name = details["project"]["name"]
    for analysis in details["analyses"]:
        writer.writerow(["analysis", project_name, analysis["created_at"], analysis["status"], "", "", "", "", "", json.dumps(analysis["summary"] or {})])
    for finding in details["findings"]:
        writer.writerow(["finding", project_name, finding["created_at"], "", finding["file_name"], finding["category_name"], finding["subcategory_name"], finding["severity"], finding["line_start"], finding["description"]])
    for candidate in details["candidates"]:
        writer.writerow(["candidate", project_name, candidate["created_at"], candidate["decision"] or candidate["verification_status"], candidate["file_name"], "", candidate["finding_title"], "", "", candidate["explanation"] or candidate["strategy"] or ""])
    for benchmark in details["benchmarks"]:
        writer.writerow(["benchmark", project_name, benchmark["created_at"], benchmark["status"], "", "", benchmark["run_type"], "", "", json.dumps({"energy_kwh": benchmark["energy_consumption_kwh"], "carbon_kg": benchmark["carbon_emissions_kg"], "execution_time_ms": benchmark["execution_time_ms"]})])
    return Response(content=output.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="oasis-project-{project_id}.csv"'})

