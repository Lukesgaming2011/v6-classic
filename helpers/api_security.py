"""Small, independently testable API authentication and binding policy."""
import hmac
import os


def server_settings():
    host = os.environ.get("V6_API_HOST", "127.0.0.1")
    token = os.environ.get("V6_API_TOKEN", "").strip()
    if len(token) < 32:
        raise ValueError("Set V6_API_TOKEN to a random secret of at least 32 characters.")
    return host, token


def authorized(header, token):
    if not token or not isinstance(header, str):
        return False
    scheme, separator, supplied = header.partition(" ")
    return bool(separator and scheme.lower() == "bearer" and
                hmac.compare_digest(supplied.encode("utf-8"), token.encode("utf-8")))
