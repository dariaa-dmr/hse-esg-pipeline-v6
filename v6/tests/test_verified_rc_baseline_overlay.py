"""Integration gate: preserve immutable baseline while accepting exactly pinned source deltas."""
from pathlib import Path
from unittest.mock import patch
import pytest
from esg_pipeline import productization
ROOT=Path(__file__).resolve().parents[2]

def test_original_signed_baseline_still_verified_with_explicit_pins():
    assert productization.verify_baseline(ROOT)["status"] == "PASS"

def test_exact_overlay_file_tamper_is_rejected():
    real = productization.file_sha256
    def modified(path):
        if str(path).endswith("v6/src/esg_pipeline/dadata_evidence.py"):
            return "0" * 64
        return real(path)
    with patch.object(productization,"file_sha256",side_effect=modified):
        with pytest.raises(ValueError,match="FROZEN_CORE_CHANGED:v6/src/esg_pipeline/dadata_evidence.py"):
            productization.verify_baseline(ROOT)

def test_baseline_policy_tamper_is_rejected():
    real = productization.file_sha256
    def modified(path):
        if str(path).endswith("v6/policies/structural_policy_v1.json"):
            return "0" * 64
        return real(path)
    with patch.object(productization,"file_sha256",side_effect=modified):
        with pytest.raises(ValueError,match="FROZEN_CORE_CHANGED:v6/policies/structural_policy_v1.json"):
            productization.verify_baseline(ROOT)
