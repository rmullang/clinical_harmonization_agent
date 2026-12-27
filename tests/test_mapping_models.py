import pytest
from pydantic import ValidationError
from src.mapping_models import FieldMapping, MappingProposal, validate_proposal

PROFILE = {"columns": [
    {"name": "Id", "semantic_type": "identifier_candidate"},
    {"name": "BIRTHDATE", "semantic_type": "date"},
    {"name": "GENDER", "semantic_type": "categorical"},
    {"name": "SSN", "semantic_type": "text"},
]}

def fm(src, target, transform, conf=0.9):
    return FieldMapping(source_field=src, target_field=target, transform_name=transform, reasoning="test", confidence=conf)

def check(*mappings):
    return validate_proposal(MappingProposal(mappings=list(mappings)), PROFILE, "patient")
def test_valid_proposal_has_no_problems():
    problems, warnings, evidence = check(
        fm("Id", "patient.source_record_id", "copy"),
        fm("BIRTHDATE", "patient.birth_date", "parse_date"),
        fm("GENDER", "patient.gender", "normalize_gender"),
        fm("SSN", None, "skip"),
    )
    assert problems == []
    assert warnings == []
    assert evidence["BIRTHDATE"] == {
        "profile_semantic_type": "date",
        "transform_compatible": True,
    }
def test_unknown_target_is_rejected():
    problems, _, _ = check(fm("SSN", "patient.ssn", "copy"))
    assert any("unknown target" in p for p in problems)

def test_unknown_transform_is_rejected():
    problems, _, _ = check(fm("Id", "patient.source_record_id", "run_python"))
    assert any("not allowed" in p for p in problems)

def test_unknown_source_column_is_rejected():
    problems, _, _ = check(fm("DOB", "patient.birth_date", "parse_date"))
    assert any("not a column" in p for p in problems)

def test_transform_must_fit_profile_type():
    problems, _, _ = check(fm("GENDER", "patient.birth_date", "parse_date"))
    assert any("does not fit" in p for p in problems)
def test_same_target_twice_is_rejected():
    problems, _, _ = check(
        fm("Id", "patient.source_record_id", "copy"),
        fm("SSN", "patient.source_record_id", "copy"),
    )
    assert any("mapped twice" in p for p in problems)

def test_confidence_outside_range_is_rejected():
    problems, _, _ = check(fm("Id", "patient.source_record_id", "copy", conf=1.7))
    assert any("outside 0-1" in p for p in problems)

def test_missing_required_target_is_only_a_warning():
    problems, warnings, _ = check(fm("GENDER", "patient.gender", "normalize_gender"))
    assert problems == []
    assert any("required targets" in w for w in warnings)

def test_invalid_json_fails_safely():
    with pytest.raises(ValidationError):
        MappingProposal.model_validate_json("this is not json")