.PHONY: install test api demo sn-demo parity
install:
	pip install -r backend/requirements.txt
test:
	cd backend && python -m pytest -q
	node --test servicenow/tests/parity.test.js
api:
	cd backend && uvicorn nexus.api:app --reload
sn-demo:
	cd backend && python -m nexus.sn_demo
demo:
	cd backend && python -m nexus.cli
# Regenerate the shared fixtures from demo/index.html (needs: pip install playwright && playwright install chromium)
parity:
	python tools/export_parity.py
