.PHONY: install test api demo sn-demo eval generate check-generated
install:
	pip install -r backend/requirements.txt
test:
	cd backend && python -m pytest -q
	node --test servicenow/tests/*.test.js
api:
	cd backend && uvicorn nexus.api:app --reload
demo:
	cd backend && python -m nexus.cli
sn-demo:
	cd backend && python -m nexus.sn_demo
eval:
	cd backend && python -m nexus.evaluate --md ../docs/EVALUATION.md
# Regenerate every generated file. export_parity needs: pip install playwright && playwright install chromium
generate:
	python tools/export_parity.py
	cp backend/tests/fixtures/state_day0.json backend/nexus/data/seed_state.json
	python tools/make_crafted_fixture.py
	python tools/make_servicenow_assets.py
	python tools/make_runbook.py
	python tools/make_sdk_app.py
	cd backend && python -m nexus.evaluate --md ../docs/EVALUATION.md
check-generated: generate
	git diff --exit-code
