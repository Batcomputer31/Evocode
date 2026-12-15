"""LLM configuration."""

import os

BASE_URL = os.environ.get("EVOCODE_BASE_URL", "http://100.78.102.99:8081/v1")
MODEL = "qwen"
API_KEY = os.environ.get("EVOCODE_API_KEY")
