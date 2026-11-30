"""Bearer-token auth for the API and the live WebSocket (P6-03, ARCHITECTURE §11).

``FLEET_API_TOKENS="alice:tok1,bob:tok2"`` → every ``/api/*`` and ``/ws/*`` request needs ``Authorization: Bearer``
(WebSocket: ``?token=``, browsers cannot set headers there). The token's owner becomes the *actor* recorded in the
audit trail, so who-did-what never depends on what the client claims. No tokens configured = open (dev only).
"""

import hmac
import json
from urllib.parse import parse_qs

from starlette.types import ASGIApp, Receive, Scope, Send

PROTECTED = ("/api/", "/ws/")


def parse_tokens(spec: str) -> dict[str, str]:
    out = {}
    for item in filter(None, (x.strip() for x in spec.split(","))):
        actor, _, token = item.partition(":")
        if not actor or not token:
            raise ValueError(f"bad FLEET_API_TOKENS entry {item!r}; expected actor:token")
        out[token] = actor
    return out


class TokenAuth:
    def __init__(self, app: ASGIApp, tokens: dict[str, str]) -> None:
        self.app, self.tokens = app, tokens

    def _actor(self, scope: Scope) -> str | None:
        headers = dict(scope.get("headers") or [])
        token = ""
        auth = headers.get(b"authorization", b"").decode()
        if auth.lower().startswith("bearer "):
            token = auth[7:].strip()
        if not token:
            token = (parse_qs(scope.get("query_string", b"").decode()).get("token") or [""])[0]
        for known, actor in self.tokens.items():  # constant-time compare
            if token and hmac.compare_digest(token, known):
                return actor
        return None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket") or not self.tokens or not scope["path"].startswith(PROTECTED):
            await self.app(scope, receive, send)
            return
        actor = self._actor(scope)
        if actor is None:
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 4401})
                return
            body = json.dumps({"detail": "missing or invalid token"}).encode()
            await send(
                {
                    "type": "http.response.start",
                    "status": 401,
                    "headers": [(b"content-type", b"application/json"), (b"www-authenticate", b"Bearer")],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return
        scope.setdefault("state", {})["actor"] = actor
        await self.app(scope, receive, send)


def actor_of(request_state: object, fallback: str) -> str:
    return str(getattr(request_state, "actor", None) or fallback)
