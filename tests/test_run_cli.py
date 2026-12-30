import json
from pathlib import Path
 
import pytest
 
from src import run
 
 
def write_mapping(name, version, status="approved", table="patient"):
    record = {"mapping_version": version, "status": status, "target_table": table}
    Path("mappings/" + name).write_text(json.dumps(record))
 
 
def fake_pipeline(status):
    return lambda source, file, mapping, source_system=None: {"status": status}
 
 
def test_latest_approved_mapping_picks_highest_approved_version(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("mappings").mkdir()
    write_mapping("src_a_p_v1.json", 1)
    write_mapping("src_a_p_v2.json", 2)
    write_mapping("src_a_p_v3.json", 3, status="proposed")
    write_mapping("src_a_o_v9.json", 9, table="clinical_observation")
    assert run.latest_approved_mapping("src_a", "patient").name == "src_a_p_v2.json"
 
 
def test_no_mapping_returns_none(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert run.latest_approved_mapping("src_a", "patient") is None
 
 
@pytest.mark.parametrize("status,code", [("loaded", 0), ("quarantined", 2),
                                         ("failed", 1), (None, 1), ("weird", 1)])
def test_exit_codes(tmp_path, monkeypatch, status, code):
    monkeypatch.chdir(tmp_path)
    Path("f.csv").write_text("a\n1\n")
    monkeypatch.setattr(run, "run_pipeline", fake_pipeline(status))
    with pytest.raises(SystemExit) as exc:
        run.main(["--source", "s", "--file", "f.csv", "--mapping", "m.json"])
    assert exc.value.code == code
 
 
def test_missing_file_stops_with_a_message(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as exc:
        run.main(["--source", "s", "--file", "nope.csv"])
    assert str(exc.value.code).startswith("file not found")
 
 
def test_missing_mapping_stops_with_a_message(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("f.csv").write_text("a\n1\n")
    with pytest.raises(SystemExit) as exc:
        run.main(["--source", "s", "--file", "f.csv"])
    assert str(exc.value.code).startswith("no approved mapping")
 
 
def test_missing_required_flag_also_exits_with_2():
    # known caveat: argparse uses 2, the same code as quarantined
    with pytest.raises(SystemExit) as exc:
        run.main(["--file", "f.csv"])
    assert exc.value.code == 2
