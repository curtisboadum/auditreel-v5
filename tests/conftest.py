# @status: green, shared pytest fixtures
# @issues: none
# @todo: none

"""Shared test fixtures."""

import json
import os
import sqlite3
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS leads (
    entity_id TEXT PRIMARY KEY,
    phone TEXT,
    license_number TEXT,
    trade TEXT,
    website_status TEXT,
    suppressed INTEGER NOT NULL DEFAULT 0,
    notion_page_id TEXT,
    data TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
"""


def insert_lead(conn, entity_id, data):
    """Insert a lead row shaped like contractor-leads' store."""
    now = time.time()
    conn.execute(
        "INSERT INTO leads (entity_id, phone, license_number, trade, website_status,"
        " suppressed, data, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (
            entity_id,
            data.get("phone"),
            data.get("license_number"),
            data.get("trade"),
            data.get("website_status"),
            1 if data.get("suppressed") else 0,
            json.dumps(data),
            now,
            now,
        ),
    )
    conn.commit()


def pytest_collection_modifyitems(config, items):
    """Browser/render smoke tests are opt-in.

    They need a real Chrome or Chromium install and a screen-recording permission;
    a default `pytest` run should prove the deterministic pipeline, not fail because
    the machine running it is not the capture machine.
    """
    if os.environ.get("AUDITREEL_SMOKE") == "1":
        return
    skip = pytest.mark.skip(reason="smoke test; set AUDITREEL_SMOKE=1 to run")
    for item in items:
        if "smoke" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def leads_db(tmp_path):
    """A temp leads.db with a schema matching the real store, seeded by the caller."""
    path = tmp_path / "leads.db"
    conn = sqlite3.connect(str(path))
    conn.executescript(_SCHEMA)

    def _seed(*records):
        for rec in records:
            insert_lead(conn, rec["entity_id"], rec)
        conn.commit()

    yield path, _seed
    conn.close()
