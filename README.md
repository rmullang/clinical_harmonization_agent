# Clinical Harmonization Agent

A small data-loading project that maps Synthea patient records into a PostgreSQL
schema for clinical data harmonization.

## Prerequisites

- Python 3
- Docker Compose
- The Synthea patient file at `data/raw/synthea/patients.csv`

Install the Python packages used by the loader:

```powershell
python -m pip install pandas sqlalchemy python-dotenv "psycopg[binary]"
```

## Configure the database

Start the local PostgreSQL service:

```powershell
docker compose up -d postgres
```

Set `DATABASE_URL` in the repository-root `.env` file to a PostgreSQL connection
URL for this service. The username, password, and database name must match the
values configured in `docker-compose.yml`.

## Initialize and load data

Run these commands from the repository root. Initialize the database tables
before loading patient records:

```powershell
python -c "from src.db import init_schema; init_schema()"
python -m src.baseline_loader
```

The loader reads `data/raw/synthea/patients.csv`, maps and normalizes patient
fields, and inserts records into the `patient` table. Existing records with the
same source system and source record ID are left unchanged.
