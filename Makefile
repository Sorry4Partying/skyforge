.PHONY: install lint typecheck test demo docs web preview serve docker check clean

PY ?= python

install:          ## editable install with all extras
	$(PY) -m pip install -e ".[dev]"

lint:             ## ruff lint + format check
	ruff check .
	ruff format --check .

typecheck:        ## mypy (strict) on the package
	mypy

test:             ## unit tests (MILP invariants, scenarios, explainer, dashboard export)
	pytest

demo:             ## schedule -> fleet assignment -> what-ifs -> explanations (offline unless XAI_API_KEY is set)
	skyforge demo

docs: web preview ## regenerate static charts, dashboard data, screenshot and preview GIF/MP4
	skyforge report --out docs/img

web:              ## solve every scenario and write docs/data/skyforge.json for the animated dashboard
	skyforge export-web --out docs/data/skyforge.json

preview:          ## screenshot + animated preview of the dashboard (needs playwright, Chrome, ffmpeg)
	$(PY) scripts/capture.py --site docs --screenshot docs/img/dashboard.png --wait 3 --query "?t=1300&scenario=hub-gates%3D7"
	$(PY) scripts/capture.py --site docs --gif docs/img/dashboard.gif --mp4 docs/img/dashboard.mp4 \
	  --query "?demo=tour&interval=3500&t=1230" --seconds 14 --gif-crop-height 1010 --gif-fps 8 --gif-width 820

serve:            ## serve the dashboard locally at http://localhost:8000
	$(PY) -m http.server 8000 --directory docs

docker:           ## build and run the container demo
	docker build -t skyforge .
	docker run --rm -e XAI_API_KEY skyforge demo

check: lint typecheck test demo   ## everything CI runs

clean:
	rm -rf .pytest_cache .ruff_cache .mypy_cache
