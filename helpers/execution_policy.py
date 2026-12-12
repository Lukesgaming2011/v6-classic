"""Host execution policy. Opt-in is acknowledgement, not OS isolation."""
import os


class ExecutionDisabledError(RuntimeError):
    pass


def require_host_execution():
    if os.environ.get("V6_ALLOW_HOST_CODE_EXECUTION") != "1":
        raise ExecutionDisabledError(
            "Generated-code execution is disabled. Run V6 in an externally isolated "
            "environment, or explicitly set V6_ALLOW_HOST_CODE_EXECUTION=1 to allow "
            "ordinary subprocess execution with host filesystem and network access."
        )
