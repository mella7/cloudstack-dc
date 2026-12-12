.PHONY: install dev-api dev-web worker test test-backend test-frontend lint e2e validate-hcl screenshots clean

install:
	cd backend && pip install -r requirements-dev.txt
	cd frontend && npm install

dev-api:
	cd backend && uvicorn app.main:app --reload --port 8000

dev-web:
	cd frontend && npm run dev

# Only needed with WORKER_ENABLED=false on the API.
worker:
	cd backend && python -m app.worker

test: test-backend test-frontend

test-backend:
	cd backend && python -m pytest -q

test-frontend:
	cd frontend && npm test

lint:
	cd backend && ruff check .
	cd frontend && npm run typecheck

# Needs `make dev-api` running in another shell.
e2e:
	python scripts/e2e.py

# Re-renders docs/img and demo.gif from the running UI. Needs dev-api on an
# empty portal (make clean first), dev-web, and `pip install playwright pillow`.
# BROWSER=/usr/bin/brave-browser uses an installed Chromium-based browser.
screenshots:
	python scripts/screenshots.py $(if $(BROWSER),--browser $(BROWSER))

# Renders every starter template and checks it against the real provider
# schema. Needs terraform (or tofu) and access to the provider registry.
validate-hcl:
	python scripts/render_samples.py build/samples
	for d in build/samples/*/; do (cd $$d && terraform init -backend=false -input=false >/dev/null && terraform validate) || exit 1; done

# Wipes the portal's own state only. It does not touch CloudStack: destroy
# projects from the UI first, or their machines are orphaned.
clean:
	rm -f backend/portal.db backend/portal.db-wal backend/portal.db-shm
	rm -rf backend/workspaces build
