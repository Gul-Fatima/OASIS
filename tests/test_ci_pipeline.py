import pytest
from fastapi import HTTPException

from backend.routes_ci_pipeline import (
    CiDecisionRequest,
    _validate_repository,
)


def test_valid_repository_url_is_normalized():
    owner, repo = _validate_repository("https://github.com/Gul-Fatima/OASIS.git")
    assert owner == "Gul-Fatima"
    assert repo == "OASIS"


def test_invalid_repository_url_is_rejected():
    with pytest.raises(HTTPException) as caught:
        _validate_repository("git@github.com:Gul-Fatima/OASIS.git")
    assert caught.value.status_code == 400


@pytest.mark.parametrize("decision", ["optimize", "skip"])
def test_supported_decisions(decision):
    assert CiDecisionRequest(decision=decision).decision == decision
