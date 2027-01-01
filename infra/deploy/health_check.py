"""Check a new version from inside the API container; see deploy.sh."""

import urllib.error
import urllib.request

CHECKS = [
    ("api", "http://127.0.0.1:8000/health", 200),
    # An unknown session is looked up in the database: 401 proves that the read works.
    ("database", "http://127.0.0.1:8000/api/v1/auth/me", 401),
    ("web", "http://web:3000/", 200),
    ("litellm", "http://litellm:4000/health/liveliness", 200),
    ("mlflow", "http://mlflow:5000/health", 200),
]


def status(url: str) -> int | str:
    request = urllib.request.Request(url, headers={"Cookie": "ocb_session=health-check"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status
    except urllib.error.HTTPError as error:
        return error.code
    except OSError as error:
        return str(error)


failed = [f"{name}: {got}" for name, url, want in CHECKS if (got := status(url)) != want]
if failed:
    raise SystemExit("not healthy: " + ", ".join(failed))
