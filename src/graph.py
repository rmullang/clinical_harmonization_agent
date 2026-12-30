import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import TypedDict
 
import pandas as pd
from langgraph.graph import END, START, StateGraph
 
from src.drift import (ask_gemini_rename, decide, format_report, log_event,
                       quarantine as quarantine_file, remember_alias, write_revision)
from src.loader import load_patient_source
from src.profiler import profile_csv
from src.transforms import transform_rows
 
RUN_LOG = Path("mappings/audit/run_log.jsonl")
MAX_BAD_DATE_SHARE = 0.2
 
 
class HarmonizationState(TypedDict, total=False):
    run_id: str
    source: str
    source_system: str
    file_path: str
    mapping_path: str
    active_mapping_path: str
    mapping: dict
    profile: dict
    profile_path: str
    previous_profile: dict
    drift: dict
    decision: str
    validation: dict
    errors: list
    review_path: str
    load_result: dict
    status: str
    log: list
 
 
def note(state, node, message):
    print("[" + state["run_id"] + "] " + node + ": " + message)
    return state.get("log", []) + [{"node": node, "message": message}]
 
 
def fail(state, node, message):
    return {"errors": state.get("errors", []) + [message],
            "log": note(state, node, "FAILED " + message)}

def build_graph(ask=ask_gemini_rename, loader=load_patient_source):
 
    def profile_file(state):
        profile = profile_csv(state["file_path"], state["source"])
        out = Path("mappings/profiles") / (state["source"] + "_" + Path(state["file_path"]).stem + ".json")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(profile, indent=2, default=str), encoding="utf-8")
        message = str(len(profile["columns"])) + " columns, fingerprint " + profile["schema_fingerprint"][:19]
        return {"profile": profile, "profile_path": str(out), "log": note(state, "profile_file", message)}
 
    def retrieve_mapping(state):
        path = Path(state["mapping_path"])
        if not path.exists():
            return fail(state, "retrieve_mapping", str(path) + " not found; run the Day 3 propose and approve steps first")
        mapping = json.loads(path.read_text(encoding="utf-8"))
        if mapping.get("status") != "approved":
            return fail(state, "retrieve_mapping", path.name + " is not approved")
        previous_path = Path(mapping["profile_path"])
        if not previous_path.exists():
            return fail(state, "retrieve_mapping", "profile " + str(previous_path) + " not found")
        previous = json.loads(previous_path.read_text(encoding="utf-8"))
        message = "using " + path.name + " version " + str(mapping["mapping_version"])
        return {"mapping": mapping, "active_mapping_path": path.as_posix(),
                "previous_profile": previous, "log": note(state, "retrieve_mapping", message)}

    def detect_drift(state):
        result = decide(state["previous_profile"], state["profile"], state["mapping"], ask=ask)
        message = "decision=" + result["decision"] + " added=" + str(result["diff"]["added"]) + " removed=" + str(result["diff"]["removed"])
        return {"drift": result, "decision": result["decision"], "log": note(state, "detect_drift", message)}
 
    def apply_revision(state):
        result = state["drift"]
        new_path, version = write_revision(state["active_mapping_path"], result["revised"],
                                           state["profile_path"], state["profile"])
        for r in result["accepted"]:
            remember_alias(state["mapping"]["source"], r["target"], r["added"])
        log_event({"run_id": state["run_id"], "source": state["source"], "file": state["file_path"],
                   "change_type": "probable_rename", "removed": result["diff"]["removed"],
                   "added": result["diff"]["added"], "target": result["accepted"][0]["target"],
                   "decision": result["decision"], "mapping_version": version,
                   "new_mapping": str(new_path)})
        mapping = json.loads(new_path.read_text(encoding="utf-8"))
        return {"mapping": mapping, "active_mapping_path": new_path.as_posix(),
                "log": note(state, "apply_revision", "created " + new_path.name)}
 
    def quarantine_review(state):
        drift = state.get("drift")
        if drift and drift["holds"]:
            report = format_report(state["file_path"], state["active_mapping_path"], drift)
        else:
            lines = ["RUN REVIEW REPORT", "File: " + state["file_path"], "Mapping: " + state["active_mapping_path"], ""]
            lines += ["- " + e for e in state.get("errors", [])]
            report = "\n".join(lines)
        report_path = quarantine_file(state["file_path"], report)
        log_event({"run_id": state["run_id"], "source": state["source"], "file": state["file_path"],
                   "change_type": "quarantine", "decision": "quarantine", "report": str(report_path)})
        print(report)
        return {"review_path": str(report_path), "status": "quarantined",
                "log": note(state, "quarantine_review", "report " + str(report_path))}

    def transform_validate(state):
        mapping = state["mapping"]
        df = pd.read_csv(state["file_path"], dtype=str)
        try:
            out, report = transform_rows(df, mapping)
        except ValueError as exc:
            return fail(state, "transform_validate", str(exc))
        errors = []
        if len(df) == 0:
            errors.append("the file has no rows")
        if "source_record_id" not in out.columns:
            errors.append("the mapping has no source_record_id target")
        bad_dates = report["nulls_introduced"].get("birth_date", 0)
        if len(df) and bad_dates / len(df) > MAX_BAD_DATE_SHARE:
            errors.append(str(bad_dates) + " of " + str(len(df)) + " birth dates could not be parsed")
        missing_ids = int(out["source_record_id"].isna().sum()) if "source_record_id" in out.columns else len(df)
        if missing_ids:
            errors.append(str(missing_ids) + " rows have no source identifier")
        validation = {"input_rows": len(df), "rows_missing_identifier": missing_ids,
                      "nulls_introduced": report["nulls_introduced"],
                      "new_unmapped_columns": report["unmapped_new_columns"]}
        update = {"validation": validation, "log": note(state, "transform_validate", json.dumps(validation))}
        if errors:
            update["errors"] = state.get("errors", []) + errors
        return update
 
    def load(state):
        if state["mapping"]["target_table"] != "patient":
            return fail(state, "load", "this loader handles the patient table only")
        try:
            result = loader(state["file_path"], state["active_mapping_path"], state["source_system"])
        except Exception as exc:
            return {**fail(state, "load", type(exc).__name__ + ": " + str(exc)), "status": "failed"}
        return {"load_result": result, "status": "loaded",
                "log": note(state, "load", "newly_loaded=" + str(result.get("newly_loaded")))}
 
    def finish(state):
        status = state.get("status") or "failed"
        mapping = state.get("mapping", {})
        print("=== Run " + state["run_id"] + " finished: " + status.upper() + " ===")
        print("mapping version: " + str(mapping.get("mapping_version")))
        print("input rows: " + str(state.get("validation", {}).get("input_rows")))
        print("load result: " + str(state.get("load_result")))
        for e in state.get("errors", []):
            print("error: " + e)
        RUN_LOG.parent.mkdir(parents=True, exist_ok=True)
        entry = {"timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 "run_id": state["run_id"], "source": state["source"], "file": state["file_path"],
                 "status": status, "mapping": state.get("active_mapping_path"),
                 "errors": state.get("errors", []), "steps": [s["node"] for s in state.get("log", [])]}
        with RUN_LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
        return {"status": status}

    def route_mapping(state):
        return "finish" if state.get("errors") else "continue"
 
    def route_drift(state):
        if state["decision"] == "quarantine":
            return "quarantine"
        if state["decision"] == "no_change":
            return "check_rows"
        return "repair"
 
    def route_rows(state):
        return "quarantine" if state.get("errors") else "load"

    graph = StateGraph(HarmonizationState)
    graph.add_node("profile_file", profile_file)
    graph.add_node("retrieve_mapping", retrieve_mapping)
    graph.add_node("detect_drift", detect_drift)
    graph.add_node("apply_revision", apply_revision)
    graph.add_node("transform_validate", transform_validate)
    graph.add_node("load", load)
    graph.add_node("quarantine_review", quarantine_review)
    graph.add_node("finish", finish)
 
    graph.add_edge(START, "profile_file")
    graph.add_edge("profile_file", "retrieve_mapping")
    graph.add_conditional_edges("retrieve_mapping", route_mapping,
                                {"continue": "detect_drift", "finish": "finish"})
    graph.add_conditional_edges("detect_drift", route_drift,
                                {"repair": "apply_revision", "check_rows": "transform_validate",
                                 "quarantine": "quarantine_review"})
    graph.add_edge("apply_revision", "transform_validate")
    graph.add_conditional_edges("transform_validate", route_rows,
                                {"load": "load", "quarantine": "quarantine_review"})
    graph.add_edge("load", "finish")
    graph.add_edge("quarantine_review", "finish")
    graph.add_edge("finish", END)
    return graph.compile()
 
 
def run_pipeline(source, file_path, mapping_path, source_system=None,
                 ask=ask_gemini_rename, loader=load_patient_source):
    app = build_graph(ask=ask, loader=loader)
    start = {"run_id": uuid.uuid4().hex[:8], "source": source,
             "source_system": source_system or source, "file_path": str(file_path),
             "mapping_path": str(mapping_path), "errors": [], "log": []}
    return app.invoke(start)
