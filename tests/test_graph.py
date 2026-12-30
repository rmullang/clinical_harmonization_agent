import json
from pathlib import Path
 
import pandas as pd
 
from src import graph as g
from src.drift import RenameVerdict
from src.profiler import profile_csv
 
YES = lambda payload: RenameVerdict(is_rename=True, confidence=0.9, reasoning="same content")
NO = lambda payload: RenameVerdict(is_rename=False, confidence=0.9, reasoning="different")
 
 
def make_world(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("mappings/profiles").mkdir(parents=True)
    Path("data").mkdir()
    base = pd.DataFrame({"id": ["p" + str(i) for i in range(25)],
                         "dob": ["1990-01-" + str(i + 1).zfill(2) for i in range(25)],
                         "sex": ["M", "F"] * 12 + ["M"]})
    base.to_csv("data/base.csv", index=False)
    profile = profile_csv("data/base.csv", "src_a")
    Path("mappings/profiles/src_a_base.json").write_text(json.dumps(profile))
    def fm(src, target, transform):
        return {"source_field": src, "target_field": target, "transform_name": transform,
                "reasoning": "", "confidence": 0.9}
    mapping = {"source": "src_a", "file": "base.csv", "target_table": "patient",
               "mapping_version": 1, "status": "approved",
               "profile_path": "mappings/profiles/src_a_base.json",
               "profile_fingerprint": profile["schema_fingerprint"],
               "mappings": [fm("id", "patient.source_record_id", "to_string"),
                            fm("dob", "patient.birth_date", "parse_date"),
                            fm("sex", "patient.gender", "normalize_gender")]}
    Path("mappings/src_a_base_v1.json").write_text(json.dumps(mapping))
    return base
 
 
def run(path, ask=YES):
    calls = []
    def loader(csv, mapping, system):
        calls.append(mapping)
        return {"newly_loaded": 25}
    state = g.run_pipeline("src_a", path, "mappings/src_a_base_v1.json", ask=ask, loader=loader)
    return state, calls
 
 
def test_no_change_goes_straight_to_load(tmp_path, monkeypatch):
    make_world(tmp_path, monkeypatch)
    state, calls = run("data/base.csv")
    assert state["status"] == "loaded"
    assert calls == ["mappings/src_a_base_v1.json"]
 
 
def test_validated_rename_creates_version_2_and_loads(tmp_path, monkeypatch):
    base = make_world(tmp_path, monkeypatch)
    base.rename(columns={"dob": "date_of_birth"}).to_csv("data/v2.csv", index=False)
    before = Path("mappings/src_a_base_v1.json").read_bytes()
    state, calls = run("data/v2.csv")
    assert state["status"] == "loaded"
    assert calls[0].endswith("src_a_base_v2.json")
    assert Path("mappings/src_a_base_v1.json").read_bytes() == before
 
 
def test_model_disagreement_is_quarantined(tmp_path, monkeypatch):
    base = make_world(tmp_path, monkeypatch)
    base.rename(columns={"dob": "date_of_birth"}).to_csv("data/v2.csv", index=False)
    state, calls = run("data/v2.csv", ask=NO)
    assert state["status"] == "quarantined" and calls == []
 
 
def test_missing_identifier_is_quarantined(tmp_path, monkeypatch):
    base = make_world(tmp_path, monkeypatch)
    base.drop(columns=["id"]).to_csv("data/noid.csv", index=False)
    state, calls = run("data/noid.csv")
    assert state["status"] == "quarantined" and calls == []
    assert list(Path("data/processed/quarantine").glob("*_report.txt"))
 
 
def test_unapproved_mapping_stops_the_run(tmp_path, monkeypatch):
    make_world(tmp_path, monkeypatch)
    path = Path("mappings/src_a_base_v1.json")
    record = json.loads(path.read_text())
    record["status"] = "proposed"
    path.write_text(json.dumps(record))
    state, calls = run("data/base.csv")
    assert state["status"] == "failed" and calls == []
