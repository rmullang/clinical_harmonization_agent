import hashlib
import json
from os import name
import re
import sys
from pathlib import Path
import pandas as pd

SAMPLE_ROWS = 5000
PROFILE_DIR = Path("mappings/profiles")
KNOWN_UNITS = {
"cm", "kg", "kg/m2", "mm[hg]", "/min", "{score}", "mg/dl", "mmol/l",
"g/dl", "%", "cel", "[in_i]", "[lb_av]", "mmhg", "mg", "ml", "l",
}

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}([T ].*)?$|^\d{1,2}/\d{1,2}/\d{2,4}$")
UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-([0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$")
UNCERTAIN_TYPES = {"text", "mixed_numeric_text", "empty"}

def normalize_name(name):
    """Normalize a name by lowercasing and replacing non-alphanumeric characters with underscores."""
    return re.sub(r"[^a-z0-9]+", "_", str(name).strip().lower()).strip("_")

def parse_dates(values):
    month_first = pd.to_datetime(values, errors="coerce", utc=True)
    day_first = pd.to_datetime(values, errors="coerce", utc=True, dayfirst=True)
    if month_first.notna().sum() >= day_first.notna().sum():
        return month_first
    return day_first


def infer_semantic_type(values):

    n = len(values)
    if n == 0:
        return "empty"
    if values.str.match(DATE_RE).mean() >= 0.95:
        parsed = parse_dates(values)
        if parsed.notna().mean() >= 0.95:
            return "date"
    if values.str.match(UUID_RE).mean() >= 0.95:
       return "identifier_candidate"
    if values.str.lower().isin(KNOWN_UNITS).mean() >= 0.45:
        return "unit_candidate"
   
    numeric_share = pd.to_numeric(values, errors='coerce').notna().mean()
   
    if numeric_share >= 0.95:
         return "numeric"

    if numeric_share >= 0.2:
        return "mixed_numeric_text"

    distinct = values.nunique()

    if n >= 20 and distinct / n >= 0.95:
        return "identifier_candidate"
    if distinct <= max(20, n * 0.05):
        return "categorical" 

    return "text"

def profile_column(series, total_rows):
    values = series.dropna().astype(str).str.strip()
    values = values[values != ""]
    non_null = len(values)
    semantic = infer_semantic_type(values)

    info = {
        "name": str(series.name),
        "physical_type": str(series.dtype),
        "semantic_type": semantic,
        "uncertain": semantic in UNCERTAIN_TYPES,
        "non_null_count": non_null,
        "null_ratio": round(1 - non_null / total_rows, 4) if total_rows else 1.0,
        "distinct_count": int(values.nunique()),
        "examples": values.drop_duplicates().head(3).tolist(),
    }

    if semantic in ("categorical", "unit_candidate"):
        top = values.value_counts().head(5)
        info["common_values"] = {str(k): int(v) for k, v in top.items()}
    if semantic == "numeric":
        nums = pd.to_numeric(values, errors='coerce').dropna()
        info["min"], info["max"] = float(nums.min()), float(nums.max())
    if semantic == "date": 
        dates = parse_dates(values).dropna()
        info["min"] = dates.min().isoformat()
        info["max"] = dates.max().isoformat()
    return info

def schema_fingerprint(columns):
    pairs = sorted((normalize_name(c["name"]), c["semantic_type"]) for c in columns)
    payload = json.dumps(pairs, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()

def profile_csv(path, source, sample_rows=SAMPLE_ROWS, sep=","):
    path = Path(path)
    try:
        df = pd.read_csv(path, nrows=sample_rows, dtype=str, sep=sep)
    except pd.errors.EmptyDataError:
        df = pd.DataFrame()
    columns = [profile_column(df[c], len(df)) for c in df.columns]
    return {
        "source": source,
        "file": path.name,
        "profiled_rows": len(df),
        "columns": columns,
        "schema_fingerprint": schema_fingerprint(columns),
    }

def save_profile(profile, out_dir=PROFILE_DIR):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{profile['source']}_{Path(profile['file']).stem}.json"
    out_path.write_text(json.dumps(profile, indent=2, ensure_ascii=False), encoding="utf-8")
    return out_path

def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if len(args) < 2:
        raise SystemExit("usage: python -m src.profiler SOURCE FILE [FILE ...]")
    source, files = args[0], args[1:]
    for f in files:
        profile = profile_csv(f, source)
        out_path = save_profile(profile)
        print(f"{out_path} {profile['schema_fingerprint']}")

if __name__ == "__main__":
    main()