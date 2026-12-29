"""Schema drift detection and safe remapping."""
import copy
import json
import os
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
 
from dotenv import load_dotenv
from pydantic import BaseModel
 
from src.mapping_models import FieldMapping, MappingProposal, validate_proposal
from src.profiler import profile_csv
 
load_dotenv()
 
ALIAS_PATH = Path("mappings/aliases.json")
AUDIT_PATH = Path("mappings/audit/drift_log.jsonl")
QUARANTINE_DIR = Path("data/processed/quarantine")
IDENTIFIER_TARGETS = {"patient.source_record_id"}
 
 
def compare_profiles(previous, current):
    prev = {c["name"]: c for c in previous["columns"]}
    curr = {c["name"]: c for c in current["columns"]}
    common = sorted(set(prev) & set(curr))
    type_changed = [
        {"name": n, "from": prev[n]["semantic_type"], "to": curr[n]["semantic_type"]}
        for n in common
        if prev[n]["semantic_type"] != curr[n]["semantic_type"]
    ]
    changed_names = {t["name"] for t in type_changed}
    return {
        "added": sorted(set(curr) - set(prev)),
        "removed": sorted(set(prev) - set(curr)),
        "type_changed": type_changed,
        "unchanged": [n for n in common if n not in changed_names],
    }
 
 
def values_of(col):
    cv = col.get("common_values") or []
    items = cv.keys() if isinstance(cv, dict) else cv
    out = set()
    for item in items:
        out.add(str(item.get("value")) if isinstance(item, dict) else str(item))
    return out
 
 
def unit_changes(previous, current):
    prev = {c["name"]: c for c in previous["columns"]}
    curr = {c["name"]: c for c in current["columns"]}
    found = []
    for name in sorted(set(prev) & set(curr)):
        is_unit = "unit_candidate" in (prev[name]["semantic_type"], curr[name]["semantic_type"])
        if not is_unit:
            continue
        new_values = values_of(curr[name]) - values_of(prev[name])
        if new_values:
            found.append({"name": name, "new_values": sorted(new_values)})
    return found

def mapped_fields(mapping):
    return {
        m["source_field"]: m["target_field"]
        for m in mapping["mappings"]
        if m["transform_name"] != "skip"
    }
 
 
def rename_candidates(diff, previous, current, mapping):
    prev = {c["name"]: c for c in previous["columns"]}
    curr = {c["name"]: c for c in current["columns"]}
    targets = mapped_fields(mapping)
    pairs, ambiguous = [], []
    for old in diff["removed"]:
        if old not in targets or targets[old] in IDENTIFIER_TARGETS:
            continue
        options = [a for a in diff["added"] if curr[a]["semantic_type"] == prev[old]["semantic_type"]]
        if len(options) == 1:
            pairs.append({"removed": old, "added": options[0], "target": targets[old]})
        else:
            ambiguous.append({"removed": old, "candidates": options})
    # two removed fields pointing at one added field is a merge, not a rename
    for new in {p["added"] for p in pairs}:
        group = [p for p in pairs if p["added"] == new]
        if len(group) > 1:
            for p in group:
                pairs.remove(p)
                ambiguous.append({"removed": p["removed"], "candidates": [new]})
    return pairs, ambiguous
 
 
def load_aliases():
    if ALIAS_PATH.exists():
        return json.loads(ALIAS_PATH.read_text(encoding="utf-8"))
    return {}
 
 
def is_known_alias(source, target, name):
    known = load_aliases().get(source, {}).get(target, [])
    return name.lower() in [k.lower() for k in known]
 
 
def remember_alias(source, target, name):
    aliases = load_aliases()
    names = aliases.setdefault(source, {}).setdefault(target, [])
    if name not in names:
        names.append(name)
    ALIAS_PATH.parent.mkdir(parents=True, exist_ok=True)
    ALIAS_PATH.write_text(json.dumps(aliases, indent=2), encoding="utf-8")
 
 
def shape(value):
    text = re.sub(r"[A-Za-z]+", "a", str(value))
    return re.sub(r"[0-9]+", "9", text)
 
 
