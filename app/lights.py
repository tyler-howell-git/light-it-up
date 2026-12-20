"""Translates between Tuya data points and a uniform light model.

Bulbs differ in which codes they expose (`bright_value` vs `bright_value_v2`)
and in value ranges, so both are read from each device's specification.
UI units: brightness 1-100, temperature 0 (warm) - 100 (cool), hue 0-360,
saturation 0-100.
"""

import json

LIGHT_CATEGORIES = {"dj", "dd", "xdd", "fwd", "dc", "tgq", "tyndj"}
SWITCH_CODES = ("switch_led", "switch_led_1", "switch")
BRIGHT_CODES = ("bright_value_v2", "bright_value", "bright_value_1")
TEMP_CODES = ("temp_value_v2", "temp_value")
COLOUR_CODES = ("colour_data_v2", "colour_data")

# Used when a device's specification omits a range.
DEFAULT_RANGES = {
    "bright_value_v2": (10, 1000),
    "bright_value": (25, 255),
    "bright_value_1": (10, 1000),
    "temp_value_v2": (0, 1000),
    "temp_value": (0, 255),
}


def is_light(device: dict) -> bool:
    codes = {s["code"] for s in device.get("status") or []}
    return device.get("category") in LIGHT_CATEGORIES or "switch_led" in codes


def _parse_json(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except (TypeError, ValueError):
        return {}


def _scale(value: float, source: tuple, target: tuple) -> int:
    (a, b), (c, d) = source, target
    if a == b:
        return round(c)
    ratio = min(max((value - a) / (b - a), 0), 1)
    return round(c + ratio * (d - c))


class Light:
    def __init__(self, device: dict, specification: dict):
        self.device = device
        self.values = {s["code"]: s["value"] for s in device.get("status") or []}
        self.ranges = {
            f["code"]: _parse_json(f.get("values"))
            for f in specification.get("functions") or []
        }
        self.switch = self._pick(SWITCH_CODES)
        self.bright = self._pick(BRIGHT_CODES)
        self.temp = self._pick(TEMP_CODES)
        self.colour = self._pick(COLOUR_CODES)

    def _pick(self, codes: tuple) -> str | None:
        return next((c for c in codes if c in self.ranges), None)

    def _range(self, code: str) -> tuple:
        spec, default = self.ranges.get(code, {}), DEFAULT_RANGES[code]
        return spec.get("min", default[0]), spec.get("max", default[1])

    def _sv_range(self, key: str) -> tuple:
        spec = self.ranges.get(self.colour, {}).get(key, {})
        top = 1000 if self.colour == "colour_data_v2" else 255
        return spec.get("min", 0), spec.get("max", top)

    @property
    def mode(self) -> str:
        return "colour" if self.values.get("work_mode") == "colour" else "white"

    def to_dict(self) -> dict:
        color = brightness = temperature = None
        hsv = _parse_json(self.values.get(self.colour)) if self.colour else {}
        if self.colour:
            color = {
                "h": hsv.get("h", 0),
                "s": _scale(hsv.get("s", 0), (0, self._sv_range("s")[1]), (0, 100)),
            }
        if self.mode == "colour" and "v" in hsv:
            brightness = _scale(hsv["v"], (0, self._sv_range("v")[1]), (0, 100))
        elif self.bright in self.values:
            brightness = _scale(self.values[self.bright], self._range(self.bright), (1, 100))
        if self.temp in self.values:
            temperature = _scale(self.values[self.temp], self._range(self.temp), (0, 100))
        return {
            "id": self.device["id"],
            "name": self.device.get("name") or self.device["id"],
            "online": bool(self.device.get("online")),
            "on": bool(self.values.get(self.switch)),
            "mode": self.mode,
            "brightness": brightness,
            "color": color,
            "temperature": temperature,
            "supports": {
                "brightness": bool(self.bright or self.colour),
                "color": bool(self.colour),
                "temperature": bool(self.temp),
            },
        }

    def commands(self, on: bool | None = None, brightness: int | None = None,
                 color: dict | None = None, temperature: int | None = None) -> list[dict]:
        """Build Tuya commands for the requested change. Unsupported parts are skipped."""
        out: dict = {}
        if on is not None and self.switch:
            out[self.switch] = on

        has_mode = "work_mode" in self.ranges
        in_colour = self.mode == "colour"
        if temperature is not None and self.temp:
            out[self.temp] = _scale(temperature, (0, 100), self._range(self.temp))
            if has_mode:
                out["work_mode"] = "white"
            in_colour = False
        if color is not None and self.colour:
            in_colour = True

        # In colour mode brightness is the "v" of the colour, not bright_value.
        if self.colour and in_colour and (color is not None or brightness is not None):
            current = _parse_json(self.values.get(self.colour))
            s_max, v_max = self._sv_range("s")[1], self._sv_range("v")[1]
            hsv = {
                "h": current.get("h", 0),
                "s": current.get("s", s_max),
                "v": current.get("v", v_max),
            }
            if color is not None:
                hsv["h"] = color["h"]
                hsv["s"] = _scale(color["s"], (0, 100), (0, s_max))
                if self.mode != "colour":
                    shown = self.to_dict()["brightness"] or 100
                    hsv["v"] = _scale(shown, (0, 100), (0, v_max))
            if brightness is not None:
                hsv["v"] = _scale(brightness, (0, 100), (0, v_max))
            out[self.colour] = hsv
            if has_mode:
                out["work_mode"] = "colour"
        elif brightness is not None and self.bright:
            out[self.bright] = _scale(brightness, (1, 100), self._range(self.bright))

        return [{"code": k, "value": v} for k, v in out.items()]

    def apply(self, commands: list[dict]) -> None:
        """Mirror sent commands locally; Tuya's reported status lags behind."""
        self.values.update({c["code"]: c["value"] for c in commands})
        self.device["status"] = [{"code": k, "value": v} for k, v in self.values.items()]
