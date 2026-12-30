"""Run the demo scenarios through the command line and check the exit codes."""
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
 
B = "data/raw/source_b/"
SCENARIOS = [
    ("Synthea patients", ["--source", "synthea", "--file", "data/raw/synthea/patients.csv"], 0),
    ("Source B original", ["--source", "source_b", "--file", B + "patients_alt.csv"], 0),
    ("Source B renamed column", ["--source", "source_b", "--file", B + "patients_alt_v2.csv"], 0),
    ("Missing identifier", ["--source", "source_b", "--file", B + "patients_alt_missing_id.csv"], 2),
    ("Wrong data type", ["--source", "source_b", "--file", B + "patients_alt_badtype.csv"], 2),
]
 
 
def reset():
    archive = Path("archive") / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    archive.mkdir(parents=True)
    moved = []
    for path in Path("mappings").glob("*_v*.json"):
        match = re.search(r"_v(\d+)[.]json$", path.name)
        if match and int(match.group(1)) >= 2:
            moved.append(path)
    for extra in [Path("mappings/aliases.json"), Path("mappings/audit"), Path("data/processed/quarantine")]:
        if extra.exists():
            moved.append(extra)
    for path in moved:
        destination = archive / path.relative_to(".")
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(path), str(destination))
    print("archived " + str(len(moved)) + " items to " + str(archive))
 
 
def run_all():
    failures = 0
    print("scenario | expected | actual | result")
    for label, args, expected in SCENARIOS:
        proc = subprocess.run([sys.executable, "-m", "src.run", *args], capture_output=True, text=True)
        ok = proc.returncode == expected
        failures += 0 if ok else 1
        print(label + " | " + str(expected) + " | " + str(proc.returncode) + " | " + ("PASS" if ok else "FAIL"))
        if not ok:
            print(proc.stdout[-800:])
            print(proc.stderr[-800:])
    return 1 if failures else 0
 
 
if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "run"
    if command == "reset":
        reset()
    elif command == "run":
        sys.exit(run_all())
    else:
        raise SystemExit("usage: python -m src.demo [reset|run]")
