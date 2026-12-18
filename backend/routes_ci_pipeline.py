"""Interactive GitHub CI/CD pipeline endpoints."""

from __future__ import annotations
from dotenv import load_dotenv
from pathlib import Path

import ast
import hashlib
import json
import os
import requests
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text

from backend.auth_security import read_token
from backend.database import engine
from modules.candidate_generation import CandidateGenerator
from modules.candidate_ranking import rank_candidates
from modules.code_understanding.language_config import get_language_config_manager
from modules.code_understanding.parser import parse_code
from modules.energy_detection.detector import detect_smells

load_dotenv(Path(__file__).resolve().parent / ".env")

router = APIRouter(prefix="/api/ci", tags=["interactive-ci"])

_GITHUB_API = "https://api.github.com"


class CiAnalyzeRequest(BaseModel):
    repository_url: str = Field(min_length=1)
    owner: str | None = None
    branch: str | None = None
    commit_sha: str | None = None
    base_commit_sha: str | None = None
    pull_request_id: str | int | None = None
    changed_files: list[str] = Field(default_factory=list)
    test_results: dict[str, Any] = Field(default_factory=dict)
    workflow_run_id: str | int | None = None
    project_context: dict[str, Any] = Field(default_factory=dict)


class CiDecisionRequest(BaseModel):
    decision: str = Field(pattern="^(optimize|skip)$")


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ensure_schema() -> None:
    statements = (
        """
        CREATE TABLE IF NOT EXISTS public.interactive_ci_runs (
            id UUID PRIMARY KEY,
            repository_url TEXT NOT NULL,
            repository VARCHAR(255) NOT NULL,
            owner VARCHAR(255),
            branch VARCHAR(255),
            commit_sha VARCHAR(255),
            base_commit_sha VARCHAR(255),
            pull_request_id TEXT,
            changed_files JSONB NOT NULL DEFAULT '[]'::jsonb,
            test_results JSONB NOT NULL DEFAULT '{}'::jsonb,
            workflow_run_id TEXT,
            project_context JSONB NOT NULL DEFAULT '{}'::jsonb,
            status VARCHAR(64) NOT NULL,
            ci_status VARCHAR(32) NOT NULL DEFAULT 'success',
            analysis JSONB NOT NULL DEFAULT '{}'::jsonb,
            optimization JSONB NOT NULL DEFAULT '{}'::jsonb,
            decision JSONB,
            started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            completed_at TIMESTAMPTZ,
            duplicate_key VARCHAR(255) UNIQUE
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS public.interactive_ci_events (
            id UUID PRIMARY KEY,
            run_id UUID NOT NULL REFERENCES public.interactive_ci_runs(id) ON DELETE CASCADE,
            status VARCHAR(64) NOT NULL,
            event_type VARCHAR(32) NOT NULL,
            message TEXT NOT NULL,
            payload JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """,
        "CREATE INDEX IF NOT EXISTS interactive_ci_events_run_idx ON public.interactive_ci_events (run_id, created_at)",
        "CREATE INDEX IF NOT EXISTS interactive_ci_runs_repo_idx ON public.interactive_ci_runs (repository, started_at DESC)",
    )
    try:
        with engine.begin() as connection:
            for statement in statements:
                connection.execute(text(statement))
    except Exception as error:
        raise HTTPException(
            status_code=503,
            detail="CI pipeline storage is unavailable. Check DATABASE_URL and PostgreSQL connectivity.",
        ) from error


def _require_ci_token(authorization: str | None = Header(default=None)) -> None:
    expected = os.getenv("OASIS_API_TOKEN", "").strip()
    if not expected:
        raise HTTPException(status_code=503, detail="OASIS_API_TOKEN is not configured.")
    supplied = authorization.split(" ", 1)[1].strip() if authorization and authorization.lower().startswith("bearer ") else ""
    if not supplied or not hashlib.sha256(supplied.encode()).digest() == hashlib.sha256(expected.encode()).digest():
        raise HTTPException(status_code=401, detail="Invalid CI API token.")


