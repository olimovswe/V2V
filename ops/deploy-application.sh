#!/usr/bin/env bash
set -Eeuo pipefail

cd /opt/v2v
/opt/v2v/.venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt
/opt/v2v/.venv/bin/python -m alembic upgrade head
