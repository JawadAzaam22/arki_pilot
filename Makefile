.PHONY: install web-install web-build api web test weather
install:
	python -m venv .venv && . .venv/bin/activate && pip install -r requirements/api.txt -r requirements/dev.txt
web-install:
	cd web && npm install
web-build:
	cd web && npm run build
weather:
	python -m ml.data_sources weather
api:
	uvicorn app.main:app --reload --port 8000
web:
	cd web && npm run dev
test:
	python -m pytest -q
