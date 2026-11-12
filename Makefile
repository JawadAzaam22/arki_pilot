.PHONY: install seed api ui test demo
install:
	python -m venv .venv && . .venv/bin/activate && pip install -r requirements/api.txt -r requirements/ui.txt -r requirements/dev.txt
seed:
	python -m scripts.seed_demo --reset
api:
	uvicorn app.main:app --reload --port 8000
ui:
	streamlit run frontend/app.py
test:
	python -m pytest -q
