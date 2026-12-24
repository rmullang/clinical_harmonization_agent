import os
from pathlib import Path
from dotenv import load_dotenv
from sqlalchemy import create_engine, text

load_dotenv()

def get_engine():
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise ValueError("DATABASE_URL environment variable is not set.")
    return create_engine(database_url)

def init_schema():
    sql = Path(__file__).with_name("schema.sql").read_text()
    with get_engine().begin() as conn:
         conn.execute(text(sql))
    