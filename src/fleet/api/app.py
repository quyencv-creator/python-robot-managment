"""API + dashboard service (ARCHITECTURE §7.7). Routers are added by later tasks (tasks, operator commands)."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from fleet.api.auth import TokenAuth, parse_tokens
from fleet.api.hub import SnapshotHub
from fleet.api.kpis import router as kpis_router
from fleet.api.ratelimit import WriteRateLimit
from fleet.api.robots import router as robots_router
from fleet.api.tasks import router as tasks_router
from fleet.config import Settings, get_settings
from fleet.domain.grid import generate
from fleet.observability.logging import configure_logging
from fleet.observability.metrics import start_metrics_server
from fleet.storage.db import make_engine
from fleet.storage.repo import Repo

STATIC = Path(__file__).parent / "static"


def create_app(
    s: Settings, hub: SnapshotHub | None = None, start_hub: bool = True, repo: Repo | None = None
) -> FastAPI:
    hub = hub or SnapshotHub(f"http://{s.fleet_state_host}:{s.fleet_state_http_port}")
    wh = generate(s.map_width, s.map_height)
    engine = None if repo is not None else make_engine(s.pg_dsn)
    repo = repo or Repo(engine)  # type: ignore[arg-type]

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if start_hub:
            hub.start()
        yield
        await hub.stop()
        if engine is not None:
            await engine.dispose()

    app = FastAPI(title="fleet-api", lifespan=lifespan)
    app.state.hub, app.state.settings, app.state.repo, app.state.warehouse = hub, s, repo, wh
    app.add_middleware(WriteRateLimit, rate=s.api_write_rps, burst=s.api_write_burst)
    app.add_middleware(TokenAuth, tokens=parse_tokens(s.api_tokens))  # outermost: auth before rate limiting
    app.include_router(tasks_router)
    app.include_router(robots_router)
    app.include_router(kpis_router)

    @app.get("/api/map")
    def get_map() -> dict[str, Any]:
        return wh.to_dict()

    @app.get("/api/snapshot")
    def get_snapshot() -> dict[str, Any]:
        return hub.latest

    @app.websocket("/ws/snapshot")
    async def ws_snapshot(ws: WebSocket) -> None:
        await ws.accept()
        version = 0
        try:
            while True:
                version, snap = await hub.wait_newer(version)
                await ws.send_json(snap)
        except WebSocketDisconnect:
            return

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


def main() -> None:
    s = get_settings()
    configure_logging("api", s.log_level, s.log_json)
    start_metrics_server(s.metrics_port_base + 2)
    uvicorn.run(create_app(s), host="0.0.0.0", port=s.api_port, log_level="warning")
