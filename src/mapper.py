import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from dotenv import load_dotenv
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import ValidationError

from src.mapping_models import (
ALLOWED_TRANSFORMS, TABLE_TARGETS, MappingProposal, validate_proposal)

load_dotenv()
MAPPING_DIR = Path("mappings")

def slim_profile(profile):
    """Keep mapping-relevant column metadata while omitting sensitive identifier examples."""
    columns = []
    
    for c in profile["columns"]:

        item = {k: c[k] for k in ("name", "semantic_type", "uncertain", "null_ratio", "distinct_count") if k in c}
        if c["semantic_type"] != "identifier_candidate":
            item["examples"] = c.get("examples", [])
        if "common_values" in c:
            item["common_values"] = c["common_values"]
        columns.append(item)
    
    return {"file": profile["file"], "columns": columns}

def build_prompt(profile, table):
    """Build instructions and a compact profile for proposing mappings to a target table."""
    lines = [
        "You map columns of a source file to a fixed target schema.",
        "Return one mapping object for every source column in the profile.",
        "Use only these target fields: " + ", ".join(sorted(TABLE_TARGETS[table])) + ".",
        "Use only these transform names: " + ", ".join(sorted(ALLOWED_TRANSFORMS)) + ".",
        "If no target fits a column, set target_field to null and transform_name to skip.",
        "Do not guess. Never invent a target field or a transform.",
        "Give a short reasoning. confidence is your own estimate from 0 to 1.",
        "Source profile (JSON):",
        json.dumps(slim_profile(profile), indent=2),
    ]
    return "\n".join(lines)
def call_gemini(prompt, model):
    """Request a schema-constrained mapping from Gemini, retrying temporary API errors."""
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    config = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=MappingProposal,
        temperature=0.0,
    )
    for attempt in range(3):
        try:
            response = client.models.generate_content(
            model=model, contents=prompt, config=config)
            return response.text
        except genai_errors.APIError as exc:
            if exc.code in (429, 503) and attempt < 2:
                time.sleep(10 * (attempt + 1))
                continue
            raise

def propose_mapping(profile_path, table, version=1):
    """Generate, validate, and save a versioned mapping proposal for a source profile."""
    if not os.environ.get("GEMINI_API_KEY") or not os.environ.get("GEMINI_MODEL"):
        sys.exit("Set GEMINI_API_KEY and GEMINI_MODEL in .env")
    profile = json.loads(Path(profile_path).read_text(encoding="utf-8"))
    model = os.environ["GEMINI_MODEL"]
    raw = call_gemini(build_prompt(profile, table), model)
    try:
        proposal = MappingProposal.model_validate_json(raw)
    except ValidationError as exc:
        sys.exit(f"Gemini returned JSON that does not match the schema: {exc}")

    problems, warnings, evidence = validate_proposal(proposal, profile, table)

    record = {
        "source": profile["source"],
        "file": profile["file"],
        "target_table": table,
        "mapping_version": version,
        "status": "rejected" if problems else "proposed",
        "model": model,
        "profile_path": str(profile_path),
        "profile_fingerprint": profile["schema_fingerprint"],
        "mappings": [m.model_dump() for m in proposal.mappings],
        "validation": {"problems": problems, "warnings": warnings,
        "evidence": evidence},
    }

    stem = Path(profile["file"]).stem
    out_path = MAPPING_DIR / f"{profile['source']}_{stem}_v{version}.json"
    if out_path.exists():
        sys.exit(f"{out_path} already exists; use a new version number")
    
    MAPPING_DIR.mkdir(exist_ok=True)
    out_path.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"saved {out_path} status={record['status']}")

    for p in problems:
        print(" PROBLEM:", p)

    for w in warnings:
        print(" warning:", w)
        
    return out_path

def approve_mapping(mapping_path, reviewer):
    """Revalidate a saved mapping proposal and record its approval and reviewer."""
    path = Path(mapping_path)
    record = json.loads(path.read_text(encoding="utf-8"))
    profile = json.loads(Path(record["profile_path"]).read_text(encoding="utf-8"))
    proposal = MappingProposal(mappings=record["mappings"])
    problems, warnings, evidence = validate_proposal(proposal, profile, record["target_table"])
    if problems:
        sys.exit("Cannot approve, problems found: " + "; ".join(problems))
    record["status"] = "approved"
    record["approved_by"] = reviewer
    record["approved_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    path.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"approved {path}")

def main(argv=None):
    """Dispatch the command-line propose and approve commands."""
    args = sys.argv[1:] if argv is None else argv
    usage = ("usage: python -m src.mapper propose PROFILE_JSON TABLE [VERSION]\n" " python -m src.mapper approve MAPPING_JSON REVIEWER")
    if len(args) < 3:
        raise SystemExit(usage)
    if args[0] == "propose":
        version = int(args[3]) if len(args) > 3 else 1
        propose_mapping(args[1], args[2], version)
    elif args[0] == "approve":
        approve_mapping(args[1], args[2])
    else:
        raise SystemExit(usage)

if __name__ == "__main__":
    main()
