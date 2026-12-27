"""Jihad Emote — file-based configuration (guest.txt + config.json)."""
import json
import os
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
CORE_DIR = os.path.join(ROOT, "core")
WEB_DIR = os.path.join(ROOT, "web")
GUESTS_TXT = os.path.join(ROOT, "guest.txt")
CONFIG_JSON = os.path.join(ROOT, "config.json")
THUMB_CACHE = os.path.join(ROOT, "cache", "emotes")

REGIONS = ["BD", "IND", "PK", "SG", "ID", "ME", "VN", "TH", "BR", "US", "RU", "TW", "CIS", "EU", "LK", "SAC"]

DEFAULT_SETTINGS = {
    "info_api": "https://nirob-x-info.vercel.app/info?uid={uid}",
    # Public emote icon/thumbnail API (jsDelivr CDN -> GitHub icon repository)
    "emote_api": "https://cdn.jsdelivr.net/gh/ShahGCreator/icon@main/PNG/{id}.png",
    # Optional public JSON catalog API: {id} / {query} placeholders
    "emote_catalog_api": "",
    "join_method": "both",          # original | gen | both (both = most reliable)
    "join_wait": 1.6,
    "emote_delay": 0.25,            # gap between emote packets (avoid server rate-limit drop)
    "emote_variants": True,         # try alternative packet formats if one fails
    "default_repeats": 2,
    "max_concurrent_logins": 4,
    "auto_online": True,            # keep ALL guest.txt accounts online permanently
    "rotate_minutes": 90,           # every 1h30m offline -> reconnect cycle
    "session_idle_seconds": 0,      # 0 = never close idle sessions (always online)
    "host": "127.0.0.1",
    "port": 8787,
}


def get_settings():
    s = dict(DEFAULT_SETTINGS)
    try:
        with open(CONFIG_JSON, "r", encoding="utf-8") as fh:
            s.update(json.load(fh) or {})
    except Exception:
        pass
    return s


def save_settings(data):
    s = get_settings()
    s.update({k: v for k, v in data.items() if k in DEFAULT_SETTINGS})
    with open(CONFIG_JSON, "w", encoding="utf-8") as fh:
        json.dump(s, fh, ensure_ascii=False, indent=2)
    return s


def parse_guest_lines(text):
    """Parse uid:pass[:REGION] lines from guest.txt."""
    records = []
    seen = set()
    invalid = []
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("//"):
            continue
        parts = [p.strip() for p in line.replace("\t", " ").replace(",", ":").split(":") if p.strip()]
        if len(parts) < 2 or not parts[0].isdigit() or len(parts[0]) < 6:
            invalid.append(line[:80])
            continue
        uid, password = parts[0], parts[1]
        if uid in seen:
            continue
        seen.add(uid)
        region = parts[2].upper() if len(parts) > 2 and parts[2].upper() in REGIONS else "BD"
        records.append({"uid": uid, "pass": password, "region": region})
    return records, invalid


def load_guest_file():
    try:
        with open(GUESTS_TXT, "r", encoding="utf-8") as fh:
            return parse_guest_lines(fh.read())
    except FileNotFoundError:
        return [], []


def guest_file_mtime():
    try:
        return os.path.getmtime(GUESTS_TXT)
    except OSError:
        return 0


def stamp():
    return time.strftime("%Y-%m-%d %H:%M:%S")
