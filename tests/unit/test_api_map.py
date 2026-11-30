from fastapi.testclient import TestClient

from fleet.api.app import create_app
from fleet.api.hub import SnapshotHub
from fleet.config import Settings


def test_map_index_and_websocket_snapshot() -> None:
    hub = SnapshotHub("http://unused")
    app = create_app(Settings(map_width=60, map_height=40), hub=hub, start_hub=False)
    with TestClient(app) as c:
        m = c.get("/api/map").json()
        assert m["width"] == 60 and m["blocked"] and m["stations"] and m["chargers"]
        assert "canvas" in c.get("/").text
        assert c.get("/static/console.js").status_code == 200
        snap = {"ts": 1.0, "counts": {"IDLE": 1}, "robots": [["r1", 3, 4, 90, "IDLE", "ONLINE", None, 0, False]]}
        with c.websocket_connect("/ws/snapshot") as ws:
            c.portal.call(hub.publish, snap)  # type: ignore[union-attr]
            assert ws.receive_json() == snap
