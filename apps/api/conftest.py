"""Always use an isolated demo tenant, including single-file test runs."""

import os
import uuid

from dotenv import load_dotenv

load_dotenv()
if os.getenv("DEMO") != "1" or os.getenv("APP_ENV") == "production":
    raise RuntimeError("Tests require a dedicated demo database")
os.environ["DEMO_SLUG"] = "test-" + str(uuid.uuid4())
os.environ["LLM_PROVIDER"] = "openai"
