"""Typed keys for the shared objects stored on the aiohttp Application.

Request handlers reach the database, hub and metrics with e.g.
`request.app[HUB]`. Using typed AppKeys (instead of plain strings) is the
style aiohttp recommends.
"""

from aiohttp import web

from .chat_hub import ChatHub
from .database import Database
from .metrics import Metrics

DB = web.AppKey("db", Database)
HUB = web.AppKey("hub", ChatHub)
METRICS = web.AppKey("metrics", Metrics)
SERVER_URL = web.AppKey("server_url", str)
