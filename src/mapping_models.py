from typing import Optional
from pydantic import BaseModel, field_validator

ALLOWED_TRANSFORMS = {"copy", "parse_date", "normalize_gender", "to_string", "to_decimal", "skip"}

TABLE_TARGETS = {
    "patient": {
        "patient.source_record_id", "patient.birth_date", "patient.gender",
    },
    "clinical_observation": {
        "clinical_observation.source_patient_id",
        "clinical_observation.observation_date",
        "clinical_observation.code",
        "clinical_observation.value",
        "clinical_observation.unit",
    },
}

REQUIRED_TARGETS = {
    "patient": {"patient.source_record_id"},
    "clinical_observation": {
        "clinical_observation.source_patient_id",
        "clinical_observation.observation_date",
        "clinical_observation.code",
    },
}

# None means any profile type is acceptable
COMPATIBLE_TYPES = {
    "copy": None,
    "to_string": None,
    "parse_date": {"date"},
    "to_decimal": {"numeric", "mixed_numeric_text"},
    "normalize_gender": {"categorical", "text"},
}

class FieldMapping(BaseModel):
    source_field: str
    target_field: Optional[str]
    transform_name: Optional[str]
    reasoning: str
    confidence: float

    @field_validator("target_field", mode="before")
    @classmethod
    def blank_target_to_none(cls, v):
        if isinstance(v, str) and v.strip().lower() in ("", "none", "null", "n/a"):
            return None
        return v

class MappingProposal(BaseModel):
    mappings: list[FieldMapping]

def validate_proposal(proposal, profile, table):
    problems, warnings, evidence = [], [], {}
    columns = {c["name"]: c for c in profile["columns"]}
    allowed_targets = TABLE_TARGETS[table]
    used_targets = {}
    for m in proposal.mappings:
        col = columns.get(m.source_field)
       
        if col is None:
            problems.append(f"{m.source_field}: not a column in the profile")
            continue
       
        if not 0.0 <= m.confidence <= 1.0:
            problems.append(f"{m.source_field}: confidence {m.confidence} is outside 0-1")    
       
        if m.target_field is None:
            if m.transform_name not in (None, "skip"):
                problems.append(f"{m.source_field}: has a transform but no target")
            continue
        if m.target_field not in allowed_targets:
            problems.append(f"{m.source_field}: unknown target {m.target_field}")
            continue

        if m.transform_name not in ALLOWED_TRANSFORMS or m.transform_name == "skip":
            problems.append(f"{m.source_field}: transform {m.transform_name} is not allowed here")
            continue

        allowed_types = COMPATIBLE_TYPES[m.transform_name]
        found = col["semantic_type"]
        ok = allowed_types is None or found in allowed_types
        evidence[m.source_field] = {"profile_semantic_type": found, "transform_compatible": ok}
        if not ok:
            problems.append(f"{m.source_field}: {m.transform_name} does not fit type {found}")

        if m.target_field in used_targets:
            problems.append(f"{m.target_field}: mapped twice ({used_targets[m.target_field]} and {m.source_field})")
        else:
            used_targets[m.target_field] = m.source_field


    missing = sorted(REQUIRED_TARGETS[table] - set(used_targets))

    if missing:
        warnings.append(f"required targets not mapped: {missing}")

    mentioned = {m.source_field for m in proposal.mappings}
    unmentioned = sorted(set(columns) - mentioned)

    if unmentioned:
        warnings.append(f"profile columns not mentioned by the model: {unmentioned}")
    
    return problems, warnings, evidence


