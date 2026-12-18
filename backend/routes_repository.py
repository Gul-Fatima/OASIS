"""GitHub repository connection, analysis, and CI workflow generation."""

from __future__ import annotations

import json
import os
import re
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import requests
import yaml
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, Field


router = APIRouter(prefix="/api", tags=["repository-integration"])

_repositories: dict[str, dict[str, Any]] = {}
_workflows: dict[str, dict[str, Any]] = {}
_ci_runs: dict[str, dict[str, Any]] = {}

_GITHUB_API = "https://api.github.com"
_URL_RE = re.compile(
    r"^https://github\.com/(?P<owner>[A-Za-z0-9](?:[A-Za-z0-9-]{0,38}[A-Za-z0-9])?)/"
    r"(?P<repo>[A-Za-z0-9_.-]+?)(?:\.git)?/?$",
    re.IGNORECASE,
)


class RepositoryConnectRequest(BaseModel):
    repo_url: str = Field(..., min_length=1)
    url: str | None = None


class WorkflowGenerateRequest(BaseModel):
    repository_id: str
    configuration: str | None = None


class WorkflowRegenerateRequest(BaseModel):
    configuration: str | None = None


class CiAnalyzeRequest(BaseModel):
    repository_url: str
    owner: str | None = None
    branch: str | None = None
    commit_sha: str | None = None
    base_commit_sha: str | None = None
    pull_request_id: str | int | None = None
    changed_files: list[str] = Field(default_factory=list)
    test_results: dict[str, Any] = Field(default_factory=dict)
    workflow_run_id: str | int | None = None
    project_context: dict[str, Any] = Field(default_factory=dict)


class DeveloperDecisionRequest(BaseModel):
    decision: str = Field(..., pattern="^(skip|optimize)$")


def _validate_github_url(value: str) -> tuple[str, str]:
    value = unquote(value.strip())
    match = _URL_RE.match(value)
    if not match:
        raise HTTPException(
            status_code=400,
            detail="Enter a valid public GitHub URL, for example https://github.com/owner/repository",
        )
    return match.group("owner"), match.group("repo")


