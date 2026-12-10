import os
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
WORK = PROJECT / ".work"
WORK.mkdir(exist_ok=True)
os.environ.setdefault("ASTRBOT_ROOT", str(WORK / "astrbot-tests"))
