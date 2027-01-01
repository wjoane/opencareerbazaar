"""Demonstrate the logging API across components and domains.

Run: python scripts/run_logging_demo.py [--log-dir logs]
Then inspect: logs/ingestion/workew/<date>.log, logs/deduplication/general/<date>.log, ...
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Allow running from a clone without installing the package.
_SHARED_SRC = Path(__file__).resolve().parent.parent / "packages" / "shared" / "src"
if _SHARED_SRC.exists() and str(_SHARED_SRC) not in sys.path:
    sys.path.insert(0, str(_SHARED_SRC))

from opencareerbazaar_shared.logging import (  # noqa: E402  (path manipulation above)
    configure,
    correlation_context,
    get_logger,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--log-dir", default="logs")
    parser.add_argument("--level", default="INFO")
    args = parser.parse_args()

    # ingestion logs at TRACE so the demo shows a stack trace; everything else at --level.
    configure(level=args.level, component_levels={"ingestion": "TRACE"}, log_dir=args.log_dir)

    with correlation_context() as cid:
        ingest_workew = get_logger("ingestion", "workew")
        ingest_remotive = get_logger("ingestion", "remotive")
        dedup = get_logger("deduplication", "general")
        normalize = get_logger("normalization", "general")

        ingest_workew.info("portal scan started", correlation=cid)
        ingest_workew.debug("fetching listing page", url="https://workew.com/", attempt=1)
        ingest_remotive.info("portal scan complete", jobs=42)
        normalize.info("normalized listing", fields=11)
        dedup.warn("slow cluster merge, retrying", cluster="CL-9", attempt=2)

        try:
            raise TimeoutError("upstream did not respond")
        except TimeoutError as err:
            # ingestion is at TRACE -> this ERROR also writes the stack trace.
            ingest_workew.error("scrape failed", listing="job-123", exc=err)

    print(f"Wrote logs under {args.log_dir}/<component>/<domain>/<date>.log")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
