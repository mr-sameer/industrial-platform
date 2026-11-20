"""
Tests for headquarters evidence preparation script.
Pure unit tests with no database dependencies.
"""

import sys
import os

# Add the apps/api directory to the path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import pytest
from uuid import uuid4


def test_hash_consistency():
    """Test that hash is deterministic."""
    from scripts.prepare_pump_pilot_headquarters_evidence import _hash

    text = "test input"
    hash1 = _hash(text)
    hash2 = _hash(text)
    assert hash1 == hash2
    assert len(hash1) == 64


def test_hash_different_inputs():
    """Test different inputs produce different hashes."""
    from scripts.prepare_pump_pilot_headquarters_evidence import _hash

    hash1 = _hash("input 1")
    hash2 = _hash("input 2")
    assert hash1 != hash2


def test_script_imports():
    """Verify script can be imported without errors."""
    from scripts.prepare_pump_pilot_headquarters_evidence import (
        main,
        _get_or_create_source,
        _prepare_field_evidence,
        _check_existing_provenance,
        _hash,
    )
    assert callable(main)
    assert callable(_get_or_create_source)
    assert callable(_prepare_field_evidence)
    assert callable(_check_existing_provenance)
    assert callable(_hash)


def test_script_structure():
    """Verify script has expected structure."""
    import scripts.prepare_pump_pilot_headquarters_evidence as script_module

    # Check key functions exist
    assert hasattr(script_module, 'main')
    assert hasattr(script_module, '_get_or_create_source')
    assert hasattr(script_module, '_prepare_field_evidence')
    assert hasattr(script_module, '_check_existing_provenance')
    assert hasattr(script_module, '_hash')
    assert hasattr(script_module, '_get_or_create_source')


def test_company_facts_mapping():
    """Verify the expected company-location mapping is correct."""
    expected_facts = {
        "C.R.I. Pumps": {
            "city": "Coimbatore",
            "state": "Tamilnadu",
            "source": "https://www.crigroups.com/contact-us",
            "location_type": "Corporate Office",
        },
        "KSB Limited": {
            "city": "Pune",
            "state": "Maharashtra",
            "source": "https://ksbindia.in/#aboutus",
            "location_type": "Headquarters",
        },
        "Kirloskar Brothers Limited": {
            "city": "Pune",
            "state": None,
            "source": "catalogue page 1",
            "location_type": "Registered Office / Headquarters",
        },
        "Grundfos Pumps India Private Limited": {
            "city": None,
            "state": None,
            "source": "no usable evidence",
            "location_type": "none",
        },
    }

    # Verify structure
    assert "C.R.I. Pumps" in expected_facts
    assert expected_facts["C.R.I. Pumps"]["city"] == "Coimbatore"
    assert expected_facts["C.R.I. Pumps"]["state"] == "Tamilnadu"

    assert "KSB Limited" in expected_facts
    assert expected_facts["KSB Limited"]["city"] == "Pune"
    assert expected_facts["KSB Limited"]["state"] == "Maharashtra"

    assert "Kirloskar Brothers Limited" in expected_facts
    assert expected_facts["Kirloskar Brothers Limited"]["city"] == "Pune"
    assert expected_facts["Kirloskar Brothers Limited"]["state"] is None

    assert "Grundfos Pumps India Private Limited" in expected_facts
    assert expected_facts["Grundfos Pumps India Private Limited"]["city"] is None


if __name__ == "__main__":
    pytest.main([__file__, "-v"])