def validate_rename(pair, previous, current):
    prev = {c["name"]: c for c in previous["columns"]}[pair["removed"]]
    curr = {c["name"]: c for c in current["columns"]}[pair["added"]]
    problems = []
    if prev["semantic_type"] != curr["semantic_type"]:
        problems.append("semantic type differs")
    prev_shapes = {shape(v) for v in prev.get("examples", [])}
    curr_shapes = {shape(v) for v in curr.get("examples", [])}
    if prev_shapes and curr_shapes and not (prev_shapes & curr_shapes):
        problems.append("value patterns do not overlap")
    if abs(curr["null_ratio"] - prev["null_ratio"]) > 0.2:
        problems.append("null ratio changed by more than 0.2")
    return problems
 
 
class RenameVerdict(BaseModel):
    is_rename: bool
    confidence: float
    reasoning: str
 
 
def ask_gemini_rename(payload):
    from google import genai
    from google.genai import types
 
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    prompt = (
        "A data source file changed. Decide whether the removed column was renamed to the added "
        "column, using only the evidence below. Answer is_rename true only if both columns hold "
        "the same kind of information. Evidence: " + json.dumps(payload)
    )
    response = client.models.generate_content(
        model=os.environ["GEMINI_MODEL"],
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=RenameVerdict,
            temperature=0,
        ),
    )
    return RenameVerdict.model_validate_json(response.text)

def build_revised(mapping, renames):
    revised = copy.deepcopy(mapping)
    by_old = {r["removed"]: r["added"] for r in renames}
    for m in revised["mappings"]:
        if m["source_field"] in by_old:
            m["source_field"] = by_old[m["source_field"]]
    return revised
 
 
def validate_revised(revised, current):
    proposal = MappingProposal(mappings=[FieldMapping(**m) for m in revised["mappings"]])
    problems, warnings, evidence = validate_proposal(proposal, current, revised["target_table"])
    return problems
 
 
def decide(previous, current, mapping, ask=ask_gemini_rename):
    diff = compare_profiles(previous, current)
    targets = mapped_fields(mapping)
    holds, accepted, verdicts = [], [], []
 
    for old in diff["removed"]:
        if targets.get(old) in IDENTIFIER_TARGETS:
            holds.append({"code": "missing_identifier", "detail": old})
    for t in diff["type_changed"]:
        if t["name"] in targets:
            holds.append({"code": "type_changed", "detail": t})
    for u in unit_changes(previous, current):
        holds.append({"code": "unit_change", "detail": u})
 
    pairs, ambiguous = rename_candidates(diff, previous, current, mapping)
    for a in ambiguous:
        holds.append({"code": "ambiguous_rename", "detail": a})
    handled = {a["removed"] for a in ambiguous} | {p["removed"] for p in pairs}
    for old in diff["removed"]:
        if old in targets and old not in handled and targets[old] not in IDENTIFIER_TARGETS:
            holds.append({"code": "missing_mapped_field", "detail": old})
 
    for pair in pairs:
        if is_known_alias(mapping["source"], pair["target"], pair["added"]):
            accepted.append({**pair, "method": "approved_alias"})
            continue
        problems = validate_rename(pair, previous, current)
        payload = {
            "target_field": pair["target"],
            "removed_column": next(c for c in previous["columns"] if c["name"] == pair["removed"]),
            "added_column": next(c for c in current["columns"] if c["name"] == pair["added"]),
        }
        verdict = ask(payload)
        verdicts.append({"pair": pair, "is_rename": verdict.is_rename,
                         "confidence": verdict.confidence, "reasoning": verdict.reasoning})
        if problems or not verdict.is_rename:
            holds.append({"code": "rename_rejected", "detail": {"pair": pair, "problems": problems}})
        else:
            accepted.append({**pair, "method": "validated_rename"})
 
    revised = None
    if accepted and not holds:
        revised = build_revised(mapping, accepted)
        problems = validate_revised(revised, current)
        if problems:
            holds.append({"code": "target_validation_failed", "detail": problems})
            revised = None
 
    if holds:
        decision = "quarantine"
    elif any(a["method"] == "validated_rename" for a in accepted):
        decision = "auto_apply_after_validation"
    elif accepted:
        decision = "auto_apply_alias"
    else:
        decision = "no_change"
    return {"diff": diff, "accepted": accepted, "holds": holds, "verdicts": verdicts,
            "decision": decision, "revised": revised}

