"""Air-gapped official Microsoft actions/runner (runner.server) execution engine for CrossWorkFlowCI."""
from __future__ import annotations

from .local_action_server import LocalActionServer
from .normalizer import normalize_repo_workflows
from .runner_engine import EnginePaths, GhaRunResult, ensure_airgap_docker_shim, run_workflows_airgapped
from .verifier import TaskVerifySpec, extract_baseline_from_image, verify_submission

__all__ = [
    "EnginePaths",
    "GhaRunResult",
    "LocalActionServer",
    "TaskVerifySpec",
    "ensure_airgap_docker_shim",
    "extract_baseline_from_image",
    "normalize_repo_workflows",
    "run_workflows_airgapped",
    "verify_submission",
]
