#!/usr/bin/env python3
"""Jihad Emote — always-online random guest bots, multi-UID emotes, no admin panel."""
import os
import re
import sys

from aiohttp import web

import config
sys.path.insert(0, config.ROOT)

import engine      # noqa: E402
import public_api  # noqa: E402

pool = engine.GuestPool()
HISTORY = []


def _history(entry):
    HISTORY.insert(0, entry)
    del HISTORY[80:]


# ---------- Pages ----------

async def index(request):
    return web.FileResponse(os.path.join(config.WEB_DIR, "index.html"))


# ---------- API ----------

async def api_emotes(request):
    q = request.query.get("q", "").strip().lower()
    category = request.query.get("category", "All").strip()
    rarity = request.query.get("rarity", "All").strip()
    only_named = request.query.get("named") == "1"
    only_verified = request.query.get("verified") == "1"
    items = public_api.load_catalog()
    if only_verified:
        items = [x for x in items if x["verified"]]
    if only_named:
        items = [x for x in items if x["named"]]
    if category and category.lower() != "all":
        items = [x for x in items if x["category"].lower() == category.lower()]
    if rarity and rarity.lower() != "all":
        items = [x for x in items if x["rarity"].lower() == rarity.lower()]
    if q:
        items = [
            x for x in items
            if q in x["name"].lower() or q in x["id"] or q in x["num"]
            or q in x["category"].lower() or q in x["rarity"].lower()
        ]
    return web.json_response({
        "ok": True,
        "total": len(public_api.load_catalog()),
        "count": len(items),
        "categories": public_api.CATEGORIES,
        "rarities": public_api.RARITIES,
        "emotes": items,
    })


async def api_emote_thumb(request):
    emote_id = request.match_info.get("id", "")
    content_type, data = await public_api.fetch_emote_thumb(emote_id)
    return web.Response(body=data, content_type=content_type, headers={"Cache-Control": "public, max-age=86400"})


async def api_emote_info(request):
    q = request.query.get("id") or request.query.get("q") or ""
    if not q:
        return web.json_response({"ok": False, "error": "id required"}, status=400)
    return web.json_response(await public_api.fetch_public_emote_info(q))


async def api_info(request):
    return web.json_response(await public_api.fetch_player_info(request.query.get("uid", "")))


async def api_status(request):
    st = pool.status()
    s = config.get_settings()
    return web.json_response({
        "ok": True,
        "guests": st,
        "online_workers": st["online"] + st["busy"],
        "info_api": s["info_api"],
        "emote_api": s["emote_api"],
        "rotate_minutes": s["rotate_minutes"],
        "auto_online": s["auto_online"],
    })


async def api_jobs(request):
    return web.json_response({"ok": True, "jobs": HISTORY})


def parse_target_uids(body):
    """Accept `uids` array or comma/space/newline separated `uid` string (max 5)."""
    raw = body.get("uids")
    if raw is None:
        raw = body.get("uid", "")
    if isinstance(raw, list):
        parts = []
        for item in raw:
            parts.extend(re.split(r"[\s,;|]+", str(item or "").strip()))
    else:
        parts = re.split(r"[\s,;|]+", str(raw or "").strip())
    uids = []
    for p in parts:
        p = str(p).strip()
        if p.isdigit() and len(p) >= 6 and p not in uids:
            uids.append(p)
    return uids[:5]


async def api_send(request):
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Invalid JSON"}, status=400)

    team_code = str(body.get("team_code", "")).strip()
    target_uids = parse_target_uids(body)
    emote = str(body.get("emote_id", "")).strip()
    repeats = body.get("repeats", config.get_settings()["default_repeats"])

    if not re.fullmatch(r"[A-Za-z0-9_-]{4,16}", team_code):
        return web.json_response({"ok": False, "error": "Sothik team code daw (4-16 letter/number)"}, status=400)
    if not target_uids:
        return web.json_response({"ok": False, "error": "Sothik target UID daw (6+ digit, comma diye 2-3 jon dite paro)"}, status=400)
    try:
        repeats = max(1, min(10, int(repeats)))
    except Exception:
        repeats = int(config.get_settings()["default_repeats"])

    lookup = public_api.lookup_emote(emote)
    if lookup:
        emote_id, emote_name = lookup["id"], lookup["name"]
        verified = lookup.get("verified", False)
    elif emote.isdigit() and 900000000 <= int(emote) <= 999999999:
        emote_id, emote_name, verified = emote, f"custom_{emote}", False
    else:
        return web.json_response({"ok": False, "error": "Emote select koro ba valid 9090xxxxx ID daw"}, status=400)

    result = await pool.send_emote(team_code, target_uids, emote_id, repeats)
    result.update({
        "time": config.stamp(),
        "team_code": team_code,
        "target_uid": ",".join(target_uids),
        "target_uids": target_uids,
        "emote_id": emote_id,
        "emote_name": emote_name,
        "verified": verified,
        "repeats": repeats,
    })
    _history(result)
    return web.json_response(result)


def make_app():
    app = web.Application(client_max_size=512 * 1024)
    app.router.add_get("/", index)
    app.router.add_get("/api/emotes", api_emotes)
    app.router.add_get("/api/emote-thumb/{id}", api_emote_thumb)
    app.router.add_get("/api/emote-info", api_emote_info)
    app.router.add_get("/api/info", api_info)
    app.router.add_get("/api/status", api_status)
    app.router.add_get("/api/jobs", api_jobs)
    app.router.add_post("/api/send", api_send)
    app.router.add_static("/static", config.WEB_DIR, show_index=False)

    async def on_startup(app):
        pool.start()

    async def on_cleanup(app):
        await pool.close_all()

    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)
    return app


def main():
    s = config.get_settings()
    host = os.environ.get("JIHAD_HOST", s.get("host", "127.0.0.1"))
    port = int(os.environ.get("JIHAD_PORT", s.get("port", 8787)))
    print("=" * 62)
    print("  JIHAD EMOTE  |  RANDOM GUEST POOL -> MULTI-UID EMOTE -> LEAVE")
    print(f"  Panel : http://{host}:{port}/")
    print(f"  Guests: guest.txt ({pool.status()['total']} accounts, always online)")
    print(f"  Rotation: every {s['rotate_minutes']} min (offline -> online)")
    print("=" * 62, flush=True)
    web.run_app(make_app(), host=host, port=port, print=None)


if __name__ == "__main__":
    main()
