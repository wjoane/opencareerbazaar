# Host-side scripts

Host-Python and shell scripts for local iteration without Docker. The
container-side demo scripts (the ones behind `make *-demo`) live in
`apps/api/app/scripts/` instead.

| Script | Purpose |
|---|---|
| `init_local.sh` | One-time local bootstrap: copies `.env-example` to `.env` if missing. |
| `run_ingestion_demo.py` | Filesystem-only ingestion demo (`make ingest-files-demo`): runs the portal pipeline with the filesystem artifact store, no Postgres/MinIO. |
| `run_normalization_demo.py` | Filesystem-only normalization demo (`make normalize-files-demo`) over the ingestion demo's output. |
| `run_dedup_demo.py` | Thin host-side wrapper used while iterating on dedup primitives; the persisted flow is `make dedup-demo`. |
| `run_logging_demo.py` | Exercises the shared logging facade (levels, domains, redaction) and writes sample log files. |

Run them with the repo-root virtualenv (`.venv`) after installing the
packages editable; the `make *-files-demo` targets wire the right arguments.
