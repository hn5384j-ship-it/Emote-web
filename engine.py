"""Always-online random guest pool (guest.txt) + reliable emote job (join -> emote -> leave)."""
import asyncio
import json
import os
import random
import sys
import time

import config

if config.CORE_DIR not in sys.path:
    sys.path.insert(0, config.CORE_DIR)

os.chdir(config.ROOT)  # bot_core loads emotes.json / spam_targets.json from cwd
import core as login_engine  # noqa: E402
import bot_core as ob56  # noqa: E402
from xC4 import DeCode_PackEt  # noqa: E402


def _log(msg):
    print(f"[{config.stamp()}] [JihadEmote] {msg}", flush=True)


# Remember which emote packet variant worked for each region across jobs.
WORKING_VARIANT = {}


def _packet_type(region):
    r = str(region or "BD").lower()
    if r == "ind":
        return "0514"
    if r == "bd":
        return "0519"
    return "0515"


async def build_emote_packet(target_uid, emote_id, key, iv, region, variant=0):
    """Build emote packet with fallback variants for servers that reject one format.

    Variant strategy:
      v0: base 804266880, slot 909000001, region packet type (BD=0519, IND=0514, else 0515)
      v1: base 804266360, slot 909000001, region packet type
      v2: base 804266880, slot 909000001, generic 0515
      v3: base 804266360, slot 909000001, generic 0515
      v4+: base 804266880, slot = actual emote id (fallback shape)
    """
    # Primary shape used by working bots: slot 909000001 + actual emote in field 5.3
    if variant < 4:
        base_id = 804266880 if variant % 2 == 0 else 804266360
        slot_id = 909000001
        pkt_type = _packet_type(region) if variant in (0, 1) else "0515"
    else:
        base_id = 804266880
        slot_id = int(emote_id)
        pkt_type = _packet_type(region)

    fields = {
        1: 21,
        2: {
            1: base_id,
            2: slot_id,
            5: {1: int(target_uid), 3: int(emote_id)},
        },
    }
    return await ob56.GeneRaTePk((await ob56.CrEaTe_ProTo(fields)).hex(), pkt_type, key, iv)