def _github_headers() -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "OASIS-Repository-Analyzer",
    }
    token = os.getenv("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _github_get(path: str) -> Any:
    try:
        response = requests.get(
            f"{_GITHUB_API}/{path}",
            headers=_github_headers(),
            timeout=20,
        )
    except requests.RequestException as exc:
        raise HTTPException(status_code=502, detail=f"GitHub could not be reached: {exc}") from exc

    if response.status_code == 404:
        raise HTTPException(
            status_code=404,
            detail="Repository not found or not accessible. Public repositories require no GitHub token.",
        )
    if response.status_code == 401:
        raise HTTPException(status_code=401, detail="GitHub authentication was rejected.")
    if response.status_code == 403:
        raise HTTPException(status_code=403, detail="GitHub API access is forbidden or the rate limit was exceeded.")
    if not response.ok:
        raise HTTPException(
            status_code=502,
            detail=f"GitHub API returned HTTP {response.status_code}: {response.text[:300]}",
        )
    return response.json()


def _get_file_from_tree(owner: str, repo: str, branch: str, paths: list[str]) -> dict[str, str]:
    found: dict[str, str] = {}
    tree = _github_get(f"repos/{owner}/{repo}/git/trees/{branch}?recursive=1")
    entries = tree.get("tree", []) if isinstance(tree, dict) else []
    wanted = set(paths)
    for entry in entries:
        path = entry.get("path", "")
        if entry.get("type") != "blob" or path not in wanted:
            continue
        try:
            response = requests.get(
                f"{_GITHUB_API}/repos/{owner}/{repo}/contents/{path}",
                headers=_github_headers(),
                params={"ref": branch},
                timeout=20,
            )
            if response.ok:
                payload = response.json()
                import base64

                found[path] = base64.b64decode(payload.get("content", "")).decode("utf-8", errors="replace")
        except requests.RequestException:
            continue
    return found


def _detect_language(languages: dict[str, int]) -> str:
    if not languages:
        return "Unknown"
    return max(languages.items(), key=lambda item: item[1])[0]


def _detect_project(files: list[str], languages: dict[str, int], contents: dict[str, str]) -> dict[str, Any]:
    file_set = set(files)
    names = {Path(path).name.lower(): path for path in files}

    package_json = contents.get("package.json", "")
    requirements = contents.get("requirements.txt", "")
    pyproject = contents.get("pyproject.toml", "")
    pom = contents.get("pom.xml", "")
    gradle = contents.get("build.gradle", "") or contents.get("build.gradle.kts", "")

    main_language = _detect_language(languages)
    framework = "Not detected"
    dependency_manager = "Not detected"
    testing = "Not detected"
    project_type = "Application"

    lower_package = package_json.lower()
    if "next" in lower_package:
        framework = "Next.js"
    elif "react" in lower_package:
        framework = "React"
    elif "@nestjs" in lower_package:
        framework = "NestJS"
    elif "express" in lower_package:
        framework = "Express"
    elif "fastapi" in lower_package or "django" in pyproject.lower() or "fastapi" in requirements.lower():
        framework = "Django" if "django" in pyproject.lower() or "django" in requirements.lower() else "FastAPI"
    elif "spring" in pom.lower():
        framework = "Spring"

    package_names = set(names)
    if "package-lock.json" in package_names:
        dependency_manager = "npm"
    elif "pnpm-lock.yaml" in package_names:
        dependency_manager = "pnpm"
    elif "yarn.lock" in package_names:
        dependency_manager = "Yarn"
    elif "requirements.txt" in package_names or "pyproject.toml" in package_names:
        dependency_manager = "pip" if "requirements.txt" in package_names else "Poetry/pip"
    elif "pom.xml" in package_names:
        dependency_manager = "Maven"
    elif "build.gradle" in package_names or "build.gradle.kts" in package_names:
        dependency_manager = "Gradle"
    elif "go.mod" in package_names:
        dependency_manager = "Go modules"

    package_lower = lower_package
    combined = "\n".join([lower_package, requirements.lower(), pyproject.lower(), pom.lower(), gradle.lower()])
    if "pytest" in combined or any(path.startswith("tests/") or "/test_" in path for path in files):
        testing = "Pytest"
    elif "vitest" in package_lower:
        testing = "Vitest"
    elif "jest" in package_lower:
        testing = "Jest"
    elif "@playwright/test" in package_lower or "playwright" in package_lower:
        testing = "Playwright"
    elif "cypress" in package_lower:
        testing = "Cypress"
    elif "mocha" in package_lower:
        testing = "Mocha"
    elif "junit" in combined:
        testing = "JUnit"
    elif " unittest " in f" {combined} ":
        testing = "unittest"

    source_dirs = []
    for prefix in ("src", "app", "lib", "pages", "components", "backend", "server", "packages"):
        if any(path == prefix or path.startswith(prefix + "/") for path in files):
            source_dirs.append(prefix)
    if not source_dirs:
        source_dirs = sorted({path.split("/", 1)[0] for path in files if "/" in path})[:8]

    relevant_files = [
        path for path in files
        if Path(path).name.lower() in {
            "package.json", "requirements.txt", "pyproject.toml", "pom.xml",
            "build.gradle", "build.gradle.kts", "go.mod", "cargo.toml",
            "pytest.ini", "jest.config.js", "jest.config.ts", "vitest.config.ts",
            "tox.ini", "makefile",
        }
    ]
    workflow_files = sorted(path for path in files if path.startswith(".github/workflows/"))

    if framework in {"Next.js", "React", "NestJS", "Express"}:
        project_type = "Web application"
    elif framework in {"FastAPI", "Django", "Spring"}:
        project_type = "Backend/API"

    return {
        "main_language": main_language,
        "framework": framework,
        "dependency_manager": dependency_manager,
        "testing_framework": testing,
        "project_type": project_type,
        "source_directories": source_dirs,
        "relevant_config_files": relevant_files,
        "existing_workflows": workflow_files,
        "dependency_files": relevant_files,
    }


def _analysis_for(owner: str, repo: str) -> dict[str, Any]:
    metadata = _github_get(f"repos/{owner}/{repo}")
    languages = _github_get(f"repos/{owner}/{repo}/languages")
    default_branch = metadata.get("default_branch") or "main"
    tree = _github_get(f"repos/{owner}/{repo}/git/trees/{default_branch}?recursive=1")
    if isinstance(tree, dict) and tree.get("truncated"):
        raise HTTPException(
            status_code=422,
            detail="GitHub returned a truncated repository tree. Use a smaller repository or configure GitHub API access.",
        )
    files = sorted(
        entry["path"] for entry in tree.get("tree", [])
        if entry.get("type") == "blob" and entry.get("path")
    )
    content_paths = [
        "package.json", "requirements.txt", "pyproject.toml", "pom.xml",
        "build.gradle", "build.gradle.kts", "go.mod", "Cargo.toml",
        "pytest.ini", "tox.ini",
    ]
    contents = _get_file_from_tree(owner, repo, default_branch, content_paths)
    details = _detect_project(files, languages, contents)

    return {
        "repository_name": metadata["name"],
        "owner": metadata["owner"]["login"],
        "full_name": metadata["full_name"],
        "url": f"https://github.com/{owner}/{repo}",
        "clone_url": metadata.get("clone_url"),
        "default_branch": default_branch,
        "main_language": details["main_language"],
        "languages": languages,
        "framework": details["framework"],
        "dependency_manager": details["dependency_manager"],
        "testing_framework": details["testing_framework"],
        "existing_workflows": details["existing_workflows"],
        "source_directories": details["source_directories"],
        "relevant_config_files": details["relevant_config_files"],
        "project_type": details["project_type"],
        "dependency_files": details["dependency_files"],
        "private": bool(metadata.get("private")),
        "analysis_status": "analyzed",
        "ci_installation_status": "not installed" if not details["existing_workflows"] else "workflow detected",
    }


def _workflow_template(analysis: dict[str, Any]) -> str:
    language = (analysis.get("main_language") or "Unknown").lower()
    framework = analysis.get("framework") or "Not detected"
    testing = analysis.get("testing_framework") or "Not detected"
    manager = analysis.get("dependency_manager") or "Not detected"
    api_url = "${{ secrets.OASIS_API_URL }}"
    api_token = "${{ secrets.OASIS_API_TOKEN }}"

    if "python" in language:
        runtime = "python-version: '3.12'"
        setup = """      - name: Install Python dependencies
        run: |
          python -m pip install --upgrade pip
          if [ -f requirements.txt ]; then pip install -r requirements.txt; fi
          if [ -f pyproject.toml ]; then pip install -e .; fi
"""
        lint = """      - name: Run linting
        if: hashFiles('.github/oasis-lint.txt') != ''
        run: cat .github/oasis-lint.txt | sh
"""
        test = (
            "      - name: Run unit tests\n"
            "        if: hashFiles('pytest.ini', 'pyproject.toml', 'tests/**') != ''\n"
            "        run: python -m pytest -q --junitxml=oasis-test-results.xml\n"
        ) if testing in {"Pytest", "unittest", "Not detected"} else ""
    elif language in {"javascript", "typescript"} or framework in {"Next.js", "React", "NestJS", "Express"}:
        runtime = "node-version: '20'"
        setup = """      - name: Install Node dependencies
        run: |
          if [ -f pnpm-lock.yaml ]; then corepack enable && pnpm install --frozen-lockfile
          elif [ -f yarn.lock ]; then corepack enable && yarn install --frozen-lockfile
          else npm ci
          fi
"""
        lint = """      - name: Run linting
        if: hashFiles('package.json') != ''
        run: |
          if npm run | grep -qE '(^| )lint($|:)'; then npm run lint; fi
"""
        test = """      - name: Run unit tests
        if: hashFiles('package.json') != ''
        run: |
          if npm run | grep -qE '(^| )test($|:)'; then npm test -- --runInBand; fi
"""
    elif "java" in language:
        runtime = "java-version: '17'\n          distribution: 'temurin'"
        setup = """      - name: Build with Maven or Gradle
        run: |
          if [ -f mvnw ]; then ./mvnw test -DskipTests
          elif [ -f pom.xml ]; then mvn test -DskipTests
          elif [ -f gradlew ]; then ./gradlew testClasses
          else ./gradlew testClasses
          fi
"""
        lint = ""
        test = """      - name: Run tests
        run: |
          if [ -f mvnw ]; then ./mvnw test
          elif [ -f pom.xml ]; then mvn test
          else ./gradlew test
          fi
"""
    elif "go" in language:
        runtime = "go-version: '1.22'"
        setup = """      - name: Download Go dependencies
        run: go mod download
"""
        lint = ""
        test = """      - name: Run Go tests
        run: go test ./...
"""
    else:
        runtime = ""
        setup = ""
        lint = ""
        test = ""

    runtime_setup = ""
    if runtime:
        if "python" in language:
            runtime_name, setup_action = "Python", "setup-python"
        elif "node" in runtime:
            runtime_name, setup_action = "Node.js", "setup-node"
        elif "java" in runtime:
            runtime_name, setup_action = "Java", "setup-java"
        else:
            runtime_name, setup_action = "Go", "setup-go"
        runtime_setup = f"""      - name: Set up {runtime_name}
        uses: actions/{setup_action}@v5
        with:
          {runtime}
"""

    yaml_text = f"""name: OASIS CI/CD

on:
  push:
  pull_request:

permissions:
  contents: read
  pull-requests: write

jobs:
  oasis-ci:
    runs-on: ubuntu-latest
    timeout-minutes: 30
    env:
      OASIS_API_URL: {api_url}
      OASIS_API_TOKEN: {api_token}
      OASIS_DASHBOARD_URL: "${{{{ secrets.OASIS_DASHBOARD_URL }}}}"
      OASIS_WAIT_TIMEOUT_SECONDS: "${{{{ secrets.OASIS_WAIT_TIMEOUT_SECONDS || '900' }}}}"

    steps:
      - name: Checkout repository
        uses: actions/checkout@v4
        with:
          fetch-depth: 0

{runtime_setup}
{setup}
{lint}
{test}
      - name: Identify changed source files
        id: changed
        shell: bash
        run: |
          set -euo pipefail
          if [ "${{ github.event_name }}" = "pull_request" ]; then
            git diff --name-only "${{ github.event.pull_request.base.sha }}" "${{ github.sha }}" \
              > oasis-changed-files.txt
          else
            BEFORE="${{ github.event.before }}"
            if [ -z "$BEFORE" ] || [[ "$BEFORE" =~ ^0+$ ]]; then
              git diff-tree --no-commit-id --name-only -r "${{ github.sha }}" \
                > oasis-changed-files.txt
            else
              git diff --name-only "$BEFORE" "${{ github.sha }}" \
                > oasis-changed-files.txt
            fi
          fi
          grep -Ev '(^|/)(node_modules|vendor|dist|build|target|\\.git)(/|$)|(^|/)(package-lock\\.json|yarn\\.lock|pnpm-lock\\.yaml)$|\\.(png|jpg|jpeg|gif|svg|pdf|zip|tar|gz|ico|so|dll|exe)$' \
            oasis-changed-files.txt > oasis-changed-source.txt || true
          echo "count=$(wc -l < oasis-changed-source.txt)" >> "$GITHUB_OUTPUT"

      - name: Upload CI report
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: oasis-ci-report-${{{{ github.sha }}}}
          path: |
            oasis-test-results.xml
            oasis-changed-source.txt
          if-no-files-found: ignore

      - name: Send analysis request to OASIS
        id: send-analysis
        if: success() && steps.changed.outputs.count != '0'
        env:
          REPOSITORY_URL: https://github.com/{analysis.get('owner')}/{analysis.get('repository_name')}
        run: |
          test -n "$OASIS_API_URL" || {{ echo "OASIS_API_URL is not configured" >&2; exit 1; }}
          test -n "$OASIS_API_TOKEN" || {{ echo "OASIS_API_TOKEN is not configured" >&2; exit 1; }}
          CHANGED_FILES=$(python -c 'import json,sys; print(json.dumps([x.strip() for x in open(\"oasis-changed-source.txt\") if x.strip()]))')
          curl --fail --silent --show-error \
            -H "Authorization: Bearer $OASIS_API_TOKEN" \
            -H "Content-Type: application/json" \
            -X POST "$OASIS_API_URL/api/ci/analyze" \
            -d "{{\\"repository_url\\":\\"$REPOSITORY_URL\\",\\"owner\\":\\"{analysis.get('owner')}\\",\\"branch\\":\\"${{{{ github.head_ref || github.ref_name }}}}\\",\\"commit_sha\\":\\"${{{{ github.sha }}}}\\",\\"changed_files\\":$CHANGED_FILES,\\"workflow_run_id\\":\\"${{{{ github.run_id }}}}\\",\\"project_context\\":{{\\"main_language\\":\\"{analysis.get('main_language')}\\",\\"framework\\":\\"{framework}\\",\\"testing_framework\\":\\"{testing}\\",\\"dependency_manager\\":\\"{manager}\\"}}}}" \
            > oasis-ci-response.json
          RUN_ID=$(python -c 'import json; print(json.load(open(\"oasis-ci-response.json\"))[\"run_id\"])')
          DASHBOARD_URL=$(python -c 'import json; print(json.load(open(\"oasis-ci-response.json\"))[\"dashboard_url\"])')
          echo "run_id=$RUN_ID" >> "$GITHUB_OUTPUT"
          echo "dashboard_url=$DASHBOARD_URL" >> "$GITHUB_OUTPUT"
          echo "### OASIS CI/CD" >> "$GITHUB_STEP_SUMMARY"
          echo "Analysis started: [$DASHBOARD_URL]($DASHBOARD_URL)" >> "$GITHUB_STEP_SUMMARY"

      - name: Wait for developer decision and optimization
        if: success() && steps.changed.outputs.count != '0'
        run: |
          set -euo pipefail
          test -n "$OASIS_API_URL" && test -n "$OASIS_API_TOKEN"
          RUN_ID="${{{{ steps.send-analysis.outputs.run_id }}}}"
          DASHBOARD_URL="${{{{ steps.send-analysis.outputs.dashboard_url }}}}"
          TIMEOUT_SECONDS="${{{{ env.OASIS_WAIT_TIMEOUT_SECONDS }}}}"
          DEADLINE=$(( $(date +%s) + TIMEOUT_SECONDS ))
          while true; do
            RESPONSE=$(curl --fail --silent --show-error \
              -H "Authorization: Bearer $OASIS_API_TOKEN" \
              "$OASIS_API_URL/api/ci/runs/$RUN_ID")
            STATUS=$(python -c 'import json,sys; print(json.load(sys.stdin)["status"])' <<< "$RESPONSE")
            echo "OASIS pipeline status: $STATUS"
            case "$STATUS" in
              COMPLETED|COMPLETED_WITHOUT_OPTIMIZATION|OPTIMIZATION_FAILED|ANALYSIS_FAILED)
                echo "$RESPONSE" > oasis-ci-final.json
                break
                ;;
            esac
            if [ "$(date +%s)" -ge "$DEADLINE" ]; then
              echo "OASIS pipeline timed out waiting for developer action." >&2
              echo "Dashboard: $DASHBOARD_URL" >> "$GITHUB_STEP_SUMMARY"
              exit 124
            fi
            sleep 15
          done
          echo "### OASIS CI/CD final status" >> "$GITHUB_STEP_SUMMARY"
          echo "Status: **$STATUS**" >> "$GITHUB_STEP_SUMMARY"
          echo "Details: [$DASHBOARD_URL]($DASHBOARD_URL)" >> "$GITHUB_STEP_SUMMARY"
          if [ "${{{{ github.event_name }}}}" = "pull_request" ]; then
            gh pr comment "${{{{ github.event.pull_request.number }}}}" \
              --repo "${{{{ github.repository }}}}" \
              --body "OASIS pipeline **$STATUS**. Review or choose Optimize/Skip: $DASHBOARD_URL" || true
          fi
          if [ "$STATUS" = "ANALYSIS_FAILED" ] || [ "$STATUS" = "OPTIMIZATION_FAILED" ]; then
            exit 1
          fi
"""

    try:
        yaml.safe_load(yaml_text)
    except yaml.YAMLError as exc:
        raise HTTPException(status_code=500, detail=f"Generated workflow is invalid YAML: {exc}") from exc
    return yaml_text


@router.post("/repositories/connect")
def connect_repository(request: RepositoryConnectRequest) -> dict[str, Any]:
    repo_url = request.repo_url or request.url
    if not repo_url:
        raise HTTPException(status_code=400, detail="repository URL is required")
    owner, repo = _validate_github_url(repo_url)
    analysis = _analysis_for(owner, repo)
    repository_id = str(uuid.uuid5(uuid.NAMESPACE_URL, analysis["url"]))
    record = {**analysis, "repository_id": repository_id}
    _repositories[repository_id] = record
    return record


@router.get("/repositories")
def list_repositories() -> dict[str, Any]:
    return {"repositories": list(_repositories.values()), "count": len(_repositories)}


@router.get("/repositories/{repository_id}")
def get_repository(repository_id: str) -> dict[str, Any]:
    if repository_id not in _repositories:
        raise HTTPException(status_code=404, detail="Repository connection not found")
    return _repositories[repository_id]


@router.post("/repositories/{repository_id}/analyze")
def analyze_repository(repository_id: str) -> dict[str, Any]:
    if repository_id not in _repositories:
        raise HTTPException(status_code=404, detail="Repository connection not found")
    record = _repositories[repository_id]
    owner = record["owner"]
    repo = record["repository_name"]
    refreshed = _analysis_for(owner, repo)
    refreshed["repository_id"] = repository_id
    _repositories[repository_id] = refreshed
    return refreshed


@router.post("/workflows/generate")
def generate_workflow(request: WorkflowGenerateRequest) -> dict[str, Any]:
    if request.repository_id not in _repositories:
        raise HTTPException(status_code=404, detail="Repository connection not found")
    record = _repositories[request.repository_id]
    workflow_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{request.repository_id}:{json.dumps(record, sort_keys=True)}"))
    yaml_text = _workflow_template(record)
    workflow = {
        "workflow_id": workflow_id,
        "repository_id": request.repository_id,
        "filename": ".github/workflows/oasis-ci.yml",
        "yaml": yaml_text,
        "configuration": request.configuration or "auto",
        "repository": record,
    }
    _workflows[workflow_id] = workflow
    record["generated_yaml_status"] = "generated"
    record["workflow_id"] = workflow_id
    return workflow


@router.get("/workflows")
def list_workflows() -> dict[str, Any]:
    return {"workflows": list(_workflows.values()), "count": len(_workflows)}


@router.get("/workflows/{workflow_id}")
def get_workflow(workflow_id: str) -> dict[str, Any]:
    if workflow_id not in _workflows:
        raise HTTPException(status_code=404, detail="Generated workflow not found")
    return _workflows[workflow_id]


@router.get("/workflows/{workflow_id}/download")
def download_workflow(workflow_id: str) -> Response:
    if workflow_id not in _workflows:
        raise HTTPException(status_code=404, detail="Generated workflow not found")
    content = _workflows[workflow_id]["yaml"].encode("utf-8")
    return Response(
        content=content,
        media_type="application/x-yaml",
        headers={"Content-Disposition": 'attachment; filename="oasis-ci.yml"'},
    )


@router.post("/workflows/{workflow_id}/regenerate")
def regenerate_workflow(workflow_id: str, request: WorkflowRegenerateRequest) -> dict[str, Any]:
    if workflow_id not in _workflows:
        raise HTTPException(status_code=404, detail="Generated workflow not found")
    existing = _workflows[workflow_id]
    repository_id = existing["repository_id"]
    return generate_workflow(WorkflowGenerateRequest(
        repository_id=repository_id,
        configuration=request.configuration,
    ))


@router.post("/ci/analyze")
def analyze_ci(request: CiAnalyzeRequest) -> dict[str, Any]:
    run_id = str(uuid.uuid4())
    owner, repo = _validate_github_url(request.repository_url)
    issues = []
    for path in request.changed_files:
        if path and not path.startswith(".github/workflows/"):
            issues.append({
                "file_path": path,
                "severity": "medium",
                "description": "Changed file is awaiting static energy analysis.",
                "optimization_available": True,
            })
    record = {
        "run_id": run_id,
        "repository_url": request.repository_url,
        "repository": f"{owner}/{repo}",
        "owner": request.owner or owner,
        "branch": request.branch,
        "commit_sha": request.commit_sha,
        "base_commit_sha": request.base_commit_sha,
        "pull_request_id": request.pull_request_id,
        "changed_files": request.changed_files,
        "test_results": request.test_results,
        "workflow_run_id": request.workflow_run_id,
        "project_context": request.project_context,
        "ci_status": "success",
        "analysis_status": "pending",
        "issue_count": len(issues),
        "issues": issues,
        "optimization_status": "awaiting_decision" if issues else "not_needed",
        "developer_decision": None,
        "verification_status": "not_started",
    }
    _ci_runs[run_id] = record
    record["analysis_status"] = "completed"
    return record


@router.get("/ci/runs")
def list_ci_runs(repository: str | None = Query(default=None), status: str | None = Query(default=None)) -> dict[str, Any]:
    runs = list(_ci_runs.values())
    if repository:
        runs = [run for run in runs if repository.lower() in run["repository"].lower()]
    if status:
        runs = [run for run in runs if run["ci_status"].lower() == status.lower()]
    return {"runs": runs, "count": len(runs)}


@router.get("/ci/runs/{run_id}")
def get_ci_run(run_id: str) -> dict[str, Any]:
    if run_id not in _ci_runs:
        raise HTTPException(status_code=404, detail="CI run not found")
    return _ci_runs[run_id]


@router.get("/ci/runs/{run_id}/status")
def get_ci_status(run_id: str) -> dict[str, Any]:
    return get_ci_run(run_id)


@router.get("/ci/runs/{run_id}/report")
def get_ci_report(run_id: str) -> dict[str, Any]:
    return get_ci_run(run_id)


@router.post("/ci/runs/{run_id}/decision")
def set_ci_decision(run_id: str, request: DeveloperDecisionRequest) -> dict[str, Any]:
    run = get_ci_run(run_id)
    run["developer_decision"] = request.decision
    if request.decision == "skip":
        run["optimization_status"] = "skipped"
        run["verification_status"] = "not_required"
    else:
        run["optimization_status"] = "queued"
        run["verification_status"] = "queued"
    return run

