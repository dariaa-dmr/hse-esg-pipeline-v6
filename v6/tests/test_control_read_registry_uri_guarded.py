"""Regression: SQLite read-only registry URI is robust to Windows-safe path characters."""
import sqlite3
from pathlib import Path

import pytest

from esg_pipeline.control_read import Reader


@pytest.mark.parametrize('directory', ['V6 #46', 'V6 50% ready', 'Компания #1', 'V6 with spaces'])
def test_registry_uri_escapes_filesystem_special_characters(tmp_path, directory):
    ws = tmp_path / directory
    rt = ws / 'runtime'
    rt.mkdir(parents=True)
    with sqlite3.connect(rt / 'pipeline_registry.sqlite') as db:
        db.execute('CREATE TABLE pipeline_runs(run_id TEXT, created_at TEXT)')
        db.execute("INSERT INTO pipeline_runs VALUES ('RUN_TEST','2026-11-21')")
    rows = Reader(ws).runs()
    assert len(rows) == 1
    assert rows[0]['run_id'] == 'RUN_TEST'
    assert not (rt / 'pipeline_registry.sqlite?mode=ro').exists()


def test_registry_uri_rejects_writes(tmp_path):
    rt = tmp_path / 'V6 #46' / 'runtime'
    rt.mkdir(parents=True)
    with sqlite3.connect(rt / 'pipeline_registry.sqlite') as db:
        db.execute('CREATE TABLE pipeline_runs(run_id TEXT, created_at TEXT)')
    rd = Reader(rt.parent)
    with pytest.raises(sqlite3.OperationalError, match='readonly|read.only|attempt to write'):
        rd.query('INSERT INTO pipeline_runs(run_id,created_at) VALUES (?,?)', ('X','now'))
    with sqlite3.connect(rt / 'pipeline_registry.sqlite') as db:
        assert db.execute('SELECT COUNT(*) FROM pipeline_runs').fetchone()[0] == 0


def test_registry_uri_does_not_create_missing_database(tmp_path):
    ws = tmp_path / 'Missing #46'
    with pytest.raises(sqlite3.OperationalError):
        Reader(ws).runs()
    assert not (ws / 'runtime' / 'pipeline_registry.sqlite').exists()


@pytest.mark.skipif(__import__('os').name == 'nt', reason='? invalid in Windows directory names')
def test_linux_question_mark_path(tmp_path):
    ws = tmp_path / 'trial?version=2'
    rt = ws / 'runtime'
    rt.mkdir(parents=True)
    with sqlite3.connect(rt / 'pipeline_registry.sqlite') as db:
        db.execute('CREATE TABLE pipeline_runs(run_id TEXT, created_at TEXT)')
    assert Reader(ws).runs() == []
