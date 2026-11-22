"""Windows-only adaptation for a frozen unittest teardown; no core test edits."""
import gc
import sys
import pytest


@pytest.fixture(autouse=True)
def _windows_frozen_sqlite_teardown(request):
    # Closing over the test's temporary connection needs one collection before
    # TemporaryDirectory.cleanup() on Windows, where open SQLite files cannot be unlinked.
    if (sys.platform != 'win32'
            or request.node.name != 'test_structural_errors_fail_stage_and_prevent_phase11_append'):
        return
    case = request.instance
    if case is None or case.__class__.__name__ != 'Phase10SparkStructureV2Tests':
        return
    original = case.tearDown

    def _teardown_with_release():
        gc.collect()
        return original()

    case.tearDown = _teardown_with_release
