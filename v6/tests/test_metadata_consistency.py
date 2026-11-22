from __future__ import annotations

import json
import tomllib
import unittest
from pathlib import Path

import esg_pipeline


class MetadataConsistencyTests(unittest.TestCase):
    def test_phase11_package_metadata_is_consistent(self) -> None:
        v6 = Path(__file__).resolve().parents[1]
        root = v6.parent
        pyproject = tomllib.loads((v6 / "pyproject.toml").read_text(encoding="utf-8"))
        package_index = json.loads((root / "PACKAGE_FILE_INDEX.json").read_text(encoding="utf-8"))
        self.assertEqual(pyproject["project"]["version"], "0.11.0")
        self.assertEqual(esg_pipeline.__version__, "0.11.0")
        self.assertEqual(package_index["package_version"], "0.11.0")
        self.assertIn("Phase11", (v6 / "README.md").read_text(encoding="utf-8").splitlines()[0])
        self.assertIn("Phase 11", (root / "README.md").read_text(encoding="utf-8").splitlines()[0])
        changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertLess(changelog.index("Phase 11 v0.11.0"), changelog.index("Phase 10 v0.10.0"))


if __name__ == "__main__":
    unittest.main()
