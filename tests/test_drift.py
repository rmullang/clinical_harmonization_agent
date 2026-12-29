import json
 
from src import drift
from src.drift import RenameVerdict, compare_profiles, decide, write_revision
 
 
def col(name, sem, examples, nulls=0.0, common=None):
    return {"name": name, "semantic_type": sem, "examples": examples,
            "null_ratio": nulls, "common_values": common or []}
 
 
def profile(*cols):
    return {"columns": list(cols), "schema_fingerprint": "fp", "file": "x.csv"}
 
 
MAPPING = {
    "source": "src_a", "target_table": "patient", "mapping_version": 1, "status": "approved",
    "mappings": [
        {"source_field": "id", "target_field": "patient.source_record_id", "transform_name": "to_string"},
        {"source_field": "dob", "target_field": "patient.birth_date", "transform_name": "parse_date"},
    ],
}
OLD = profile(col("id", "identifier_candidate", ["a1"]), col("dob", "date", ["1/2/1990"]))
yes = lambda payload: RenameVerdict(is_rename=True, confidence=0.9, reasoning="same content")
no = lambda payload: RenameVerdict(is_rename=False, confidence=0.9, reasoning="different")
 
 
def setup_function():
    drift.validate_revised = lambda revised, current: []
    drift.is_known_alias = lambda source, target, name: False
 
 
def test_compare_profiles_reports_rename():
    new = profile(col("id", "identifier_candidate", ["a1"]), col("date_of_birth", "date", ["1/2/1990"]))
    diff = compare_profiles(OLD, new)
    assert diff["removed"] == ["dob"] and diff["added"] == ["date_of_birth"]
 
 
def test_validated_rename_is_auto_applied():
    new = profile(col("id", "identifier_candidate", ["a1"]), col("date_of_birth", "date", ["3/4/1985"]))
    result = decide(OLD, new, MAPPING, ask=yes)
    assert result["decision"] == "auto_apply_after_validation"
    assert result["revised"]["mappings"][1]["source_field"] == "date_of_birth"
 
 
def test_model_cannot_override_failed_checks():
    new = profile(col("id", "identifier_candidate", ["a1"]), col("date_of_birth", "numeric", ["19000"]))
    assert decide(OLD, new, MAPPING, ask=yes)["decision"] == "quarantine"
 
 
def test_model_disagreement_blocks():
    new = profile(col("id", "identifier_candidate", ["a1"]), col("date_of_birth", "date", ["3/4/1985"]))
    assert decide(OLD, new, MAPPING, ask=no)["decision"] == "quarantine"
 
 
def test_missing_identifier_is_quarantined():
    new = profile(col("dob", "date", ["1/2/1990"]))
    result = decide(OLD, new, MAPPING, ask=yes)
    assert result["holds"][0]["code"] == "missing_identifier"
 
 
def test_unit_change_is_quarantined():
    old = profile(col("units", "unit_candidate", [], common=["kg"]))
    new = profile(col("units", "unit_candidate", [], common=["kg", "lb"]))
    mapping = {**MAPPING, "mappings": []}
    assert decide(old, new, mapping, ask=yes)["holds"][0]["code"] == "unit_change"
 
 
def test_old_mapping_is_never_modified(tmp_path):
    old_path = tmp_path / "src_a_patients_v1.json"
    old_path.write_text(json.dumps(MAPPING))
    before = old_path.read_bytes()
    revised = json.loads(json.dumps(MAPPING))
    new_path, version = write_revision(old_path, revised, "p.json", OLD)
    assert version == 2 and new_path.exists() and old_path.read_bytes() == before