class GuestSession:
    """One logged-in guest account with a live OB56 TCP connection."""

    def __init__(self, uid, password, region="BD", rotate_seconds=5400):
        self.uid = str(uid).strip()
        self.password = str(password).strip()
        self.region = str(region or "BD").strip().upper()
        self.rotate_seconds = float(rotate_seconds)
        self.reader = None
        self.writer = None
        self.key = None
        self.iv = None
        self.login_result = None
        self.ka_task = None
        self.reader_task = None
        self.send_lock = asyncio.Lock()
        self.invites = asyncio.Queue()
        self.connected_at = 0
        self.rotate_at = 0
        self.variant = None

    @property
    def bot_uid(self):
        return (self.login_result or {}).get("bot_uid", self.uid)

    @property
    def account_name(self):
        return (self.login_result or {}).get("account_name", "")

    @property
    def alive(self):
        return bool(self.writer and not self.writer.is_closing() and self.reader_task and not self.reader_task.done())

    async def connect(self):
        result = await login_engine.do_login(self.uid, self.password, self.region)
        if not result:
            raise RuntimeError("Login failed (OAuth / MajorLogin / GetLoginData)")

        self.login_result = result
        self.key = ob56._to_bytes_key(result["key"])
        self.iv = ob56._to_bytes_key(result["iv"])
        self.region = (result.get("region") or self.region).upper()
        self.connected_at = time.time()
        # Spread 90-minute rotations randomly across a window so not all guests drop together.
        jitter = random.uniform(0, min(300, self.rotate_seconds * 0.05)) if self.rotate_seconds > 0 else 0
        self.rotate_at = self.connected_at + self.rotate_seconds + jitter

        auth_token, _ = ob56.build_ob56_online_auth(
            int(result["bot_uid"]), result["token"],
            int(result["timestamp"]), self.key, self.iv, self.region
        )
        reader, writer = await asyncio.open_connection(
            result["online_ip"], int(result["online_port"])
        )
        writer.write(auth_token)
        await writer.drain()

        self.reader, self.writer = reader, writer
        self.ka_task = asyncio.create_task(ob56._keepalive_loop(writer, self.region, 3.0))
        self.reader_task = asyncio.create_task(self._reader_loop())
        return result

    async def send(self, packet):
        if not packet:
            raise RuntimeError("Empty packet generated")
        async with self.send_lock:
            if not self.writer or self.writer.is_closing():
                raise RuntimeError("TCP offline")
            self.writer.write(packet)
            await self.writer.drain()

    async def _reader_loop(self):
        try:
            while True:
                data = await self.reader.read(9999)
                if not data:
                    break
                hex_data = data.hex()
                # Auto-accept squad invites from the game server
                if hex_data.startswith("0500") and len(hex_data) > 20:
                    try:
                        packet_json = json.loads(await DeCode_PackEt(hex_data[10:]))
                        f5 = packet_json.get("5", {}).get("data", {})
                        if "1" in f5 and "8" in f5:
                            owner = f5["1"]["data"]
                            code = f5["8"]["data"]
                            await self.invites.put((owner, code))
                            pkt = await ob56.SKANHAIYAAccepted(
                                owner, code, self.key, self.iv, self.region
                            )
                            if pkt:
                                await self.send(pkt)
                    except Exception:
                        pass
        except asyncio.CancelledError:
            return
        except Exception:
            return
        finally:
            await self.close()

    async def close(self):
        if self.ka_task:
            self.ka_task.cancel()
            self.ka_task = None
        if self.reader_task and asyncio.current_task() is not self.reader_task:
            self.reader_task.cancel()
            self.reader_task = None
        if self.writer:
            try:
                self.writer.close()
                await asyncio.wait_for(self.writer.wait_closed(), timeout=1.0)
            except Exception:
                pass
            self.writer = None
        self.reader = None

    async def _send_emote_reliable(self, target_uid, emote_id, settings, step):
        """Try known-good packet variant first, then fallback formats on failure."""
        variants = 5 if settings.get("emote_variants", True) else 1
        start_variant = self.variant
        if start_variant is None:
            start_variant = WORKING_VARIANT.get(self.region, 0)
        order = [(start_variant + i) % variants for i in range(variants)]
        last_err = "packet failed"
        for v in order:
            try:
                if not self.alive:
                    await self.connect()
                pkt = await build_emote_packet(target_uid, emote_id, self.key, self.iv, self.region, v)
                await self.send(pkt)
                # small burst repeat improves delivery on flaky squad sync
                await asyncio.sleep(0.08)
                await self.send(pkt)
                self.variant = v
                WORKING_VARIANT[self.region] = v
                return True
            except Exception as exc:
                last_err = str(exc)[:160]
                await self.close()
        step("emote", "error", f"target={target_uid} emote={emote_id} variant_fail={last_err}")
        raise RuntimeError(f"Emote send failed: {last_err}")

    async def run_emote_job(
        self, team_code, target_uids, emote_id, repeats=3,
        join_method="original", join_wait=1.2, emote_delay=0.2,
        emote_variants=True,
    ):
        steps = []
        settings = {"emote_variants": emote_variants}

        def step(name, status, detail=""):
            steps.append({"step": name, "status": status, "detail": str(detail)[:200], "at": config.stamp()})

        uids = [str(u).strip() for u in target_uids if str(u).strip()]
        if not self.alive:
            await self.connect()
        step("login", "ok", f"bot={self.bot_uid} region={self.region}")

        # 1) Leave any previous squad so the join starts clean
        try:
            await self.send(await ob56.ExiT(None, self.key, self.iv))
            await asyncio.sleep(0.2)
        except Exception:
            pass

        # 2) Join squad with team code (original method + generated fallback)
        try:
            join_packets = []
            if join_method in ("original", "both"):
                join_packets.append(await ob56.JoinSq_original(str(team_code), self.key, self.iv))
            if join_method in ("gen", "both"):
                join_packets.append(await ob56.GenJoinSquadsPacket(str(team_code), self.key, self.iv))
            # send join packets twice (some servers miss first)
            for _ in range(2):
                for pkt in join_packets:
                    await self.send(pkt)
                    await asyncio.sleep(0.12)
            step("join", "ok", f"team_code={team_code} method={join_method}")
        except Exception as exc:
            step("join", "error", exc)
            raise RuntimeError(f"Join packet failed: {exc}") from exc

        # Give the server time to place the bot in squad; accept any pending invites.
        deadline = time.time() + max(0.6, float(join_wait))
        accepted = 0
        while time.time() < deadline:
            try:
                owner, code = self.invites.get_nowait()
                ack = await ob56.SKANHAIYAAccepted(owner, code, self.key, self.iv, self.region)
                if ack:
                    await self.send(ack)
                    accepted += 1
            except asyncio.QueueEmpty:
                await asyncio.sleep(0.05)
            except Exception:
                break
        if accepted:
            step("invite_accept", "ok", f"accepted={accepted}")
        # extra settle time so squad state is ready before emote packets
        await asyncio.sleep(0.35)

        # 3) Send emote to ALL target UIDs; always leave squad afterwards.
        sent = 0
        try:
            await asyncio.sleep(0.25)
            for r in range(int(repeats)):
                for uid in uids:
                    await self._send_emote_reliable(uid, emote_id, settings, step)
                    sent += 1
                    await asyncio.sleep(max(0.08, float(emote_delay)))
                # small pause between repeat rounds
                if r < int(repeats) - 1:
                    await asyncio.sleep(0.18)
            step("emote", "ok", f"targets={','.join(uids)} emote={emote_id} times={sent} variant={self.variant}")
            return {"ok": True, "steps": steps, "sent": sent}
        except Exception as exc:
            if not any(s["step"] == "emote" and s["status"] == "error" for s in steps):
                step("emote", "error", exc)
            raise RuntimeError(f"Emote packet failed: {exc}") from exc
        finally:
            try:
                await self.send(await ob56.ExiT(None, self.key, self.iv))
                step("leave", "ok", "left squad")
            except Exception as exc:
                step("leave", "error", exc)


