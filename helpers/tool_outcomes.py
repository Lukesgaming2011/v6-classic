"""Interpret tool outcomes without searching arbitrary file/log contents for 'error'."""
import json
import re


def tool_result_is_error(result):
    """Recognize structured failures and explicit legacy tool diagnostics.

    Successful reads may contain examples of errors. Structured status takes
    precedence; legacy command exit codes are read from their own output line.
    """
    data = result if isinstance(result, dict) else None
    text = str(result or "").strip()
    if data is None:
        try:
            # CodingSession may append a recovery hint after the JSON object.
            decoded, _ = json.JSONDecoder().raw_decode(text)
            data = decoded if isinstance(decoded, dict) else None
        except (TypeError, ValueError):
            pass
    if data is not None:
        if str(data.get("status", "")).lower() in {"error", "failed", "failure", "blocked", "timeout"}:
            return True
        if data.get("success") is False or data.get("error") or data.get("error_type"):
            return True
        if data.get("syntax_checked") is False:
            return True
        if data.get("tests_run", 0) and data.get("tests_passed") is False:
            return True
        for key in ("returncode", "return_code", "exit_code"):
            if key in data and data[key] is not None:
                try:
                    if int(data[key]) != 0:
                        return True
                except (TypeError, ValueError):
                    pass
        return False
    codes = re.findall(r"^Return code:\s*(-?\d+)\s*$", text, re.MULTILINE | re.IGNORECASE)
    if codes:
        return int(codes[-1]) != 0
    return bool(re.match(
        r"^(?:\[ABORTED BY USER\]|error\b|exception\b|failure\b|failed\b|security violation\b|blocked unsafe\b|timed out\b)",
        text, re.IGNORECASE,
    ))
