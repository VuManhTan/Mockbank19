
import os
from dotenv import load_dotenv

load_dotenv()

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")

WEB_ORDER_API_URL = os.getenv("WEB_ORDER_API_URL", "").strip().rstrip("/")
CHATBOT_BRIDGE_SECRET = os.getenv("CHATBOT_BRIDGE_SECRET", "")

if not WEB_ORDER_API_URL:
    raise RuntimeError("Chưa cấu hình WEB_ORDER_API_URL trong file .env")

LANGUAGE = "vi-VN"
TTS_LANGUAGE = "vi"
