"""Minimal async client for the Tuya Cloud OpenAPI.

Signing: https://developer.tuya.com/en/docs/iot/new-singnature
"""

import asyncio
import hashlib
import hmac
import json
import time

import httpx

TOKEN_INVALID = {1010, 1011}

HINTS = {
    1004: "Check TUYA_ACCESS_SECRET.",
    1106: "Permission denied. Authorize the IoT Core API for your cloud project and "
    "check that your app account is linked to it.",
    1114: "Your IP is blocked by the project's IP allowlist.",
    2009: "Check TUYA_ACCESS_ID and that TUYA_ENDPOINT matches the project's data center.",
    28841002: "Your IoT Core subscription has expired. Extend it on iot.tuya.com.",
}


class TuyaError(Exception):
    def __init__(self, message: str, code: int | None = None):
        hint = HINTS.get(code, "")
        super().__init__(f"Tuya error {code}: {message}. {hint}".strip() if code else message)
        self.code = code


def sign(secret: str, client_id: str, access_token: str, t: str, method: str,
         path: str, body: bytes) -> str:
    string_to_sign = "\n".join([method, hashlib.sha256(body).hexdigest(), "", path])
    message = client_id + access_token + t + string_to_sign
    return hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest().upper()


class TuyaClient:
    def __init__(self, access_id: str, access_secret: str, endpoint: str,
                 transport: httpx.AsyncBaseTransport | None = None):
        self._id = access_id
        self._secret = access_secret
        self._http = httpx.AsyncClient(base_url=endpoint, timeout=10, transport=transport)
        self._token = ""
        self._token_expires = 0.0
        self._token_lock = asyncio.Lock()

    async def close(self) -> None:
        await self._http.aclose()

    async def _send(self, method: str, path: str, token: str, body: bytes) -> dict:
        t = str(int(time.time() * 1000))
        headers = {
            "client_id": self._id,
            "t": t,
            "sign_method": "HMAC-SHA256",
            "sign": sign(self._secret, self._id, token, t, method, path, body),
            "Content-Type": "application/json",
        }
        if token:
            headers["access_token"] = token
        try:
            response = await self._http.request(method, path, content=body, headers=headers)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise TuyaError(f"Could not reach Tuya ({type(exc).__name__})") from exc

    async def _get_token(self) -> str:
        async with self._token_lock:
            if time.time() >= self._token_expires:
                data = await self._send("GET", "/v1.0/token?grant_type=1", "", b"")
                if not data.get("success"):
                    raise TuyaError(data.get("msg", "token request failed"), data.get("code"))
                result = data["result"]
                self._token = result["access_token"]
                self._token_expires = time.time() + result["expire_time"] - 60
            return self._token

    async def request(self, method: str, path: str, payload: dict | None = None):
        """Signed business request. Query parameters in `path` must be sorted by key."""
        body = json.dumps(payload, separators=(",", ":")).encode() if payload else b""
        for attempt in (1, 2):
            data = await self._send(method, path, await self._get_token(), body)
            if data.get("success"):
                return data.get("result")
            if data.get("code") in TOKEN_INVALID and attempt == 1:
                self._token_expires = 0
                continue
            raise TuyaError(data.get("msg", "request failed"), data.get("code"))

    async def list_devices(self) -> list[dict]:
        devices, last_key = [], ""
        while True:
            query = f"last_row_key={last_key}&size=100" if last_key else "size=100"
            result = await self.request(
                "GET", f"/v1.0/iot-01/associated-users/devices?{query}")
            devices.extend(result.get("devices") or [])
            last_key = result.get("last_row_key", "")
            if not result.get("has_more") or not last_key:
                return devices

    async def get_specification(self, device_id: str) -> dict:
        return await self.request("GET", f"/v1.0/iot-03/devices/{device_id}/specification")

    async def send_commands(self, device_id: str, commands: list[dict]) -> None:
        await self.request(
            "POST", f"/v1.0/iot-03/devices/{device_id}/commands", {"commands": commands})
