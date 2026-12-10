# Makefile - Kurzbefehle (POSIX; unter Windows via git-bash/`make`).
# Interpreter festnageln: PY zeigt auf einen Python-3.12-Interpreter mit den
# Requirements. Auf diesem Rechner: local-rag-rbac/.venv.
PY ?= python

.PHONY: install test eval sim docs pmm audit gate demo

install:
	$(PY) -m pip install -r requirements-dev.txt

test:
	$(PY) -m pytest -q

eval:
	$(PY) evals/run_eval.py

sim:
	$(PY) incidents/simulations/sim_001_drift_incident/run_simulation.py

docs:
	$(PY) compliance/docs_gen/build_tech_doc.py

pmm:
	$(PY) cli.py pmm report

audit:
	$(PY) cli.py audit verify

gate:
	$(PY) cli.py monitor run && $(PY) cli.py gate check

demo: test eval sim docs
	@echo "DEMO OK"