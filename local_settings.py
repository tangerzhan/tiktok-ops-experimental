"""Installation-local configuration. Never contains API tokens."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent

def config():
    path = ROOT / 'config.json'
    return json.loads(path.read_text('utf-8-sig')) if path.exists() else {}
