.PHONY: test lint test-python test-renderer fixture build demo clean

test: test-python test-renderer

lint:
	uv run --locked ruff check src scripts tests

test-python:
	uv run --locked pytest -q

test-renderer:
	cd renderer && node --test 'test/*.test.ts'

fixture:
	uv run --locked python tests/fixtures/build_render_fixture.py
	node renderer/scripts/validate-cli.ts tests/fixtures/render-fixture/video-manifest.json

build:
	uv build

# Optional: regenerate the demo assets from a local master.
# SOURCE may point outside the checkout; the raw master is never committed.
SOURCE ?= ../Auditreel.demo.MP4
demo:
	uv run --locked python scripts/build_demo_assets.py --source "$(SOURCE)" --out docs/assets

clean:
	rm -rf dist .pytest_cache .ruff_cache
