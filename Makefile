.PHONY: lint format test test-cov clean sync regen-md-example regen-examples check-examples-sync build publish publish-force version-sync check-version-sync hero mutation demo

sync:
	uv sync --extra dev

build:
	rm -rf dist/ && uv run python -m build

# Refuse to upload when the corresponding v* tag already exists on origin —
# .github/workflows/release.yml is the canonical publish path (trusted
# publishing via OIDC) and a local upload would race it and fail with a
# PyPI 400 "File already exists". Use 'make publish-force' to bypass when
# the workflow is unavailable (e.g., GitHub Actions outage, broken
# OIDC config, re-publishing after the workflow failed past the build job).
publish:
	@VER=$$(uv run python -c "import tomllib, pathlib; print(tomllib.loads(pathlib.Path('pyproject.toml').read_text())['project']['version'])"); \
	TAG="v$$VER"; \
	if git ls-remote --exit-code --tags origin "$$TAG" >/dev/null 2>&1; then \
		echo "ERROR: tag $$TAG already exists on origin."; \
		echo "       .github/workflows/release.yml handles PyPI publishing on tag push."; \
		echo "       Running 'twine upload' here would race the workflow and fail."; \
		echo ""; \
		echo "       If you genuinely need to bypass (workflow broken / re-publishing"; \
		echo "       after a build-job pass + publish-job fail), run:"; \
		echo "           make publish-force"; \
		echo ""; \
		echo "       See RELEASE.md for the canonical tag/push flow."; \
		exit 1; \
	fi; \
	$(MAKE) publish-force

publish-force: build
	uv run twine upload dist/*

version-sync:
	uv run scripts/sync_version.py

check-version-sync:
	uv run scripts/check_version_sync.py

regen-md-example:
	uv run research-buddy build src/research_buddy/starter.md --output starter-example/starter-md.html --no-versioning

regen-examples: regen-md-example

# CI gate: fails if the committed starter-example/*.html files have drifted
# from what `research-buddy build` produces. Run `make regen-examples` to fix.
check-examples-sync:
	uv run scripts/check_examples_sync.py

lint: check-version-sync
	uv run ruff check . && uv run ruff format --check . && uv run mypy . --explicit-package-bases

format:
	uv run ruff check --fix --unsafe-fixes . && uv run ruff format .

test:
	uv run pytest tests/ -v

# Gated run used by CI: enforces the coverage floor. Keep `make test` fast and
# ungated for local iteration.
test-cov:
	uv run pytest tests/ -v --cov --cov-report=term-missing --cov-fail-under=85

# Mutation testing (slow, ~6 min first run; cached after). Prints the results; the
# README badge is published weekly by .github/workflows/mutation.yml.
mutation:
	uv run --all-extras mutmut run --max-children 3
	uv run --all-extras mutmut export-cicd-stats
	@cat mutants/mutmut-cicd-stats.json

# Redraw the README banner, docs/hero.svg and docs/hero.png (needs Chromium).
hero:
	uv run python scripts/hero.py

clean:
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	rm -rf .mypy_cache .ruff_cache .pytest_cache dist/


# The README promo video, demo/demo.gif: demo/board.yaml rendered by reelspec
# (needs uv, Chromium and ffmpeg). REELSPEC picks the reelspec source.
REELSPEC ?= git+https://github.com/nuncaeslupus/reelspec@a74a63cf7fcfdcc63500828bf3b5fa7a0bd7b33a
demo:  ## render the README promo video, demo/demo.gif (needs uv, Chromium, ffmpeg)
	uvx --from $(REELSPEC) reelspec render demo/board.yaml --format gif -o demo/demo
