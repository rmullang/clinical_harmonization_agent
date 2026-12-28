import re
import pandas as pd

ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")
DMY_RE = re.compile(r"^\d{1,2}/\d{1,2}/\d{4}$")
GENDER_MAP = {"m": "male", "male": "male", "f": "female", "female": "female"}

def _text(series):
    s = series.astype("string").str.strip()
    return s.mask(s == "")

def t_copy(series):
    return series.astype("string")
def t_to_string(series):
    return _text(series)

def t_to_decimal(series):
    return pd.to_numeric(_text(series), errors="coerce")

def t_normalize_gender(series):
    return _text(series).str.lower().map(GENDER_MAP)

def t_parse_date(series):
    s = _text(series)
    out = pd.Series(pd.NaT, index=s.index, dtype="datetime64[ns]")
    iso = s.str.match(ISO_RE).fillna(False).astype(bool)
    dmy = s.str.match(DMY_RE).fillna(False).astype(bool)
    out[iso] = pd.to_datetime(s[iso].str[:10], format="%Y-%m-%d", errors="coerce")
    out[dmy] = pd.to_datetime(s[dmy], format="%d/%m/%Y", errors="coerce")
    return out.dt.date
TRANSFORMS = {
    "copy": t_copy,
    "to_string": t_to_string,
    "to_decimal": t_to_decimal,
    "normalize_gender": t_normalize_gender,
    "parse_date": t_parse_date,
}


def transform_rows(df, approved_mapping):
    if approved_mapping.get("status") != "approved":
        raise ValueError("mapping is not approved; run the approve command first")
    active, mentioned = [], set()
    for m in approved_mapping["mappings"]:
        mentioned.add(m["source_field"])
        if m["target_field"] is None or m["transform_name"] in (None, "skip"):
            continue
        name = m["transform_name"]
        if name not in TRANSFORMS:
            raise ValueError(f"transform {name} is not allowlisted")
        active.append(m)
   
    missing = sorted(m["source_field"] for m in active if m["source_field"] not in df.columns)

    if missing:
        raise ValueError(f"columns in the mapping are missing from the file: {missing}")
    
    out = pd.DataFrame(index=df.index)
    
    report = {
        "nulls_introduced": {},
        "unmapped_new_columns": sorted(set(df.columns) - mentioned),
    }

    for m in active:
        table, column = m["target_field"].split(".", 1)
        if table != approved_mapping["target_table"]:
            raise ValueError(f"target {m['target_field']} is not in table {approved_mapping['target_table']}")
        source = df[m["source_field"]]
        result = TRANSFORMS[m["transform_name"]](source)
        out[column] = result
        report["nulls_introduced"][column] = int(pd.isna(result).sum() - source.isna().sum())
    return out, report