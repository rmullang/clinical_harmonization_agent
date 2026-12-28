import datetime
import pandas as pd
import pytest
from src.transforms import transform_rows

def m(src, target, transform):
    return {"source_field": src, "target_field": target,
    "transform_name": transform, "reasoning": "", "confidence": 0.9}

def mapping(status="approved", extra=None):
    items = [
    m("subject_id", "patient.source_record_id", "to_string"),
    m("dob", "patient.birth_date", "parse_date"),
    m("sex", "patient.gender", "normalize_gender"),
    ]
    return {"status": status, "target_table": "patient",
    "mappings": items + (extra or [])}

def frame(**columns):
    base = {"subject_id": ["a1", "a2", "a3", "a4"],
    "dob": ["13/06/1984", "1990-01-02", "bad", ""],
    "sex": ["Male", "f", "X", None]}
    base.update(columns)
    return pd.DataFrame(base)

def test_dates_in_both_formats_and_bad_values():
    out, _ = transform_rows(frame(), mapping())
    dates = list(out["birth_date"])
    assert dates[0] == datetime.date(1984, 6, 13)
    assert dates[1] == datetime.date(1990, 1, 2)
    assert pd.isna(dates[2]) and pd.isna(dates[3])

def test_gender_variants_and_unknown_become_null():
    out, report = transform_rows(frame(), mapping())
    genders = list(out["gender"])
    assert genders[0] == "male" and genders[1] == "female"
    assert pd.isna(genders[2]) and pd.isna(genders[3])
    assert report["nulls_introduced"]["gender"] == 1

def test_blank_identifier_becomes_null():
    out, _ = transform_rows(frame(subject_id=["a1", " ", "a3", "a4"]), mapping())
    assert pd.isna(out["source_record_id"].iloc[1])

def test_unapproved_mapping_is_refused():
    with pytest.raises(ValueError, match="not approved"):
        transform_rows(frame(), mapping(status="proposed"))

def test_missing_source_column_is_reported():
    with pytest.raises(ValueError, match="missing from the file"):
        transform_rows(frame().drop(columns=["dob"]), mapping())

def test_unknown_transform_is_refused():
    bad = mapping(extra=[m("sex", "patient.gender", "run_python")])
    with pytest.raises(ValueError, match="not allowlisted"):
        transform_rows(frame(), bad)
def test_skipped_column_is_ignored():
    extra = [{"source_field": "ssn", "target_field": None,
    "transform_name": "skip", "reasoning": "", "confidence": 0.9}]
    out, report = transform_rows(frame(ssn=["1", "2", "3", "4"]), mapping(extra=extra))
    assert "ssn" not in out.columns
    assert report["unmapped_new_columns"] == []

def test_new_column_is_reported_not_loaded():
    out, report = transform_rows(frame(phone=["1", "2", "3", "4"]), mapping())
    assert report["unmapped_new_columns"] == ["phone"]
    assert "phone" not in out.columns

