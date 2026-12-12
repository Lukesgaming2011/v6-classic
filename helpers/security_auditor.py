# security_auditor.py - Autonomous Static Code Security & Safety Auditor for V6
import ast
from typing import List, Dict, Any

class CodeSecurityAuditor:
    DANGEROUS_CALLS = {"os.system", "eval", "exec"}

    def audit_source(self, code_str: str) -> Dict[str, Any]:
        issues = []
        try:
            tree = ast.parse(code_str)
        except Exception as e:
            return {"valid_ast": False, "safety_score": 0.0, "issues": [str(e)]}

        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                call_name = ""
                if isinstance(node.func, ast.Name):
                    call_name = node.func.id
                elif isinstance(node.func, ast.Attribute):
                    val = node.func.value.id if isinstance(node.func.value, ast.Name) else ""
                    call_name = f"{val}.{node.func.attr}"
                if call_name in self.DANGEROUS_CALLS:
                    issues.append("Security Alert: Potentially unsafe invocation of " + str(call_name) + " at line " + str(node.lineno))

        score = max(0.0, 100.0 - len(issues) * 35.0)
        return {
            "valid_ast": True,
            "safety_score": score,
            "issues": issues,
            "is_secure": len(issues) == 0
        }

def _verify():
    auditor = CodeSecurityAuditor()
    safe_code = "import math\ndef calc(x): return math.sqrt(x)"
    unsafe_code = "import os\nos.system(\"whoami\")"
    res_safe = auditor.audit_source(safe_code)
    res_unsafe = auditor.audit_source(unsafe_code)
    assert res_safe["is_secure"] is True
    assert res_unsafe["is_secure"] is False
    print("Security Auditor Verified.")

if __name__ == "__main__":
    _verify()
