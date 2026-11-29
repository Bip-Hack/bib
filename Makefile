.PHONY: setup check security budget clean

PYTHON := .venv/bin/python
PYTEST := .venv/bin/pytest

setup:
	uv venv --python 3.12 .venv
	uv pip install --python .venv/bin/python -e ".[dev]"

check:
	$(PYTHON) scripts/check_secrets.py
	$(PYTEST) -q

security:
	$(PYTHON) scripts/check_secrets.py
	@command -v gitleaks >/dev/null && gitleaks detect --source . --no-banner || echo "gitleaks not installed"
	@test -x .venv/bin/pip-audit && .venv/bin/pip-audit || echo "pip-audit not installed"

budget:
	python3 scripts/distil_budget_watchdog.py --once

clean:
	rm -rf .pytest_cache .ruff_cache __pycache__
