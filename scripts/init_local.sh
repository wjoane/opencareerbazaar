#!/usr/bin/env bash
set -euo pipefail

if [ ! -f .env ]; then
  cp .env-example .env
  echo "Created .env from .env-example"
fi

echo "Local environment prepared. Run: make dev-up"
