# from __future__ import annotations


import os
from typing import Dict


def load_dotenv(path: str) -> Dict[str, str]:
    if not os.path.exists(path):
        return {}

    loaded: Dict[str, str] = {}
    with open(path, "r", encoding="utf-8") as f:
        for raw in f.readlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            key = k.strip()
            value = v.strip().strip("'").strip('"')
            if not key:
                continue
            if key not in os.environ:
                os.environ[key] = value
                loaded[key] = value
    return loaded

