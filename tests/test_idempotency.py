import json
from pathlib import Path
 
import pandas as pd
from sqlalchemy import create_engine, text
 
from src.loader import load_patient_source
 
SCHEMA = ("CREATE TABLE patient (patient_id INTEGER PRIMARY KEY AUTOINCREMENT, "
          "birth_date DATE, gender TEXT, source_system TEXT NOT NULL, "
          "source_record_id TEXT NOT NULL, UNIQUE (source_system, source_record_id))")
 
 
def fm(src, target, transform):
    return {"source_field": src, "target_field": target, "transform_name": transform,
            "reasoning": "", "confidence": 0.9}
 
 
def setup(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    url = "sqlite:///" + str(tmp_path / "t.db")
    monkeypatch.setenv("DATABASE_URL", url)
    with create_engine(url).begin() as conn:
        conn.execute(text(SCHEMA))
    pd.DataFrame({"id": ["a", "b", "c", "d", ""],
                  "dob": ["1990-01-02", "3/4/1985", "bad", "1970-12-31", "2000-01-01"],
                  "sex": ["M", "F", "M", "X", "F"]}).to_csv("p.csv", index=False)
    mapping = {"status": "approved", "target_table": "patient", "mapping_version": 1,
               "mappings": [fm("id", "patient.source_record_id", "to_string"),
                            fm("dob", "patient.birth_date", "parse_date"),
                            fm("sex", "patient.gender", "normalize_gender")]}
    Path("m.json").write_text(json.dumps(mapping))
 
 
def test_first_load_counts_and_second_load_adds_nothing(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)
    first = load_patient_source("p.csv", "m.json", "src_a")
    assert first["input_rows"] == 5
    assert first["rejected_rows"] == 1
    assert first["newly_loaded"] == 4
    assert first["null_birth_dates"] == 1
    second = load_patient_source("p.csv", "m.json", "src_a")
    assert second["newly_loaded"] == 0
    assert second["total_for_source"] == 4
 
 
def test_same_identifiers_in_two_sources_stay_separate(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)
    load_patient_source("p.csv", "m.json", "src_a")
    other = load_patient_source("p.csv", "m.json", "src_b")
    assert other["newly_loaded"] == 4
