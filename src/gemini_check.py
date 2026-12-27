import os
import sys

from dotenv import load_dotenv
from google import genai

load_dotenv()

key = os.getenv("GEMINI_API_KEY")
model = os.getenv("GEMINI_MODEL", "gemini-helium")
if not key or not model:
    print("GEMINI_API_KEY and GEMINI_MODEL must be set in .env")
    sys.exit(1)

client = genai.Client(api_key=key)
try:
     response = client.models.generate_content(
        model=model,
        contents="In two sentences, explain schema mapping between two clinical datafiles.",
     )

     print(response.text)

except Exception as e:
    print(f"Gemini call failed: {e}")
    sys.exit(1)   