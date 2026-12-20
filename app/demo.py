"""In-memory fake lights, used while the API credentials are still placeholders."""

import copy
import json

_FUNCTIONS = [
    {"code": "switch_led", "type": "Boolean", "values": "{}"},
    {"code": "work_mode", "type": "Enum", "values": '{"range":["white","colour"]}'},
    {"code": "bright_value_v2", "type": "Integer", "values": '{"min":10,"max":1000}'},
    {"code": "temp_value_v2", "type": "Integer", "values": '{"min":0,"max":1000}'},
    {"code": "colour_data_v2", "type": "Json",
     "values": '{"h":{"min":0,"max":360},"s":{"min":0,"max":1000},"v":{"min":0,"max":1000}}'},
]


def _device(device_id: str, name: str, on: bool, online: bool = True) -> dict:
    values = {
        "switch_led": on,
        "work_mode": "white",
        "bright_value_v2": 700,
        "temp_value_v2": 300,
        "colour_data_v2": json.dumps({"h": 260, "s": 800, "v": 1000}),
    }
    return {
        "id": device_id, "name": name, "category": "dj", "online": online,
        "status": [{"code": k, "value": v} for k, v in values.items()],
    }


class DemoClient:
    def __init__(self):
        self._devices = [
            _device("demo-1", "Ceiling Bulb", True),
            _device("demo-2", "Bedside Lamp", False),
            _device("demo-3", "Desk Strip", True),
            _device("demo-4", "Porch Light", False, online=False),
        ]

    async def close(self) -> None:
        pass

    async def list_devices(self) -> list[dict]:
        return copy.deepcopy(self._devices)

    async def get_specification(self, device_id: str) -> dict:
        return {"category": "dj", "functions": _FUNCTIONS}

    async def send_commands(self, device_id: str, commands: list[dict]) -> None:
        device = next(d for d in self._devices if d["id"] == device_id)
        status = {s["code"]: s for s in device["status"]}
        for command in commands:
            value = command["value"]
            if command["code"] == "colour_data_v2":
                value = json.dumps(value)
            status[command["code"]]["value"] = value
