import json
import sys
from pathlib import Path

import pandas as pd
from sqlalchemy import text

from src.db import get_engine
from src.transforms import transform_rows

def load_patient_source(csv_path, mapping_path, source_system):
    record = json.loads(Path(mapping_path).read_text(encoding="utf-8"))
    if record["target_table"] != "patient":
        raise ValueError("this loader handles the patient table only")
    
    df = pd.read_csv(csv_path, dtype=str)
    input_rows = len(df)
    out, report = transform_rows(df, record)
    
    if "source_record_id" not in out.columns:
        raise ValueError("the mapping has no source_record_id target; cannot load")
    out["source_system"] = source_system

    missing_id = out["source_record_id"].isna()
    rejected = int(missing_id.sum())
    if rejected:
        reject_dir = Path("data/processed")
        reject_dir.mkdir(parents=True, exist_ok=True)
        df[missing_id].to_csv(reject_dir / f"{source_system}_patient_rejects.csv", index=False)
    out = out[~missing_id].drop_duplicates(subset=["source_record_id"])
    out = out.reindex(columns=["birth_date", "gender", "source_system", "source_record_id"])
    null_dates = int(out["birth_date"].isna().sum())
    out = out.astype(object).where(out.notna(), None)

    insert_sql = text("""
    INSERT INTO patient (birth_date, gender, source_system, source_record_id)
    VALUES (:birth_date, :gender, :source_system, :source_record_id)
    ON CONFLICT (source_system, source_record_id) DO NOTHING
    """)

    count_sql = text("SELECT COUNT(*) FROM patient WHERE source_system = :s")
    with get_engine().begin() as conn:
        before = conn.execute(count_sql, {"s": source_system}).scalar()
        conn.execute(insert_sql, out.to_dict("records"))
        after = conn.execute(count_sql, {"s": source_system}).scalar()
    return {
        "source_system": source_system,
        "mapping_file": str(mapping_path),
        "mapping_version": record["mapping_version"],
        "input_rows": input_rows,
        "rejected_rows": rejected,
        "null_birth_dates": null_dates,
        "newly_loaded": after - before,
        "total_for_source": after,
        "nulls_introduced": report["nulls_introduced"],
        "new_unmapped_columns": report["unmapped_new_columns"],
    }

def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 3:
        raise SystemExit("usage: python -m src.loader SOURCE_SYSTEM CSV_FILE MAPPING_JSON")
    result = load_patient_source(args[1], args[2], args[0])
    for key, value in result.items():
        print(f"{key}: {value}")
        
if __name__ == "__main__":
    main()