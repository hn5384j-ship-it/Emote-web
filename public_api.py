"""Public emote catalog, public emote thumbnail API & player info API proxy."""
import asyncio
import json
import os
import re
import time

import aiohttp

import config

_INFO_CACHE = {}
_EMOTE_API_CACHE = {}
TTL_INFO = 300
TTL_EMOTE = 900

# Verified aliases mapped to working, catalog-verified emote IDs.
ALIASES = {
    "ak": "909000063", "scar": "909000068", "mp40": "909000075",
    "m1014": "909000081", "xm8": "909000085", "famas": "909000090",
    "ump": "909000098", "m1887": "909035007", "woodpecker": "909042008",
    "groza": "909041005", "m4a1": "909033001", "thompson": "909038010",
    "g18": "909038012", "parafal": "909045001", "p90": "909049010",
    "m60": "909051003", "fist": "909037011", "ring": "909050009",
    "heart": "909000045", "love": "909000010", "dance": "909000008",
    "hello": "909000001", "hi": "909000001", "money": "909000129",
    "lol": "909000002", "sad": "909000134", "angry": "909038005",
    "chicken": "909000006", "dab": "909000005", "selfie": "909000032",
    "flower": "909000010", "petals": "909000010",
}

CATEGORIES = ["All", "Evo", "Hot", "Upcoming", "Classic"]
RARITIES = ["All", "Common", "Rare", "Epic", "Mythic", "Artifact"]

_CATALOG = None
_CATALOG_MTIME = 0


def _thumb_url(emote_id):
    """Public API URL for the emote icon/logo (config.json emote_api)."""
    template = config.get_settings().get("emote_api") or config.DEFAULT_SETTINGS["emote_api"]
    return str(template).replace("{id}", str(emote_id)).replace("{query}", str(emote_id))


def load_catalog(force=False):
    global _CATALOG, _CATALOG_MTIME
    path = os.path.join(config.ROOT, "emotes.json")
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        mtime = 0
    if not force and _CATALOG is not None and mtime == _CATALOG_MTIME:
        return _CATALOG
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh) or {}
    except Exception:
        raw = {}
    items = []
    for key, info in raw.items():
        if key.startswith("_") or not isinstance(info, dict):
            continue
        emote_id = str(info.get("id", "")).strip()
        if not emote_id.isdigit():
            continue
        name = str(info.get("name", f"emote {key}")).strip()
        items.append({
            "num": str(key) if str(key).isdigit() else "",
            "id": emote_id,
            "name": name,
            "named": not name.lower().startswith("emote_"),
            "category": str(info.get("category", "Classic") or "Classic"),
            "rarity": str(info.get("rarity", "") or ""),
            "verified": bool(info.get("verified", False)),
            "thumb": f"/api/emote-thumb/{emote_id}",
            "icon_url": _thumb_url(info.get("icon") or emote_id),
        })
    items.sort(key=lambda x: (int(x["num"]) if x["num"].isdigit() else 10 ** 6, x["id"]))
    _CATALOG = items
    _CATALOG_MTIME = mtime
    return _CATALOG


def lookup_emote(query):
    """Find an emote by numeric id, catalog number, or name/alias."""
    q = str(query or "").strip().lower()
    if not q:
        return None
    for item in load_catalog():
        if q == item["id"] or (item["num"] and q == item["num"]) or q == item["name"].lower():
            return item
    if q in ALIASES:
        target = ALIASES[q]
        for item in load_catalog():
            if item["id"] == target:
                return dict(item, alias=q)
        return {
            "num": "", "id": target, "name": q, "named": True,
            "category": "Classic", "rarity": "", "verified": True,
            "thumb": f"/api/emote-thumb/{target}", "icon_url": _thumb_url(target), "alias": q,
        }
    return None


def _fallback_svg(emote_id, label=""):
    """Deterministic local SVG logo when the public icon API is unreachable/404."""
    h = 0
    for ch in str(emote_id):
        h = (h * 31 + ord(ch)) % 360
    h2 = (h + 55) % 360
    short = str(emote_id)[-4:] if len(str(emote_id)) > 4 else str(emote_id)
    text = re.sub(r"[^\w\s]", "", (label or "FF"))[:12].strip() or "EMOTE"
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120">'
        f'<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
        f'<stop offset="0" stop-color="hsl({h},78%,46%)"/>'
        f'<stop offset="1" stop-color="hsl({h2},82%,28%)"/></linearGradient></defs>'
        f'<rect width="120" height="120" rx="24" fill="url(#g)"/>'
        f'<circle cx="60" cy="52" r="33" fill="rgba(255,255,255,.14)"/>'
        f'<text x="60" y="58" text-anchor="middle" font-family="sans-serif" font-weight="800" '
        f'font-size="22" fill="#fff">{short}</text>'
        f'<text x="60" y="101" text-anchor="middle" font-family="sans-serif" font-weight="700" '
        f'font-size="11" fill="rgba(255,255,255,.9)">{text}</text></svg>'
    ).encode("utf-8")


