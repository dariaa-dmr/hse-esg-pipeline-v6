"""Setup should never install dependencies from an incomplete gated source draft."""
import importlib.util
import json
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('source_guard_start', ROOT / 'scripts/start.py')
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)


def fixture_full(tmp_path):
    required = [
        'app/frontend/index.html', 'app/frontend/vite.config.ts',
        'v6/WIN_HOTFIX02_ENCODING_DELTA.json', 'v6/database/registry.sql',
        'requirements.lock.txt', 'app/frontend/src/main.tsx',
    ]
    for name in required:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('mock for source presence only', encoding='utf8')
    archive = tmp_path / 'data/immutable/checkpoints/signed-baseline.zip'
    archive.parent.mkdir(parents=True, exist_ok=True)
    archive.write_bytes(b'fixture archive marker only')
    (tmp_path / 'CURRENT_BASELINE.json').write_text(
        json.dumps({'baseline_package': 'signed-baseline.zip'}), encoding='utf8'
    )
    return tmp_path


def test_reconstructed_complete_release_allows_source_preflight():
    # Previous RC source-only test expected incompleteness, no longer true
    # after restoring the genuine HOTFIX03 frontend and baseline.
    launcher.validate_bootstrap_sources(ROOT)


def test_incomplete_source_still_fails_before_setup(tmp_path):
    fixture_full(tmp_path)
    (tmp_path / 'app/frontend/index.html').unlink()
    (tmp_path / 'CURRENT_BASELINE.json').unlink()
    (tmp_path / 'app/frontend/src/main.tsx').unlink()
    with pytest.raises(RuntimeError, match='SOURCE_PACKAGE_INCOMPLETE') as e:
        launcher.validate_bootstrap_sources(tmp_path)
    msg=str(e.value)
    assert 'app/frontend/index.html' in msg
    assert 'CURRENT_BASELINE.json' in msg
    assert 'app/frontend/src' in msg


def test_complete_presence_allows_next_existing_baseline_gate(tmp_path):
    launcher.validate_bootstrap_sources(fixture_full(tmp_path))


def test_missing_baseline_archive_blocks(tmp_path):
    fixture_full(tmp_path)
    (tmp_path / 'data/immutable/checkpoints/signed-baseline.zip').unlink()
    with pytest.raises(RuntimeError,match='signed-baseline.zip'):
        launcher.validate_bootstrap_sources(tmp_path)


def test_source_without_frontend_entry_blocks(tmp_path):
    fixture_full(tmp_path)
    (tmp_path / 'app/frontend/src/main.tsx').unlink()
    with pytest.raises(RuntimeError,match='app/frontend/src'):
        launcher.validate_bootstrap_sources(tmp_path)


def test_invalid_baseline_name_fails_closed(tmp_path):
    fixture_full(tmp_path)
    (tmp_path / 'CURRENT_BASELINE.json').write_text(
        json.dumps({'baseline_package': '../forged.zip'}), encoding='utf8'
    )
    with pytest.raises(RuntimeError,match='SOURCE_PACKAGE_BASELINE_INVALID'):
        launcher.validate_bootstrap_sources(tmp_path)


def test_malformed_baseline_json_fails_closed(tmp_path):
    fixture_full(tmp_path)
    (tmp_path / 'CURRENT_BASELINE.json').write_text('{invalid',encoding='utf8')
    with pytest.raises(RuntimeError,match='SOURCE_PACKAGE_BASELINE_INVALID'):
        launcher.validate_bootstrap_sources(tmp_path)


def test_windows_separator_traversal_rejected_even_on_linux(tmp_path):
    fixture_full(tmp_path)
    (tmp_path / 'CURRENT_BASELINE.json').write_text(
        json.dumps({'baseline_package': r'..\other.zip'}), encoding='utf8'
    )
    with pytest.raises(RuntimeError, match='SOURCE_PACKAGE_BASELINE_INVALID'):
        launcher.validate_bootstrap_sources(tmp_path)
