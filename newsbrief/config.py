"""Runtime configuration for news-brief."""
import os
import pathlib

BASE = pathlib.Path(__file__).resolve().parent.parent
ENV_FILE = BASE / "news-brief.env"


def _load_env():
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()

DATA_DIR = pathlib.Path(os.environ.get("NEWS_BRIEF_DATA", str(BASE / "data")))
DB_PATH = DATA_DIR / "news.db"
HOST = os.environ.get("NEWS_BRIEF_HOST", "0.0.0.0")
PORT = int(os.environ.get("NEWS_BRIEF_PORT", "9130"))
SECRET_KEY = os.environ.get("SECRET_KEY", "dev-insecure-key")
WEB_PASSWORD = os.environ.get("WEB_PASSWORD", "")
API_TOKEN = os.environ.get("API_TOKEN", "")
NOTIFY_SCRIPT = os.environ.get("NOTIFY_SCRIPT", "/home/iris/bin/notify.sh")
SITE_URL = os.environ.get("SITE_URL", "https://news.devgnome.com")
LOCAL_TZ = "America/New_York"

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64; rv:153.0) Gecko/20100101 Firefox/153.0"
