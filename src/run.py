import argparse
import json
import sys
from pathlib import Path
 
from src.graph import run_pipeline
 
 
def latest_approved_mapping(source, table):
    best = None
    for path in sorted(Path("mappings").glob(source + "_*_v*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        if record.get("status") != "approved" or record.get("target_table") != table:
            continue
        if best is None or record["mapping_version"] > best[0]:
            best = (record["mapping_version"], path)
    return best[1] if best else None
 
 
def main(argv=None):
    parser = argparse.ArgumentParser(description="Run the harmonization workflow on one file")
    parser.add_argument("--source", required=True, help="source name, for example source_b")
    parser.add_argument("--file", required=True, help="CSV file to process")
    parser.add_argument("--mapping", help="approved mapping JSON (default: newest approved for the source)")
    parser.add_argument("--table", default="patient", help="target table (default: patient)")
    parser.add_argument("--source-system", help="source_system value stored in the database")
    args = parser.parse_args(argv)
 
    if not Path(args.file).exists():
        sys.exit("file not found: " + args.file)
    mapping = args.mapping or latest_approved_mapping(args.source, args.table)
    if not mapping:
        sys.exit("no approved mapping found for " + args.source + "; run the Day 3 propose and approve steps")
    state = run_pipeline(args.source, args.file, mapping, args.source_system)
    code = {"loaded": 0, "quarantined": 2}.get(state.get("status"), 1)
    sys.exit(code)
 
 
if __name__ == "__main__":
    main()