def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
 
 
def write_revision(old_path, revised, profile_path, profile):
    match = re.search(r"_v(\d+)[.]json$", str(old_path))
    version = int(match.group(1)) + 1
    new_path = Path(re.sub(r"_v\d+[.]json$", "_v" + str(version) + ".json", str(old_path)))
    if new_path.exists():
        raise FileExistsError(str(new_path) + " already exists; mappings are never overwritten")
    revised["parent_version"] = revised["mapping_version"]
    revised["mapping_version"] = version
    revised["status"] = "approved"
    revised["approved_by"] = "auto:drift_rule"
    revised["approved_at"] = now()
    revised["profile_path"] = str(profile_path)
    revised["profile_fingerprint"] = profile["schema_fingerprint"]
    revised["file"] = profile["file"]
    new_path.parent.mkdir(parents=True, exist_ok=True)
    new_path.write_text(json.dumps(revised, indent=2), encoding="utf-8")
    return new_path, version
 
 
def log_event(event):
    AUDIT_PATH.parent.mkdir(parents=True, exist_ok=True)
    event = {"timestamp": now(), **event}
    with AUDIT_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(event) + "\n")
 
 
def format_report(csv_path, mapping_path, result):
    lines = ["DRIFT REVIEW REPORT", "File: " + str(csv_path), "Mapping: " + str(mapping_path),
             "Decision: " + result["decision"].upper(), ""]
    for hold in result["holds"]:
        lines.append("- " + hold["code"] + ": " + json.dumps(hold["detail"]))
    for v in result["verdicts"]:
        lines.append("  Gemini (advisory): is_rename=" + str(v["is_rename"]) +
                     ", confidence=" + str(v["confidence"]) + ", " + v["reasoning"])
    lines += ["", "Added columns: " + ", ".join(result["diff"]["added"]),
              "Removed columns: " + ", ".join(result["diff"]["removed"]),
              "", "Action: fix the source or approve a new mapping by hand; do not load this file."]
    return "\n".join(lines)
 
 
def quarantine(csv_path, report):
    QUARANTINE_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    stem = Path(csv_path).stem
    shutil.copy(csv_path, QUARANTINE_DIR / (stem + "_" + stamp + ".csv"))
    report_path = QUARANTINE_DIR / (stem + "_" + stamp + "_report.txt")
    report_path.write_text(report, encoding="utf-8")
    return report_path

def main(csv_path, mapping_path):
    mapping = json.loads(Path(mapping_path).read_text(encoding="utf-8"))
    if mapping["status"] != "approved":
        raise SystemExit("Old mapping is not approved")
    previous = json.loads(Path(mapping["profile_path"]).read_text(encoding="utf-8"))
    current = profile_csv(csv_path, mapping["source"])
    profile_path = Path("mappings/profiles") / (mapping["source"] + "_" + Path(csv_path).stem + ".json")
    profile_path.write_text(json.dumps(current, indent=2, default=str), encoding="utf-8")
 
    result = decide(previous, current, mapping)
    event = {"source": mapping["source"], "file": str(csv_path),
             "removed": result["diff"]["removed"], "added": result["diff"]["added"],
             "decision": result["decision"], "old_mapping": str(mapping_path)}
 
    if result["decision"] == "no_change":
        event["change_type"] = "none"
        print("No structural change. New unmapped columns:", result["diff"]["added"])
        log_event(event)
        return 0
 
    if result["decision"] == "quarantine":
        report = format_report(csv_path, mapping_path, result)
        event["change_type"] = result["holds"][0]["code"]
        event["report"] = str(quarantine(csv_path, report))
        log_event(event)
        print(report)
        print("Quarantined. Report:", event["report"])
        return 2
 
    new_path, version = write_revision(mapping_path, result["revised"], profile_path, current)
    for r in result["accepted"]:
        remember_alias(mapping["source"], r["target"], r["added"])
    event.update({"change_type": "probable_rename", "target": result["accepted"][0]["target"],
                  "mapping_version": version, "new_mapping": str(new_path),
                  "methods": [r["method"] for r in result["accepted"]]})
    log_event(event)
    print("Created", new_path, "with decision", result["decision"])
    return 0
 
 
if __name__ == "__main__":
    
    if len(sys.argv) != 3:
        raise SystemExit("usage: python -m src.drift NEW_CSV OLD_MAPPING_JSON")
    sys.exit(main(sys.argv[1], sys.argv[2]))
