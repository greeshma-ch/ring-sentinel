"""Run the review API + Kafka sink:  python -m sentinel.run_api   (from engine/)"""
import os
import pathlib

import uvicorn
from dotenv import load_dotenv

load_dotenv(pathlib.Path(__file__).resolve().parents[2] / "api" / ".env", override=True)

from sentinel.api import create_app  # noqa: E402
from sentinel.enforce import default_enforcer  # noqa: E402
from sentinel.explain_llm import default_llm  # noqa: E402

app = create_app(os.environ.get("SENTINEL_DB", "sentinel.db"), default_enforcer(), start_sink=True, llm=default_llm())

if __name__ == "__main__":
    uvicorn.run(app, host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8000")))
