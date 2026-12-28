import pandas as pd
from src.profiler import profile_csv

def write_csv(tmp_path, data, name="t.csv"):
    path = tmp_path / name
    pd.DataFrame(data).to_csv(path, index=False)
    return path

def test_date_column_is_date(tmp_path):
    path = write_csv(tmp_path, {"BIRTHDATE": ["1984-06-13", "1990-01-02", "2001-12-31"]})
    col = profile_csv(path, "test")["columns"][0]
    assert col["semantic_type"] == "date"
    assert col["min"] == "1984-06-13T00:00:00+00:00"

def test_empty_column_does_not_crash(tmp_path):
    path = write_csv(tmp_path, {"A": [None, None, None], "B": [1, 2, 3]})
    cols = {c["name"]: c for c in profile_csv(path, "test")["columns"]}
    assert cols["A"]["semantic_type"] == "empty"
    assert cols["A"]["null_ratio"] == 1.0
    assert cols["A"]["uncertain"] is True

def test_fingerprint_ignores_order_and_case(tmp_path):
    a = write_csv(tmp_path, {"Id": ["x1", "x2"], "Name": ["a", "b"]}, "a.csv")
    b = write_csv(tmp_path, {"name": ["a", "b"], "ID": ["x1", "x2"]}, "b.csv")
    assert profile_csv(a, "s")["schema_fingerprint"] == profile_csv(b, "s")["schema_fingerprint"]

def test_fingerprint_changes_on_rename(tmp_path):
    a = write_csv(tmp_path, {"dob": ["1984-06-13", "1990-01-02"]}, "a.csv")
    b = write_csv(tmp_path, {"date_of_birth": ["1984-06-13", "1990-01-02"]}, "b.csv")
    assert profile_csv(a, "s")["schema_fingerprint"] != profile_csv(b, "s")["schema_fingerprint"]

def test_mixed_values_are_flagged_uncertain(tmp_path):
    values = ["120", "80", "Positive", "36.6", "Negative", "7"]
    col = profile_csv(write_csv(tmp_path, {"VALUE": values}), "test")["columns"][0]
    assert col["semantic_type"] == "mixed_numeric_text"
    assert col["uncertain"] is True

def test_day_first_dates_are_dates(tmp_path):
    path = write_csv(tmp_path, {"DOB": ["13/06/1984", "25/12/1990", "02/01/2001"]})
    assert profile_csv(path, "test")["columns"][0]["semantic_type"] == "date"
