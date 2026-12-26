"""Connects generated candidates to the existing verification service.

This module does not execute code itself. It only calls
``modules.verification.VerificationService`` (the project's existing safe
execution path) and records the outcome on the candidate. Validation failures
are reflected in candidate status and in the existing ranker's ``risk`` input.
"""

from __future__ import annotations

import logging
from typing import Any

from modules.verification import VerificationService

logger = logging.getLogger(__name__)


class CandidateValidationOrchestrator:
    """Runs existing verification checks and applies results to candidates."""

    def __init__(
        self,
        timeout: float = 20.0,
        service: VerificationService | None = None,
    ) -> None:
        self.timeout = timeout
        self.service = service or VerificationService(timeout=timeout)

    def validate(
        self,
        candidate: dict[str, Any],
        original_code: str,
        language: str = "python",
        test_inputs: list[str] | None = None,
        test_outputs: list[str] | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        """Verify one candidate and mutate/return it with validation state."""
        try:
            verification = self.service.verify(
                original_code=original_code,
                candidate_code=str(candidate.get("source_code") or ""),
                language=language,
                test_inputs=test_inputs,
                test_outputs=test_outputs,
                timeout=timeout or self.timeout,
            ).to_dict()
        except Exception as exc:
            logger.warning(
                "Validation failed unexpectedly: %s", exc.__class__.__name__
            )
            verification = {
                "status": "VALIDATION_ERROR",
                "passed": False,
                "inconclusive": False,
                "syntax_ok": None,
                "behaviour_ok": None,
                "checks": [],
                "tests_total": 0,
                "tests_passed": 0,
                "tests_failed": 0,
                "errors": [f"Validation error: {exc.__class__.__name__}"],
                "notes": [],
            }

        return apply_validation(candidate, verification)

    def validate_candidates(
        self,
        candidates: list[dict[str, Any]],
        original_code: str,
        language: str = "python",
        test_inputs: list[str] | None = None,
        test_outputs: list[str] | None = None,
        timeout: float | None = None,
    ) -> list[dict[str, Any]]:
        return [
            self.validate(
                candidate,
                original_code,
                language=language,
                test_inputs=test_inputs,
                test_outputs=test_outputs,
                timeout=timeout,
            )
            for candidate in candidates
        ]


def apply_validation(
    candidate: dict[str, Any], verification: dict[str, Any]
) -> dict[str, Any]:
    """Record validation state and reflect failures in the ranker risk input."""
    updated = dict(candidate)
    updated["verification"] = verification
    updated["correctness_status"] = verification.get("status", "VERIFICATION_PENDING")
    updated["validation"] = {
        "status": verification.get("status"),
        "passed": bool(verification.get("passed")),
        "inconclusive": bool(verification.get("inconclusive")),
        "syntax_ok": verification.get("syntax_ok"),
        "behaviour_ok": verification.get("behaviour_ok"),
        "errors": list(verification.get("errors") or []),
    }

    passed = bool(verification.get("passed"))
    inconclusive = bool(verification.get("inconclusive"))
    updated["validation_failed"] = not passed and not inconclusive

    if updated["validation_failed"]:
        # Existing ranker reads ``risk`` (0..1). A failed validation is
        # maximum transformation risk; no ranking weights are changed.
        updated["risk"] = 1.0

    return updated


__all__ = ["CandidateValidationOrchestrator", "apply_validation"]