def _require_developer(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Sign in to make a pipeline decision.")
    payload = read_token(authorization.split(" ", 1)[1].strip())
    if payload is None:
        raise HTTPException(status_code=401, detail="Your session is invalid or has expired.")
    return payload


def _validate_repository(value: str) -> tuple[str, str]:
    import re
    match = re.match(r"^https://github\.com/([^/]+)/([^/.]+(?:\.git)?)/?$", value.strip(), re.I)
    if not match:
        raise HTTPException(status_code=400, detail="repository_url must be a valid GitHub HTTPS URL.")
    repo = match.group(2)
    if repo.endswith(".git"):
        repo = repo[:-4]
    return match.group(1), repo


def _github_headers() -> dict[str, str]:
    return {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {os.getenv('GITHUB_TOKEN')}" if os.getenv("GITHUB_TOKEN") else "",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "OASIS-CI-Pipeline",
    }


def _fetch_github_source(owner: str, repo: str, branch: str, paths: list[str]) -> dict[str, str]:
    found: dict[str, str] = {}
    ref = branch or "main"
    for path in paths:
        try:
            response = requests.get(
                f"{_GITHUB_API}/repos/{owner}/{repo}/contents/{path}",
                headers=_github_headers(),
                params={"ref": ref},
                timeout=20,
            )
            if not response.ok:
                continue
            payload = response.json()
            content = payload.get("content")
            if content:
                import base64
                found[path] = base64.b64decode(content).decode("utf-8", errors="replace")
        except requests.RequestException:
            continue
    return found


def _insert_event(connection: Any, run_id: str, status: str, event_type: str, message: str, payload: dict[str, Any]) -> None:
    connection.execute(
        text(
            """
            INSERT INTO public.interactive_ci_events
              (id, run_id, status, event_type, message, payload)
            VALUES (:id, :run_id, :status, :event_type, :message, CAST(:payload AS jsonb))
            """
        ),
        {"id": str(uuid.uuid4()), "run_id": run_id, "status": status,
         "event_type": event_type, "message": message, "payload": json.dumps(payload)},
    )


def _update_run(run_id: str, status: str, fields: dict[str, Any] | None = None, event: tuple[str, str, dict[str, Any] | None] | None = None) -> None:
    fields = fields or {}
    set_columns = ["status = :status", "updated_at = NOW()"]
    params: dict[str, Any] = {"status": status, "run_id": run_id}
    for name, value in fields.items():
        if name == "completed_at":
            set_columns.append("completed_at = NOW()")
        else:
            set_columns.append(f"{name} = CAST(:{name} AS jsonb)")
            params[name] = json.dumps(value)
    with engine.begin() as connection:
        connection.execute(
            text(f"UPDATE public.interactive_ci_runs SET {', '.join(set_columns)} WHERE id = :run_id"),
            params,
        )
        if event:
            _insert_event(connection, run_id, status, event[0], event[1], event[2] or {})


def _get_run(run_id: str) -> dict[str, Any]:
    with engine.connect() as connection:
        row = connection.execute(
            text("SELECT * FROM public.interactive_ci_runs WHERE id = :id"),
            {"id": run_id},
        ).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="CI pipeline run not found.")
    data = dict(row)
    for key in ("started_at", "updated_at", "completed_at"):
        if data.get(key) is not None:
            data[key] = data[key].isoformat()
    data["dashboard_url"] = f"{os.getenv('OASIS_DASHBOARD_URL', 'http://localhost:3000').rstrip('/')}/ci/pipeline/{run_id}"
    return data


