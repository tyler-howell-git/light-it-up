import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.demo import DemoClient
from app.lights import Light
from app.main import create_app
from app.tuya import TuyaClient, TuyaError, sign

HEADERS = {"X-Geeni-Client": "test"}


@pytest.fixture
def client(tmp_path):
    settings = Settings("YOUR_ID", "YOUR_SECRET", "https://example.invalid",
                        tmp_path / "db.sqlite", ["testserver"])
    with TestClient(create_app(settings), headers=HEADERS) as test_client:
        yield test_client


def light_state(client, device_id):
    lights = client.get("/api/state").json()["lights"]
    return next(x for x in lights if x["id"] == device_id)


def test_rooms_lifecycle(client):
    room = client.post("/api/rooms", json={"name": " Bedroom "}).json()
    assert room["name"] == "Bedroom"
    assert client.post("/api/rooms", json={"name": "bedroom"}).status_code == 409
    assert client.patch("/api/lights/demo-1", json={"room_id": room["id"]}).status_code == 204
    assert light_state(client, "demo-1")["room_id"] == room["id"]
    # Renaming a light keeps its room.
    client.patch("/api/lights/demo-1", json={"name": "Big Light"})
    assert light_state(client, "demo-1")["room_id"] == room["id"]
    assert client.delete(f"/api/rooms/{room['id']}").status_code == 204
    assert light_state(client, "demo-1")["room_id"] is None
    assert light_state(client, "demo-1")["name"] == "Big Light"


def test_control_light_and_room(client):
    room = client.post("/api/rooms", json={"name": "Den"}).json()
    for device_id in ("demo-2", "demo-4"):
        client.patch(f"/api/lights/{device_id}", json={"room_id": room["id"]})
    response = client.post(f"/api/rooms/{room['id']}/control",
                           json={"on": True, "brightness": 40})
    assert response.json() == {"failures": []}  # offline demo-4 is skipped
    state = light_state(client, "demo-2")
    assert (state["on"], state["brightness"]) == (True, 40)

    client.post("/api/lights/demo-2/control", json={"color": {"h": 120, "s": 50}})
    state = light_state(client, "demo-2")
    assert state["mode"] == "colour"
    assert state["color"] == {"h": 120, "s": 50}
    assert state["brightness"] == 40  # carried over from white mode

    client.post("/api/lights/demo-2/control", json={"temperature": 80})
    state = light_state(client, "demo-2")
    assert (state["mode"], state["temperature"]) == ("white", 80)


def test_offline_light_reports_failure(client):
    failures = client.post("/api/lights/demo-4/control", json={"on": True}).json()["failures"]
    assert failures[0]["id"] == "demo-4"


def test_validation_and_unknown_ids(client):
    assert client.post("/api/lights/demo-1/control", json={"brightness": 0}).status_code == 422
    assert client.post("/api/lights/nope/control", json={"on": True}).status_code == 404
    assert client.patch("/api/lights/demo-1", json={"room_id": 99}).status_code == 404
    assert client.post("/api/rooms/99/control", json={"on": True}).status_code == 404


def test_request_guards(client):
    del client.headers["X-Geeni-Client"]
    assert client.post("/api/all/control", json={"on": False}).status_code == 403
    assert client.get("/api/state", headers={"Host": "evil.example"}).status_code == 400
    assert client.get("/").status_code == 200


def test_v1_bulb_scaling():
    spec = {"functions": [
        {"code": "switch_led", "values": "{}"},
        {"code": "bright_value", "values": '{"min":25,"max":255}'},
        {"code": "colour_data", "values": "{}"},
        {"code": "work_mode", "values": "{}"},
    ]}
    light = Light({"id": "x", "status": [{"code": "work_mode", "value": "white"}]}, spec)
    assert light.commands(brightness=100) == [{"code": "bright_value", "value": 255}]
    assert light.commands(brightness=1) == [{"code": "bright_value", "value": 25}]
    colour = {c["code"]: c["value"] for c in light.commands(color={"h": 10, "s": 100})}
    assert colour == {"colour_data": {"h": 10, "s": 255, "v": 255}, "work_mode": "colour"}
    assert light.commands(temperature=50) == []  # unsupported


def test_signature_string_layout():
    """Token request layout as described in Tuya's signing docs."""
    result = sign("sec", "id", "", "1", "GET", "/v1.0/token?grant_type=1", b"")
    import hashlib, hmac
    empty = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    message = f"id1GET\n{empty}\n\n/v1.0/token?grant_type=1"
    assert result == hmac.new(b"sec", message.encode(), hashlib.sha256).hexdigest().upper()


def test_tuya_client_refreshes_token_and_paginates():
    calls = []

    def handler(request):
        calls.append(request.url.raw_path.decode())
        path = request.url.path
        if path == "/v1.0/token":
            return httpx.Response(200, json={"success": True, "result": {
                "access_token": f"tok{len(calls)}", "expire_time": 7200}})
        if len(calls) == 2:
            return httpx.Response(200, json={"success": False, "code": 1010, "msg": "expired"})
        more = "last_row_key" not in request.url.query.decode()
        return httpx.Response(200, json={"success": True, "result": {
            "devices": [{"id": str(len(calls))}], "has_more": more, "last_row_key": "abc"}})

    async def run():
        tuya = TuyaClient("id", "sec", "https://t.test", httpx.MockTransport(handler))
        devices = await tuya.list_devices()
        await tuya.close()
        return devices

    import asyncio
    assert len(asyncio.run(run())) == 2
    assert calls.count("/v1.0/token?grant_type=1") == 2
    assert calls[-1].endswith("?last_row_key=abc&size=100")
