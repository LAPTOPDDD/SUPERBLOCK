"""Конфигурация NeuroGuard-FF."""
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
MODELS_DIR = BASE_DIR / "models"
LOGS_DIR = BASE_DIR / "logs"

for _d in (DATA_DIR, MODELS_DIR, LOGS_DIR):
    _d.mkdir(parents=True, exist_ok=True)

HOST = "127.0.0.1"
PORT = 8765

# Пороги вероятности LightGBM
NET_BLOCK_THRESHOLD = 0.78
NET_GRAY_LOW = 0.45

DOM_BLOCK_THRESHOLD = 0.75
DOM_GRAY_LOW = 0.45

# Файлы хранения
NET_MODEL_PATH = MODELS_DIR / "net_lgbm.pkl"
DOM_MODEL_PATH = MODELS_DIR / "dom_lgbm.pkl"
FEEDBACK_PATH = DATA_DIR / "feedback.jsonl"
RULES_CACHE_PATH = DATA_DIR / "rules_cache.json"
TRAINING_META_PATH = DATA_DIR / "training_meta.json"