@router.post("/analyze", status_code=202)
def analyze_ci(
    request: CiAnalyzeRequest,
    background_tasks: BackgroundTasks,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    # Header validation is intentionally explicit so the dependency does not
    # silently accept requests without an Authorization header.
    _require_ci_token(authorization)
    _ensure_schema()
    owner, repo = _validate_repository(request.repository_url)
    owner = request.owner or owner
    run_id = str(uuid.uuid4())
    duplicate_key = hashlib.sha256(
        f"{owner}/{repo}|{request.commit_sha}|{request.workflow_run_id}".encode()
    ).hexdigest()
    started = _utcnow()
    with engine.begin() as connection:
        existing = connection.execute(
            text("SELECT id::text FROM public.interactive_ci_runs WHERE duplicate_key = :key"),
            {"key": duplicate_key},
        ).scalar()
        if existing:
            run_id = str(existing)
        else:
            connection.execute(
                text(
                    """
                    INSERT INTO public.interactive_ci_runs
                      (id, repository_url, repository, owner, branch, commit_sha, base_commit_sha,
                       pull_request_id, changed_files, test_results, workflow_run_id, project_context,
                       status, ci_status, started_at, duplicate_key)
                    VALUES (:id, :repository_url, :repository, :owner, :branch, :commit_sha, :base_commit_sha,
                       :pull_request_id, CAST(:changed_files AS jsonb), CAST(:test_results AS jsonb),
                       :workflow_run_id, CAST(:project_context AS jsonb), 'REPOSITORY_RECEIVED',
                       'success', NOW(), :duplicate_key)
                    """
                ),
                {
                    "id": run_id, "repository_url": request.repository_url,
                    "repository": f"{owner}/{repo}", "owner": owner,
                    "branch": request.branch or "main", "commit_sha": request.commit_sha,
                    "base_commit_sha": request.base_commit_sha,
                    "pull_request_id": str(request.pull_request_id) if request.pull_request_id is not None else None,
                    "changed_files": json.dumps(request.changed_files),
                    "test_results": json.dumps(request.test_results),
                    "workflow_run_id": str(request.workflow_run_id) if request.workflow_run_id is not None else None,
                    "project_context": json.dumps(request.project_context),
                    "duplicate_key": duplicate_key,
                },
            )
            _insert_event(connection, run_id, "REPOSITORY_RECEIVED", "progress",
                          "Repository and CI metadata received.", {"changed_file_count": len(request.changed_files)})
    if not existing:
        background_tasks.add_task(_run_analysis, run_id)
    return {
        "run_id": run_id,
        "dashboard_url": f"{os.getenv('OASIS_DASHBOARD_URL', 'http://localhost:3000').rstrip('/')}/ci/pipeline/{run_id}",
        "status": "REPOSITORY_RECEIVED",
        "analysis_status": "queued",
    }


def _run_analysis(run_id: str) -> None:
    run = _get_run(run_id)
    try:
        _update_run(run_id, "CI_CHECKS_COMPLETED", event=("progress", "CI checks completed.", None))
        _update_run(run_id, "ANALYSIS_RUNNING", event=("progress", "Static code analysis started.", None))
        source_map = _fetch_github_source(
            run["owner"], run["repository"].split("/", 1)[1],
            run["branch"], run["changed_files"],
        )
        findings: list[dict[str, Any]] = []
        recommendations: list[str] = []
        for path, source in source_map.items():
            language = get_language_config_manager().detect_language_from_filename(path) or "python"
            try:
                state = parse_code(source, path=path, language=language)
                detections = detect_smells(state, source, language)
            except Exception as error:
                detections = [{
                    "category": "analysis_error",
                    "severity": "high",
                    "description": f"Analysis could not parse this file: {error}",
                    "location": {"file": path, "line": None},
                }]
            for detection in detections:
                location = detection.get("location") or {}
                findings.append({
                    "file_path": path,
                    "line": location.get("line"),
                    "function": location.get("function"),
                    "severity": detection.get("severity") or "medium",
                    "category": detection.get("category_id") or detection.get("subcategory_id") or "energy_smell",
                    "subcategory": detection.get("subcategory_id"),
                    "title": detection.get("title") or detection.get("rule_id") or "Code smell",
                    "description": detection.get("description") or detection.get("message") or "Review the detected pattern.",
                })
                strategy = detection.get("strategy")
                if strategy:
                    recommendations.append(str(strategy))
        analysis = {
            "progress": 100,
            "status": "completed",
            "finding_count": len(findings),
            "code_smells": [x for x in findings if x["category"] != "energy_smell"],
            "energy_smells": findings,
            "findings": findings,
            "recommendations": list(dict.fromkeys(recommendations)),
            "source": source_map,
            "completed_at": _utcnow(),
        }
        _update_run(
            run_id,
            "ANALYSIS_COMPLETED",
            {"analysis": analysis},
            ("analysis", "Analysis completed. Awaiting developer decision.", {"finding_count": len(findings)}),
        )
        _update_run(
            run_id,
            "AWAITING_DEVELOPER_DECISION",
            event=("decision", "Awaiting developer decision.", None),
        )
    except Exception as error:
        analysis = {"status": "failed", "progress": 0, "error": str(error), "completed_at": _utcnow()}
        _update_run(run_id, "ANALYSIS_FAILED", {"analysis": analysis},
                    ("error", "Automatic analysis failed.", {"error": str(error)}))


@router.get("/runs/{run_id}")
def get_ci_run(run_id: str) -> dict[str, Any]:
    _ensure_schema()
    return _get_run(run_id)


@router.get("/runs/{run_id}/results")
def get_ci_results(run_id: str) -> dict[str, Any]:
    run = get_ci_run(run_id)
    return {
        "run_id": run_id,
        "status": run["status"],
        "analysis": run["analysis"],
        "optimization": run["optimization"],
        "decision": run["decision"],
        "test_results": run["test_results"],
    }


@router.post("/runs/{run_id}/decision")
def decide_ci_run(
    run_id: str,
    request: CiDecisionRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    identity = _require_developer(authorization)
    _ensure_schema()
    run = _get_run(run_id)
    if run["decision"] is not None:
        raise HTTPException(status_code=409, detail="A decision has already been recorded for this pipeline run.")
    if run["status"] not in {"ANALYSIS_COMPLETED", "AWAITING_DEVELOPER_DECISION"}:
        raise HTTPException(status_code=409, detail=f"Decision cannot be made while status is {run['status']}.")
    decision = {
        "decision": request.decision,
        "decided_by": identity.get("email"),
        "decided_at": _utcnow(),
        "identity": identity.get("full_name") or identity.get("email"),
    }
    if request.decision == "skip":
        optimization = {
            "status": "SKIPPED",
            "message": "Optimization skipped by the developer. Original code was preserved.",
        }
        _update_run(run_id, "COMPLETED_WITHOUT_OPTIMIZATION",
                    {"decision": decision, "optimization": optimization, "completed_at": True},
                    ("decision", "Developer skipped optimization.", decision))
    else:
        _update_run(run_id, "OPTIMIZATION_APPROVED", {"decision": decision},
                    ("decision", "Developer approved optimization.", decision))
        _update_run(run_id, "OPTIMIZATION_RUNNING",
                    event=("progress", "Optimization candidate generation started.", None))
    return get_ci_run(run_id)


@router.post("/runs/{run_id}/optimize", status_code=202)
def optimize_ci_run(
    run_id: str,
    background_tasks: BackgroundTasks,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    _require_developer(authorization)
    run = get_ci_run(run_id)
    if not run["decision"] or run["decision"].get("decision") != "optimize":
        raise HTTPException(status_code=409, detail="Optimization is only allowed after explicit approval.")
    if run["status"] not in {"OPTIMIZATION_APPROVED", "OPTIMIZATION_RUNNING"}:
        raise HTTPException(status_code=409, detail=f"Optimization cannot start while status is {run['status']}.")
    optimization = run["optimization"]
    if optimization and optimization.get("status") in {"RUNNING", "COMPLETED"}:
        raise HTTPException(status_code=409, detail="Optimization has already been started or completed.")
    _update_run(run_id, "OPTIMIZATION_RUNNING",
                {"optimization": {"status": "RUNNING", "progress": 5, "candidates": []}},
                ("progress", "Optimization job queued.", None))
    background_tasks.add_task(_run_optimization, run_id)
    return get_ci_run(run_id)


def _run_optimization(run_id: str) -> None:
    run = _get_run(run_id)
    try:
        source_map = run["analysis"].get("source") or {}
        if not source_map:
            source_map = _fetch_github_source(
                run["owner"], run["repository"].split("/", 1)[1],
                run["branch"], run["changed_files"],
            )
        candidates_output: list[dict[str, Any]] = []
        findings = run["analysis"].get("findings") or []
        for path, source in source_map.items():
            file_findings = [x for x in findings if x.get("file_path") == path]
            if not file_findings:
                continue
            language = get_language_config_manager().detect_language_from_filename(path) or "python"
            generator = CandidateGenerator()
            if not generator.is_available:
                raise RuntimeError("Candidate generation is not configured. Set an AI provider API key.")
            candidates = generator.generate(
                source_code=source,
                detections=file_findings,
                language=language,
                num_candidates=3,
                path=path,
            )
            candidates = rank_candidates(
                [candidate.to_dict() if hasattr(candidate, "to_dict") else dict(candidate)
                 for candidate in candidates],
                original_code=source,
                detection_count=len(file_findings),
            )
            for candidate in candidates:
                optimized = candidate.get("source_code") or ""
                syntax_ok = False
                syntax_detail = "Only Python syntax verification is available in this safe pipeline mode."
                if language.lower() == "python":
                    try:
                        ast.parse(optimized)
                        syntax_ok = True
                        syntax_detail = "Candidate syntax parsed successfully."
                    except SyntaxError as error:
                        syntax_detail = f"Syntax error: {error}"
                    except Exception as error:
                        syntax_detail = f"Syntax verification failed: {error}"
                verification = {
                    "status": "VERIFIED" if syntax_ok else "VERIFICATION_FAILED",
                    "passed": syntax_ok,
                    "syntax_ok": syntax_ok,
                    "behaviour_ok": None,
                    "checks": [{"name": "syntax", "passed": syntax_ok, "detail": syntax_detail}],
                    "errors": [] if syntax_ok else [syntax_detail],
                    "notes": ["Behavioural execution is disabled for untrusted repository code; run repository tests before applying."],
                }
                candidates_output.append({
                    "file_path": path,
                    "original_code": source,
                    "optimized_code": optimized,
                    "strategy": candidate.get("strategy"),
                    "reasoning": candidate.get("explanation") or candidate.get("reasoning"),
                    "verification": verification,
                    "metrics": {"measured": False, "original": None, "optimized": None},
                })
        _update_run(run_id, "VERIFICATION_RUNNING",
                    event=("progress", "Candidate syntax verification completed; preparing final results.", None))
        optimization = {
            "status": "COMPLETED",
            "progress": 100,
            "candidate_count": len(candidates_output),
            "candidates": candidates_output,
            "verification_mode": "SYNTAX_ONLY",
            "completed_at": _utcnow(),
            "preserved_original": True,
            "applied": False,
            "limitation": "Candidates are never auto-applied. Behavioural execution and benchmark measurements are disabled for untrusted repository code.",
        }
        _update_run(run_id, "COMPLETED", {"optimization": optimization},
                    ("complete", "Optimization and verification process completed.", {"candidate_count": len(candidates_output)}))
    except Exception as error:
        optimization = {
            "status": "FAILED",
            "progress": 100,
            "error": str(error),
            "preserved_original": True,
            "applied": False,
            "completed_at": _utcnow(),
        }
        _update_run(run_id, "OPTIMIZATION_FAILED", {"optimization": optimization},
                    ("error", "Optimization failed; the original code was preserved.", {"error": str(error)}))


@router.get("/runs/{run_id}/events")
def get_ci_events(run_id: str) -> dict[str, Any]:
    _ensure_schema()
    get_ci_run(run_id)
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                """
                SELECT id::text, status, event_type, message, payload, created_at
                FROM public.interactive_ci_events
                WHERE run_id = :run_id
                ORDER BY created_at ASC
                """
            ),
            {"run_id": run_id},
        ).mappings().all()
    events = []
    for row in rows:
        item = dict(row)
        item["created_at"] = item["created_at"].isoformat()
        events.append(item)
    return {"run_id": run_id, "events": events, "count": len(events)}
