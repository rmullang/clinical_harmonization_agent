from pathlib import Path
import pandas as pd
from src.db import get_engine
from sqlalchemy import text

SOURCE_SYSTEM = 'synthea'
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / 'data' / 'raw' / 'synthea'

PATIENT_MAP = {'Id' : 'source_record_id', 'BIRTHDATE' : 'birth_date', 'GENDER' : 'gender'}

OBS_MAP = {'DATE': 'observation_date', 'PATIENT': 'source_patient_id', 'CODE': 'code',  'VALUE': 'value', 'UNITS': 'unit'}

def check_mapping(df, mapping, name):
    """Raise an error if the source DataFrame is missing mapped columns."""
    missing = [c for c in mapping if c not in df.columns]
    if missing:
        raise ValueError(f"{name} - columns not found in file: {missing}")

def apply_mapping(df, mapping, name):
    """Select mapped source columns and rename them to the target schema."""
    check_mapping(df, mapping, name)
    return df[list(mapping)].rename(columns=mapping)

def load_patients():
    """Read and normalize patient data from the Synthea source files."""
    df = pd.read_csv(DATA_DIR / 'patients.csv', dtype=str)
    input_rows = len(df)
    out = apply_mapping(df, PATIENT_MAP, "patients")

    # clean values
    out['birth_date'] = pd.to_datetime(out['birth_date'], errors='coerce').dt.date
    out['gender'] = out['gender'].str.upper().map({'M': 'Male', 'F': 'Female'})
    out['source_system'] = SOURCE_SYSTEM

    # reject rows without a source identifier drop repeated identifiers
    rejected = int(out['source_record_id'].isna().sum())
    out = out.dropna(subset=['source_record_id'])
    out = out.drop_duplicates(subset=['source_record_id'])
    bad_dates = int(out['birth_date'].isna().sum())
    out = out.astype(object).where(out.notna(), None)  # convert NaN to None for SQL insert

    insert_sql = text("""
        INSERT INTO patient (source_record_id, birth_date, gender, source_system)
        VALUES (:source_record_id, :birth_date, :gender, :source_system) 
        ON CONFLICT (source_system, source_record_id) DO NOTHING
    """)

    count_sql = text("SELECT COUNT(*) FROM patient WHERE source_system = :s")

    with get_engine().begin() as conn:
         before = conn.execute(count_sql, {'s': SOURCE_SYSTEM}).scalar()
         conn.execute(insert_sql, out.to_dict('records'))
         after = conn.execute(count_sql, {'s': SOURCE_SYSTEM}).scalar()

    print(f"Patients: input={input_rows} rejected={rejected}" 
          f"null_birth_dates={bad_dates} newly_loaded={after-before} total={after}")

    result = {
    "input": input_rows,
    "rejected": rejected,
    "loaded": after - before,
    "total": after
    }
   
    return result


def load_observations(chunk_size=5000):
    """Read and normalize observation data from the Synthea source files."""
    df = pd.read_csv(DATA_DIR / 'observations.csv', dtype=str)
    input_rows = len(df)
    out = apply_mapping(df, OBS_MAP, "observations")

    # clean values
    out['observation_date'] = pd.to_datetime(out['observation_date'], errors='coerce').dt.date
    out['source_system'] = SOURCE_SYSTEM

    with get_engine().begin() as conn:
        ids = pd.read_sql(text("SELECT patient_id,source_record_id AS source_patient_id FROM patient WHERE source_system = :s"), conn, params={'s': SOURCE_SYSTEM})
        merged = out.merge(ids, how='left', on='source_patient_id')

        rejects = merged[merged['patient_id'].isna()]

        good = merged.dropna(subset=['patient_id']).drop(columns=['source_patient_id'])
        good['patient_id'] = good['patient_id'].astype("int64")
        good = good.astype(object).where(good.notna(), None)  # convert NaN to None for SQL insert

        if len(rejects):
            out_dir = Path('data/processed')
            out_dir.mkdir(parents=True, exist_ok=True)  
            rejects.to_csv(out_dir / 'observations_rejected.csv', index=False)

        conn.execute(text("DELETE FROM clinical_observation WHERE source_system = :s"), {'s': SOURCE_SYSTEM})
        
        insert_sql = text("""
            INSERT INTO clinical_observation (patient_id, observation_date, code, value, unit, source_system)     
            VALUES (:patient_id, :observation_date, :code, :value, :unit, :source_system)
        """)

        records = good.to_dict('records')
        for i in range(0, len(records), chunk_size):
            conn.execute(insert_sql, records[i:i+chunk_size])
        total = conn.execute(text("SELECT COUNT(*) FROM clinical_observation WHERE source_system = :s"), {'s': SOURCE_SYSTEM}).scalar()

    result = {
            'input': input_rows,
            'rejected': len(rejects),
            'loaded': len(records),
            'total': total
    }

    print(f"Observations:{result}")

    return result

def main():
    results = {
            "patients": load_patients(),
            "observations": load_observations(),
        }
    print()
    print("=== Load summary ===")
    print(pd.DataFrame(results).T[["input", "rejected", "loaded", "total"]])

if __name__ == "__main__":
        main()
    