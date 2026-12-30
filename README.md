# Clinical Data Harmonization Agent
 
A one-week self-study project: load differently structured synthetic clinical CSV files into
one PostgreSQL schema, using an LLM to propose mappings and fixed rules to decide what is safe.
 
## What it does
- Profiles each CSV file (columns, types, null rates, examples, structure fingerprint).
- Asks Gemini to propose a column mapping as validated JSON. A person approves it.

<p -d
5. Create the tables: python -c "from src.db import init_schema; init_schema()"
6. Download the Synthea CSV sample [add link and date] into data/raw/synthea
 
## Run
- Profile, propose and approve a mapping (once per source layout):
    python -m src.profiler SOURCE FILE
    python -m src.mapper propose PROFILE_JSON TABLE
    python -m src.mapper approve MAPPING_JSON YOUR_NAME
- Process a file through the whole workflow:
    python -m src.run --source SOURCE --file FILE
- Run the demo and the tests:
    python -m src.demo reset
    python -m src.demo run
    python -m pytest -q
 
## Exit codes of src.run
- 0 loaded, 2 quarantined (see data/processed/quarantine), 1 failed.
- Caution: the argument parser also uses 2 when a required flag is missing.
 
## Project layout
- src/ code, mappings/ approved mappings, profiles and audit logs, tests/ pytest suite,
  data/ local data (not committed), notes/ daily notes, examples/ sample artifacts.
 
## Known limitations
- Patient table only for the workflow; observations load with the Day 1 loader.
- Day/month dates can be ambiguous; only two date formats are accepted.
- Free-tier model names and limits change; check your project.
- Not an OMOP database. See notes/omop_notes.md for the differences.
 
## Next steps
[real second dataset, OMOP vocabularies, provenance, data quality checks, review interface]
