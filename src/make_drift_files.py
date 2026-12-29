import pandas as pd

B = "data/raw/source_b/"
src = pd.read_csv(B + "patients_alt.csv")
 
src.rename(columns={"dob": "date_of_birth"}).to_csv(B + "patients_alt_v2.csv", index=False)
src.drop(columns=["subject_id"]).to_csv(B + "patients_alt_missing_id.csv", index=False)
 
bad = src.copy()
bad["dob"] = range(19000, 19000 + len(bad))
bad.to_csv(B + "patients_alt_badtype.csv", index=False)
 
obs = pd.read_csv("data/raw/synthea/observations.csv", low_memory=False).head(2000)
obs["UNITS"] = obs["UNITS"].replace({"kg": "lb"})
obs.to_csv(B + "observations_unit_change.csv", index=False)
 
print("drift test files written")
