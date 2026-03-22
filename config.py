import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

# ── Instagram ────────────────────────────────────────────────────────────────
INSTAGRAM_USERNAME: str = os.getenv("INSTAGRAM_USERNAME", "")
INSTAGRAM_PASSWORD: str = os.getenv("INSTAGRAM_PASSWORD", "")
SENDER_USERNAME: str = os.getenv("SENDER_USERNAME", "")

# ── OpenClaw agent ────────────────────────────────────────────────────────────
OPENCLAW_AGENT: str = os.getenv("OPENCLAW_AGENT", "main")
OPENCLAW_TIMEOUT: int = int(os.getenv("OPENCLAW_TIMEOUT", "180"))

# ── Paths ────────────────────────────────────────────────────────────────────
PROJECT_ROOT: Path = Path(__file__).resolve().parent
DATA_DIR: Path = PROJECT_ROOT / "data"
TEMP_DIR: Path = PROJECT_ROOT / "temp"
LOGS_DIR: Path = PROJECT_ROOT / "logs"

ARCHIVE_ROOT: Path = Path(os.getenv("ARCHIVE_ROOT", str(PROJECT_ROOT / "archive")))
SESSION_FILE: Path = DATA_DIR / "session.json"
DB_FILE: Path = DATA_DIR / "processed_urls.db"

# ── Pipeline settings ────────────────────────────────────────────────────────
CHECK_INTERVAL_MINUTES: int = int(os.getenv("CHECK_INTERVAL_MINUTES", "10"))
WHISPER_MODEL: str = os.getenv("WHISPER_MODEL", "base")
MAX_FRAMES: int = int(os.getenv("MAX_FRAMES", "12"))
FRAME_INTERVAL_SECONDS: int = int(os.getenv("FRAME_INTERVAL_SECONDS", "3"))

# ── Rate limiting ────────────────────────────────────────────────────────────
IG_DELAY_MIN: int = 30
IG_DELAY_MAX: int = 90

# ── Categories ───────────────────────────────────────────────────────────────
# Categories are now dynamic — discovered from the archive filesystem.
# The classifier scans ARCHIVE_ROOT for existing folders and can create new ones.

# Ensure directories exist
for d in [DATA_DIR, TEMP_DIR, LOGS_DIR, ARCHIVE_ROOT]:
    d.mkdir(parents=True, exist_ok=True)
