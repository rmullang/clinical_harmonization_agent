from pathlib import Path
import pandas as pd

src = pd.read_csv("data/raw/synthea/patients.csv", dtype=str)
sample = src.head(50)
out = pd.DataFrame({
    "sex": sample["GENDER"].map({"M": "Male", "F": "Female"}),
    "subject_id": sample["Id"],
    "dob": pd.to_datetime(sample["BIRTHDATE"]).dt.strftime("%d/%m/%Y"),
})

Path("data/raw/source_b").mkdir(parents=True, exist_ok=True)
out.to_csv("data/raw/source_b/patients_alt.csv", index=False)

print(out.head())