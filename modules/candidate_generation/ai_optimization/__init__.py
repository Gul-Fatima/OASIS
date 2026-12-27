"""LangChain integration for OKEB optimization.

Reusable components that extend the existing Gemini candidate workflow:

* ``llm_client`` — LangChain Google Gemini chat model setup
* ``prompts`` — ChatPromptTemplate optimization and evaluation prompts
* ``schemas`` — Pydantic structured response models
* ``optimizer`` — generate candidates and adapt to the existing Candidate shape
* ``evaluator`` — optional evaluation that feeds existing ranking inputs
* ``validator`` — connects candidates to the existing verification service
"""

from .evaluator import (
    LangChainCandidateEvaluator,
    apply_evaluation,
    evaluate_candidates,
)
from .llm_client import LangChainGeminiClient, langchain_available
from .optimizer import LangChainOptimizer, candidate_model_to_candidate
from .prompts import (
    EVALUATION_PROMPT_TEMPLATE,
    OPTIMIZATION_PROMPT_TEMPLATE,
    OPTIMIZATION_SYSTEM,
    prepare_prompt_inputs,
)
from .schemas import (
    CandidateChangeModel,
    CandidateCollection,
    CandidateEvaluationModel,
    OptimizationCandidateModel,
)
from .validator import CandidateValidationOrchestrator, apply_validation

__all__ = [
    "CandidateChangeModel",
    "CandidateCollection",
    "CandidateEvaluationModel",
    "CandidateValidationOrchestrator",
    "EVALUATION_PROMPT_TEMPLATE",
    "LangChainCandidateEvaluator",
    "LangChainGeminiClient",
    "LangChainOptimizer",
    "OPTIMIZATION_PROMPT_TEMPLATE",
    "OPTIMIZATION_SYSTEM",
    "OptimizationCandidateModel",
    "apply_evaluation",
    "apply_validation",
    "candidate_model_to_candidate",
    "evaluate_candidates",
    "langchain_available",
    "prepare_prompt_inputs",
]