class GuestPool:
    """Always-online random pool loaded from guest.txt with a 90-minute reconnect cycle."""

    def __init__(self):
        self.guests = []
        self.states = {}
        self._mtime = 0
        self._loaded = False
        self._invalid = []
        self.lock = asyncio.Lock()
        self.login_sem = asyncio.Semaphore(4)
        self.rotations = 0
        self._online_task = None
        self.reload()

    @staticmethod
    def _key(rec):
        return str(rec.get("uid", "")).strip()

    def reload(self):
        mtime = config.guest_file_mtime()
        if self._loaded and mtime == self._mtime:
            return False
        records, invalid = config.load_guest_file()
        old_sessions = {}
        for g in self.guests:
            uid = self._key(g)
            st = self.states.get(uid) or {}
            if st.get("session"):
                old_sessions[uid] = st["session"]
        known = {self._key(r) for r in records}
        for uid, sess in old_sessions.items():
            if uid not in known and sess:
                asyncio.create_task(sess.close())
        self.guests = records
        self._invalid = invalid
        self._mtime = mtime
        self._loaded = True
        self.states = {}
        for rec in records:
            uid = self._key(rec)
            sess = old_sessions.get(uid)
            if sess and not sess.alive:
                asyncio.create_task(sess.close())
                sess = None
            self.states[uid] = {
                "session": sess,
                "busy": False,
                "connecting": False,
                "error": "",
                "last_used": 0,
                "jobs": 0,
                "retry_at": 0,
                "rotate_at": sess.rotate_at if sess else 0,
            }
        s = config.get_settings()
        self.login_sem = asyncio.Semaphore(max(1, int(s["max_concurrent_logins"])))
        _log(f"guest.txt loaded: {len(records)} guest accounts" + (f" ({len(invalid)} invalid lines)" if invalid else ""))
        return True

    def _rotate_seconds(self):
        s = config.get_settings()
        return max(0, float(s.get("rotate_minutes", 90)) * 60)

    def status(self):
        self.reload()
        online = sum(1 for st in self.states.values() if st["session"] and st["session"].alive)
        now = time.time()
        next_in = 0
        rotate_at = [st["rotate_at"] for st in self.states.values() if st["rotate_at"] > now]
        if rotate_at:
            next_in = round(min(rotate_at) - now)
        return {
            "total": len(self.guests),
            "online": online,
            "busy": sum(1 for st in self.states.values() if st["busy"]),
            "connecting": sum(1 for st in self.states.values() if st["connecting"]),
            "cooling": sum(1 for st in self.states.values() if st["error"] and now < st["retry_at"]),
            "errors": sum(1 for st in self.states.values() if st["error"]),
            "invalid_lines": len(self._invalid),
            "rotations": self.rotations,
            "next_rotation_in": next_in,
            "rotate_minutes": round(self._rotate_seconds() / 60),
        }

    async def _ensure_session(self, rec, st):
        if st["session"] and st["session"].alive:
            return st["session"]
        async with self.login_sem:
            if st["session"] and st["session"].alive:
                return st["session"]
            # Re-check after waiting on semaphore that the account still exists
            if self._key(rec) not in self.states:
                return None
            st["connecting"] = True
            st["error"] = ""
            try:
                sess = st["session"]
                if sess:
                    await sess.close()
                sess = GuestSession(self._key(rec), rec.get("pass", ""), rec.get("region", "BD"), self._rotate_seconds())
                await sess.connect()
                st["session"] = sess
                st["rotate_at"] = sess.rotate_at
                st["retry_at"] = 0
                st["error"] = ""
                _log(f"guest {self._key(rec)} online ({sess.account_name})")
                return sess
            except Exception as exc:
                st["error"] = str(exc)[:180]
                st["retry_at"] = time.time() + random.uniform(20, 45)
                if st["session"]:
                    await st["session"].close()
                    st["session"] = None
                raise
            finally:
                st["connecting"] = False

    async def _online_loop(self):
        """Keep every guest online; every 90 min drop & reconnect expired sessions."""
        while True:
            try:
                self.reload()
                s = config.get_settings()
                now = time.time()
                rotate_sec = self._rotate_seconds()
                if s.get("auto_online", True):
                    # 90-minute offline -> online cycle for expired sessions
                    for uid, st in list(self.states.items()):
                        sess = st["session"]
                        if sess and rotate_sec > 0 and now >= st["rotate_at"] and now >= st["retry_at"] and not st["busy"]:
                            _log(f"guest {uid} 90-min rotation: offline -> reconnecting")
                            await sess.close()
                            st["session"] = None
                            st["rotate_at"] = 0
                            st["retry_at"] = now + min(random.uniform(1, 8), max(0.4, rotate_sec * 0.1))
                            self.rotations += 1
                    # Bring offline guests online with bounded concurrency
                    candidates = [
                        (rec, self.states[self._key(rec)])
                        for rec in self.guests
                        if self._key(rec) in self.states
                    ]
                    candidates = [
                        (rec, st) for rec, st in candidates
                        if not (st["session"] and st["session"].alive)
                        and not st["busy"] and not st["connecting"]
                        and now >= st["retry_at"]
                    ]
                    random.shuffle(candidates)
                    limit = max(1, int(s["max_concurrent_logins"]))
                    in_flight = sum(1 for st in self.states.values() if st["connecting"])
                    budget = max(0, limit - in_flight)
                    for rec, st in candidates[:budget]:
                        st["connecting"] = True  # claim before spawn to avoid duplicates
                        asyncio.create_task(self._connect_guarded(rec, st))
                await asyncio.sleep(2.5)
            except asyncio.CancelledError:
                return
            except Exception as exc:
                _log(f"online loop error: {exc}")
                await asyncio.sleep(3)

    async def _connect_guarded(self, rec, st):
        try:
            await self._ensure_session(rec, st)
        except Exception:
            pass

    def start(self):
        if not self._online_task or self._online_task.done():
            self._online_task = asyncio.create_task(self._online_loop())
            _log("always-online guest pool started (90-minute rotation)")

    async def send_emote(self, team_code, target_uids, emote_id, repeats=3):
        settings = config.get_settings()
        self.reload()
        if not self.guests:
            return {
                "ok": False,
                "error": "guest.txt-e kono uid:pass nei. guest.txt-e ek line-e ekta uid:pass likho.",
                "steps": [], "attempts": [],
            }

        # Random guest selection, preferring already-online non-busy sessions.
        online = []
        offline = []
        for rec in self.guests:
            uid = self._key(rec)
            st = self.states.get(uid)
            if not st or st["busy"] or st["connecting"]:
                continue
            if st["session"] and st["session"].alive and time.time() >= st["retry_at"]:
                online.append((rec, st))
            else:
                offline.append((rec, st))
        # If the pool is still warming up, wait briefly for at least one online guest.
        for _ in range(10):
            if online:
                break
            await asyncio.sleep(0.3)
            online = [
                (rec, self.states[self._key(rec)]) for rec in self.guests
                if self._key(rec) in self.states
                and not self.states[self._key(rec)]["busy"]
                and not self.states[self._key(rec)]["connecting"]
                and self.states[self._key(rec)]["session"]
                and self.states[self._key(rec)]["session"].alive
                and time.time() >= self.states[self._key(rec)]["retry_at"]
            ]
        random.shuffle(online)
        random.shuffle(offline)
        ordered = online + offline
        if not ordered:
            return {"ok": False, "error": "Shob guest ekhon busy — 2 second por again try koro.", "steps": [], "attempts": []}

        attempts = []
        start = time.time()
        idle_limit = int(settings.get("session_idle_seconds", 0) or 0)

        for rec, st in ordered[:min(3, len(ordered))]:
            uid = self._key(rec)
            async with self.lock:
                if st["busy"]:
                    attempts.append({"uid": uid, "status": "skipped", "error": "busy"})
                    continue
                st["busy"] = True
            try:
                sess = await self._ensure_session(rec, st)
                if not sess:
                    attempts.append({"uid": uid, "status": "skipped", "error": "removed"})
                    continue
                if idle_limit > 0 and st["last_used"] and time.time() - st["last_used"] > idle_limit:
                    await sess.close()
                    sess = await self._ensure_session(rec, st)
                job = await sess.run_emote_job(
                    team_code=team_code,
                    target_uids=target_uids,
                    emote_id=emote_id,
                    repeats=repeats,
                    join_method=settings["join_method"],
                    join_wait=float(settings["join_wait"]),
                    emote_delay=float(settings["emote_delay"]),
                    emote_variants=bool(settings.get("emote_variants", True)),
                )
                st["jobs"] += 1
                st["error"] = ""
                st["last_used"] = time.time()
                return {
                    "ok": True,
                    "bot_uid": sess.bot_uid,
                    "duration": round(time.time() - start, 2),
                    "steps": job["steps"],
                    "sent": job["sent"],
                    "attempts": attempts,
                }
            except Exception as exc:
                msg = str(exc)[:180]
                st["error"] = msg
                st["retry_at"] = time.time() + 15
                attempts.append({"uid": uid, "status": "failed", "error": msg})
                _log(f"job on {uid} failed: {msg}")
            finally:
                st["busy"] = False
                st["last_used"] = time.time()

        return {"ok": False, "error": "All attempted guests failed", "attempts": attempts, "steps": []}

    async def close_all(self):
        if self._online_task:
            self._online_task.cancel()
            self._online_task = None
        for st in self.states.values():
            if st["session"]:
                await st["session"].close()
                st["session"] = None
