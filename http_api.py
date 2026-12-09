"""Plain HTTP (REST) endpoints, used for everything that is NOT real-time.

Real-time chat runs over the WebSocket (ws_handler.py). One-off requests use
ordinary HTTP with JSON bodies:

    POST /api/register     {username, password}   -> {token, username}
    POST /api/login        {username, password}   -> {token, username}
    POST /api/logout                               (needs token)
    GET  /api/me                                   (needs token) -> {username}
    GET  /api/users                                (needs token) -> {users:[{username, online}]}
    GET  /api/groups                               (needs token) -> {groups:[...]}
    POST /api/groups       {name, members:[...]}   (needs token) -> group
    GET  /api/metrics                              live statistics for the dashboard
    GET  /api/server-info                          the address phones should open + QR code

"needs token" = header  Authorization: Bearer <token>
"""

import io
import json

import segno
from aiohttp import web

from . import auth
from .context import DB, HUB, METRICS, SERVER_URL


# ------------------------------------------------------------- helpers

def _fail(status_class, text):
    """Build an HTTP error whose body is JSON: {"error": "..."}."""
    return status_class(text=json.dumps({"error": text}), content_type="application/json")


async def _read_json(request):
    try:
        data = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise _fail(web.HTTPBadRequest, "Request body must be JSON")
    if not isinstance(data, dict):
        raise _fail(web.HTTPBadRequest, "Request body must be a JSON object")
    return data


def _token_from(request):
    header = request.headers.get("Authorization", "")
    return header[7:].strip() if header.startswith("Bearer ") else ""


def _current_user(request):
    username = request.app[DB].user_for_token(_token_from(request)) if _token_from(request) else None
    if username is None:
        raise _fail(web.HTTPUnauthorized, "Please log in again")
    return username


def _start_session(db, username):
    token = auth.new_token()
    db.create_session(token, username)
    return web.json_response({"token": token, "username": username})


# ------------------------------------------------------------- accounts

async def register(request):
    db = request.app[DB]
    data = await _read_json(request)
    username = auth.normalize_username(data.get("username"))
    password = data.get("password")
    problem = auth.username_problem(username) or auth.password_problem(password)
    if problem:
        raise _fail(web.HTTPBadRequest, problem)
    salt, pw_hash = auth.hash_password(password)
    if not db.create_user(username, pw_hash, salt):
        raise _fail(web.HTTPConflict, "That username is already taken")
    return _start_session(db, username)


async def login(request):
    db = request.app[DB]
    data = await _read_json(request)
    username = auth.normalize_username(data.get("username"))
    password = data.get("password") or ""
    user = db.get_user(username)
    if user is None or not auth.verify_password(password, user["salt"], user["pw_hash"]):
        raise _fail(web.HTTPUnauthorized, "Wrong username or password")
    return _start_session(db, username)


async def logout(request):
    token = _token_from(request)
    if token:
        request.app[DB].delete_session(token)
    return web.json_response({"ok": True})


async def me(request):
    return web.json_response({"username": _current_user(request)})


# ------------------------------------------------------------- directory

async def users(request):
    _current_user(request)
    online = set(request.app[HUB].online_users())
    names = request.app[DB].list_usernames()
    return web.json_response({"users": [{"username": n, "online": n in online} for n in names]})


async def list_groups(request):
    username = _current_user(request)
    return web.json_response({"groups": request.app[DB].groups_for_user(username)})


async def create_group(request):
    db, hub = request.app[DB], request.app[HUB]
    username = _current_user(request)
    data = await _read_json(request)
    name = str(data.get("name") or "").strip()
    members = data.get("members") or []
    if not 1 <= len(name) <= 40:
        raise _fail(web.HTTPBadRequest, "Group name must be 1-40 characters")
    if not isinstance(members, list) or not all(isinstance(m, str) for m in members):
        raise _fail(web.HTTPBadRequest, "Members must be a list of usernames")
    members = {auth.normalize_username(m) for m in members} | {username}
    unknown = sorted(m for m in members if not db.user_exists(m))
    if unknown:
        raise _fail(web.HTTPBadRequest, f"Unknown user(s): {', '.join(unknown)}")
    if len(members) < 2:
        raise _fail(web.HTTPBadRequest, "Pick at least one other member")
    group = db.create_group(name, username, members)
    await hub.notify_group_added(group)   # members' phones learn about it instantly
    return web.json_response(group)


# ------------------------------------------------------------- monitoring

async def metrics(request):
    hub, db = request.app[HUB], request.app[DB]
    snapshot = request.app[METRICS].snapshot(
        clients=hub.clients_info(),
        online_users=hub.online_users(),
        stored_messages=db.message_count(),
    )
    return web.json_response(snapshot)


async def server_info(request):
    url = request.app[SERVER_URL]
    buffer = io.BytesIO()
    segno.make(url, error="m").save(
        buffer, kind="svg", scale=5, border=2, dark="#1c1c1e", light="#ffffff", xmldecl=False,
    )
    return web.json_response({"url": url, "qr_svg": buffer.getvalue().decode("utf-8")})


def setup_routes(app):
    app.router.add_post("/api/register", register)
    app.router.add_post("/api/login", login)
    app.router.add_post("/api/logout", logout)
    app.router.add_get("/api/me", me)
    app.router.add_get("/api/users", users)
    app.router.add_get("/api/groups", list_groups)
    app.router.add_post("/api/groups", create_group)
    app.router.add_get("/api/metrics", metrics)
    app.router.add_get("/api/server-info", server_info)
