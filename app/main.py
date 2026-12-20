"""HTTP API and static UI."""

import asyncio
import logging
import sqlite3
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StringConstraints
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .config import Settings, load_settings
from .demo import DemoClient
from .lights import Light, is_light
from .store import Store
from .tuya import TuyaClient, TuyaError

log = logging.getLogger("geeni")
STATIC_DIR = Path(__file__).parent / "static"
CACHE_SECONDS = 8  # limits API calls; the Tuya trial plan has a monthly quota
CLIENT_HEADER = "x-geeni-client"

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]


class RoomBody(BaseModel):
    name: Name


class LightBody(BaseModel):
    room_id: int | None = None
    name: Name | None = None


class ColorBody(BaseModel):
    h: int = Field(ge=0, le=360)
    s: int = Field(ge=0, le=100)


class ControlBody(BaseModel):
    on: bool | None = None
    brightness: int | None = Field(None, ge=1, le=100)
    color: ColorBody | None = None
    temperature: int | None = Field(None, ge=0, le=100)


class Hub:
    """Cached view of the lights plus command dispatch."""

    def __init__(self, client):
        self.client = client
        self._specs: dict[str, dict] = {}
        self._lights: dict[str, Light] = {}
        self._fetched = 0.0
        self._lock = asyncio.Lock()

    async def lights(self, refresh: bool = False) -> dict[str, Light]:
        async with self._lock:
            if refresh or time.monotonic() - self._fetched > CACHE_SECONDS:
                lights = {}
                for device in filter(is_light, await self.client.list_devices()):
                    device_id = device["id"]
                    if device_id not in self._specs:
                        self._specs[device_id] = await self.client.get_specification(device_id)
                    lights[device_id] = Light(device, self._specs[device_id])
                self._lights = lights
                self._fetched = time.monotonic()
            return self._lights

    async def control(self, ids: list[str], change: dict) -> list[dict]:
        """Send a change to several lights at once and report the ones that failed."""
        lights = await self.lights()

        async def one(light: Light) -> None:
            if not light.device.get("online"):
                raise TuyaError("light is offline")
            commands = light.commands(**change)
            if commands:
                await self.client.send_commands(light.device["id"], commands)
                light.apply(commands)

        targets = [lights[i] for i in ids if i in lights]
        results = await asyncio.gather(*map(one, targets), return_exceptions=True)
        failures = []
        for light, result in zip(targets, results):
            if isinstance(result, TuyaError):
                failures.append({"id": light.device["id"], "error": str(result)})
            elif isinstance(result, BaseException):
                raise result
        return failures


def create_app(settings: Settings | None = None, client=None) -> FastAPI:
    settings = settings or load_settings()
    if client is None:
        client = DemoClient() if settings.demo_mode else TuyaClient(
            settings.access_id, settings.access_secret, settings.endpoint)
    store = Store(settings.db_path)
    hub = Hub(client)

    @asynccontextmanager
    async def lifespan(_app):
        if settings.demo_mode:
            log.warning("No Tuya credentials set: running in DEMO mode with fake lights.")
        yield
        await client.close()

    app = FastAPI(title="Geeni Lights", lifespan=lifespan, docs_url=None, redoc_url=None,
                  openapi_url=None)

    @app.middleware("http")
    async def require_client_header(request: Request, call_next):
        # Other websites cannot add a custom header cross-origin, which blocks CSRF.
        if request.method not in ("GET", "HEAD") and CLIENT_HEADER not in request.headers:
            return JSONResponse({"detail": "Missing client header"}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-cache"
        return response

    # Rejects unexpected Host headers (DNS rebinding).
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)

    @app.exception_handler(TuyaError)
    async def tuya_error(_request, exc: TuyaError):
        log.warning("%s", exc)
        return JSONResponse({"detail": str(exc)}, status_code=502)

    @app.get("/api/state")
    async def state(refresh: bool = False):
        lights = await hub.lights(refresh)
        saved = store.light_settings()
        out = []
        for device_id, light in lights.items():
            info, own = light.to_dict(), saved.get(device_id, {})
            info["name"] = own.get("name") or info["name"]
            info["room_id"] = own.get("room_id")
            out.append(info)
        out.sort(key=lambda item: item["name"].lower())
        return {"demo": settings.demo_mode, "rooms": store.rooms(), "lights": out}

    @app.post("/api/rooms", status_code=201)
    async def add_room(body: RoomBody):
        try:
            return {"id": store.add_room(body.name), "name": body.name}
        except sqlite3.IntegrityError:
            raise HTTPException(409, "A room with that name already exists")

    @app.patch("/api/rooms/{room_id}")
    async def rename_room(room_id: int, body: RoomBody):
        try:
            found = store.rename_room(room_id, body.name)
        except sqlite3.IntegrityError:
            raise HTTPException(409, "A room with that name already exists")
        if not found:
            raise HTTPException(404, "No such room")
        return {"id": room_id, "name": body.name}

    @app.delete("/api/rooms/{room_id}", status_code=204)
    async def delete_room(room_id: int):
        if not store.delete_room(room_id):
            raise HTTPException(404, "No such room")

    async def require_light(device_id: str) -> None:
        if device_id not in await hub.lights():
            raise HTTPException(404, "No such light")

    @app.patch("/api/lights/{device_id}", status_code=204)
    async def update_light(device_id: str, body: LightBody):
        await require_light(device_id)
        try:
            store.update_light(device_id, body.model_dump(exclude_unset=True))
        except sqlite3.IntegrityError:
            raise HTTPException(404, "No such room")

    @app.post("/api/lights/{device_id}/control")
    async def control_light(device_id: str, body: ControlBody):
        await require_light(device_id)
        return {"failures": await hub.control([device_id], body.model_dump(exclude_none=True))}

    @app.post("/api/rooms/{room_id}/control")
    async def control_room(room_id: int, body: ControlBody):
        if room_id not in {r["id"] for r in store.rooms()}:
            raise HTTPException(404, "No such room")
        lights = await hub.lights()
        ids = [d for d, s in store.light_settings().items()
               if s["room_id"] == room_id and d in lights and lights[d].device.get("online")]
        return {"failures": await hub.control(ids, body.model_dump(exclude_none=True))}

    @app.post("/api/all/control")
    async def control_all(body: ControlBody):
        ids = [d for d, light in (await hub.lights()).items() if light.device.get("online")]
        return {"failures": await hub.control(ids, body.model_dump(exclude_none=True))}

    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
    return app