async def fetch_emote_thumb(emote_id):
    """Fetch emote logo/thumbnail from the configured public API (cached on disk)."""
    emote_id = str(emote_id or "").strip()
    if not emote_id.isdigit() or not (8 <= len(emote_id) <= 12):
        return "image/svg+xml", _fallback_svg(emote_id or "0")
    cache = os.path.join(config.THUMB_CACHE, f"{emote_id}.png")
    try:
        if os.path.exists(cache) and os.path.getsize(cache) > 100:
            with open(cache, "rb") as fh:
                return "image/png", fh.read()
    except OSError:
        pass

    url = _thumb_url(emote_id)
    try:
        timeout = aiohttp.ClientTimeout(total=8)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url, ssl=False, headers={"User-Agent": "JihadEmote/1.0"}) as resp:
                if resp.status == 200:
                    data = await resp.read()
                    img_type = ""
                    if data[:8] == b"\x89PNG\r\n\x1a\n":
                        img_type = "image/png"
                    elif data[:2] == b"\xff\xd8":
                        img_type = "image/jpeg"
                    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
                        img_type = "image/webp"
                    if img_type:
                        try:
                            os.makedirs(config.THUMB_CACHE, exist_ok=True)
                            with open(cache, "wb") as fh:
                                fh.write(data)
                        except OSError:
                            pass
                        return img_type, data
    except Exception:
        pass
    item = next((x for x in load_catalog() if x["id"] == emote_id), None)
    return "image/svg+xml", _fallback_svg(emote_id, item["name"] if item else "")


def _extract_info(data):
    """Normalize public info API response into a tidy card object."""
    if not isinstance(data, dict):
        return {"raw": data}
    basic = data.get("basicInfo") or {}
    captain = data.get("captainBasicInfo") or {}
    clan = data.get("clanBasicInfo") or {}
    pet = data.get("petInfo") or {}
    social = data.get("socialInfo") or {}
    credit = data.get("creditScoreInfo") or {}
    main = captain if captain.get("nickname") else basic
    return {
        "nickname": main.get("nickname") or basic.get("nickname") or "",
        "uid": str(main.get("accountId") or basic.get("accountId") or ""),
        "level": main.get("level") or basic.get("level") or "",
        "likes": main.get("liked") or basic.get("liked") or "",
        "region": main.get("region") or basic.get("region") or "",
        "avatar": main.get("avatarId") or basic.get("avatarId") or "",
        "guild": clan.get("clanName") or "",
        "guild_id": clan.get("clanId") or "",
        "guild_members": clan.get("memberNum") or "",
        "pet": pet.get("name") or "",
        "credit": credit.get("creditScore") or "",
        "bio": social.get("signature") or "",
        "raw_keys": list(data.keys()),
    }


async def fetch_player_info(uid, url_template=None):
    uid = str(uid or "").strip()
    if not uid.isdigit() or len(uid) < 6:
        return {"ok": False, "error": "Valid numeric UID dite hobe"}
    settings = config.get_settings()
    template = url_template or settings.get("info_api") or config.DEFAULT_SETTINGS["info_api"]
    url = template.replace("{uid}", uid)
    now = time.time()
    cached = _INFO_CACHE.get((url, uid))
    if cached and now - cached[0] < TTL_INFO:
        return {"ok": True, "cached": True, "source": url, "data": cached[1]}

    try:
        timeout = aiohttp.ClientTimeout(total=12)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url, ssl=False, headers={"User-Agent": "JihadEmote/1.0"}) as resp:
                if resp.status != 200:
                    try:
                        err_body = await resp.json(content_type=None)
                        detail = err_body.get("error") or err_body.get("message") or str(err_body)[:160]
                    except Exception:
                        detail = f"HTTP {resp.status}"
                    return {"ok": False, "error": f"Public info API: {detail}", "source": url}
                try:
                    data = await resp.json(content_type=None)
                except Exception:
                    text = await resp.text()
                    return {"ok": False, "error": "API JSON response na", "preview": text[:200], "source": url}
        summary = _extract_info(data)
        result = {"ok": True, "cached": False, "source": url, "data": summary}
        _INFO_CACHE[(url, uid)] = (now, summary)
        return result
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:180], "source": url}


async def fetch_public_emote_info(query, url_template=None):
    """Optional configurable public emote catalog API + verified local catalog."""
    settings = config.get_settings()
    template = url_template or settings.get("emote_catalog_api") or ""
    local = lookup_emote(query)
    result = {
        "ok": bool(local),
        "local": local,
        "remote": None,
        "thumb": local["thumb"] if local else "",
        "icon_url": local["icon_url"] if local else _thumb_url(query),
        "source": "verified local catalog",
    }
    if not template:
        return result
    url = template.replace("{id}", str(query)).replace("{query}", str(query))
    now = time.time()
    cached = _EMOTE_API_CACHE.get(url)
    if cached and now - cached[0] < TTL_EMOTE:
        result["remote"] = cached[1]
        result["cached"] = True
        result["source"] = url
        return result
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
            async with session.get(url, ssl=False) as resp:
                data = await resp.json(content_type=None) if resp.status == 200 else None
        if data is not None:
            _EMOTE_API_CACHE[url] = (now, data)
            result["ok"] = True
            result["remote"] = data
            result["source"] = url
            if isinstance(data, dict):
                for k in ("thumb", "thumbnail", "image", "icon", "logo"):
                    if data.get(k):
                        result["thumb"] = data[k]
                        break
    except Exception as exc:
        result["error"] = str(exc)[:160]
    return result
