"""Portable read-only registry artifact paths; no runtime mutation."""
from pathlib import Path
import hashlib
import pytest
from esg_pipeline.control_read import Reader


def test_windows_relative_path_resolves_and_reads(tmp_path):
    rt = tmp_path / 'runtime' / 'runs' / 'run 1' / 'outputs'
    rt.mkdir(parents=True)
    content = b'{"ok":true}\n'
    (rt / 'artifact.json').write_bytes(content)
    rd = Reader(tmp_path)
    row = {'path': r'runs\run 1\outputs\artifact.json'}
    assert rd.path(row) == rt / 'artifact.json'
    assert hashlib.sha256(rd.path(row).read_bytes()).hexdigest() == hashlib.sha256(content).hexdigest()


def test_posix_relative_path_kept(tmp_path):
    f = tmp_path / 'runtime' / 'artifacts' / 'x.json'
    f.parent.mkdir(parents=True)
    f.write_text('{}', encoding='utf8')
    assert Reader(tmp_path).path({'path': 'artifacts/x.json'}) == f


@pytest.mark.parametrize('path', [
    r'..\outside.txt',
    r'runs\..\..\outside.txt',
    '../../escape.txt',
    r'C:\Other\registry\artifact.json',
    r'\\server\share\artifact.json',
    '/etc/passwd',
])
def test_path_traversal_or_foreign_absolute_rejected(tmp_path, path):
    (tmp_path / 'runtime').mkdir()
    with pytest.raises(ValueError, match=r'ARTIFACT_(?:OUTSIDE_RUNTIME|FOREIGN_ABSOLUTE_PATH)'):
        Reader(tmp_path).path({'path': path})


def test_symlink_escape_rejected(tmp_path):
    rt = tmp_path / 'runtime'
    rt.mkdir()
    outside = tmp_path / 'outside'
    outside.mkdir()
    (rt / 'redirect').symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match='ARTIFACT_OUTSIDE_RUNTIME'):
        Reader(tmp_path).path({'path': r'redirect\secret.txt'})
