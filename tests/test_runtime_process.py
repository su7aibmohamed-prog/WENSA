"""Runs the REAL `python -m app` process (polling loop, Redis FSM storage, scheduler, shutdown)
against a local fake Telegram Bot API server, then stops it with SIGTERM."""

import asyncio
import json
import os
import signal
import sys
import time
from pathlib import Path

from aiohttp import web
from redis.asyncio import Redis

ROOT = Path(__file__).resolve().parents[1]
USER_ID = 4242


def _update(uid: int, **payload):  # type: ignore[no-untyped-def]
    return {"update_id": uid, **payload}


def _user():  # type: ignore[no-untyped-def]
    return {"id": USER_ID, "is_bot": False, "first_name": "Runtime", "language_code": "ar"}


def _msg(mid: int, text: str):  # type: ignore[no-untyped-def]
    return {"message_id": mid, "date": int(time.time()), "chat": {"id": USER_ID, "type": "private"}, "from": _user(), "text": text}


async def test_real_process_polls_handles_updates_and_shuts_down(engine):
    calls: list[tuple[str, dict]] = []
    bot_msg = {"message_id": 500, "date": int(time.time()), "chat": {"id": USER_ID, "type": "private"},
               "from": {"id": 999, "is_bot": True, "first_name": "WENSA"}, "text": "x"}
    script = [
        [_update(1, message=_msg(1, "/start"))],
        [_update(2, callback_query={"id": "c1", "from": _user(), "chat_instance": "i", "data": "nav:confess", "message": bot_msg})],
        [_update(3, callback_query={"id": "c2", "from": _user(), "chat_instance": "i", "data": "cf:new:confession", "message": bot_msg})],
    ]

    async def handler(request: web.Request) -> web.Response:
        method = request.match_info["method"]
        data = dict(await request.post()) if request.can_read_body else {}
        calls.append((method, data))
        if method == "getMe":
            result: object = {"id": 999, "is_bot": True, "first_name": "WENSA", "username": "wensa_bot", **{
                f: False for f in ("can_join_groups", "can_read_all_group_messages", "supports_guest_queries",
                                   "supports_inline_queries", "needs_inline_query_location", "can_connect_to_business",
                                   "has_main_web_app", "has_topics_enabled", "allows_users_to_create_topics",
                                   "has_topic_sidebar", "can_manage_bots", "supports_join_request_queries")}}
        elif method == "getUpdates":
            if script:
                result = script.pop(0)
            else:
                await asyncio.sleep(0.5)
                result = []
        elif method in ("sendMessage", "editMessageText"):
            result = {**bot_msg, "message_id": 501, "text": data.get("text", "")}
        else:
            result = True
        return web.json_response({"ok": True, "result": result})

    app = web.Application()
    app.router.add_post("/bot{token}/{method}", handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]

    redis = Redis.from_url("redis://localhost:6379/14")
    await redis.flushdb()
    env = {**os.environ, "TELEGRAM_API_URL": f"http://127.0.0.1:{port}", "REDIS_URL": "redis://localhost:6379/14",
           "LOG_JSON": "true", "LOG_LEVEL": "INFO", "NO_PROXY": "127.0.0.1,localhost"}
    proc = await asyncio.create_subprocess_exec(sys.executable, "-m", "app", cwd=ROOT, env=env,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            texts_sent = [d.get("text", "") for m, d in calls if m in ("sendMessage", "editMessageText")]
            if any("مشاركة مجهولة" in t for t in texts_sent):
                break
            if proc.returncode is not None:
                break
            await asyncio.sleep(0.2)
        texts_sent = [d.get("text", "") for m, d in calls if m in ("sendMessage", "editMessageText")]
        if proc.returncode is not None:
            raise AssertionError((await proc.stdout.read()).decode()[-3000:])
        if not any("مشاركة مجهولة" in t for t in texts_sent):
            proc.send_signal(signal.SIGTERM)
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=20)
            raise AssertionError(f"calls={[m for m, _ in calls]}\nlog={out.decode()[-2500:]}")
        assert any("أهلاً بيك في وَنَسَة" in t for t in texts_sent), calls
        assert any("الفضفضة والاعترافات" in t for t in texts_sent)
        assert any("مشاركة مجهولة" in t for t in texts_sent)  # form opened
        assert "setMyCommands" in [m for m, _ in calls]
        # FSM state persisted in Redis (not memory)
        keys = [k.decode() for k in await redis.keys("wensa_fsm:*")]
        assert any(str(USER_ID) in k and k.endswith(":state") for k in keys), keys
        state = await redis.get(next(k for k in keys if k.endswith(":state")))
        assert state and b"FormStates:filling" in state
        proc.send_signal(signal.SIGTERM)
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=20)
        log = out.decode()
        assert proc.returncode == 0, log
        events = [json.loads(line).get("event") for line in log.splitlines() if line.startswith("{")]
        assert "startup.ok" in events and "shutdown.done" in events
        assert "TEST_TOKEN" not in log  # bot token never logged
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
        await redis.flushdb()
        await redis.aclose()
        await runner.cleanup()
