import os

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_MODEL = "openai/gpt-6-luna"


def configuration(key=None):
    key = key or os.getenv("OPENROUTER_API_KEY")
    model = os.getenv("OPENROUTER_MODEL") or os.getenv("OPENAI_MODEL") or DEFAULT_MODEL
    client = (
        OpenAI(api_key=key, base_url=BASE_URL, timeout=40, max_retries=1)
        if key
        else None
    )
    return client, model


def desktop_enabled():
    return os.getenv("CHITTI_ENABLE_DESKTOP") == "1"
