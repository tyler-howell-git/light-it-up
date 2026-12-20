"use strict";

const $ = (id) => document.getElementById(id);
const sheet = $("sheet");
let state = { rooms: [], lights: [] };
let target = null; // { type: "light" | "room", id }

async function api(method, path, body) {
  const response = await fetch(path, {
    method,
    headers: { "Content-Type": "application/json", "X-Geeni-Client": "web" },
    body: body && JSON.stringify(body),
  });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(typeof data.detail === "string" ? data.detail : `Request failed (${response.status})`);
  }
  return response.status === 204 ? null : response.json();
}

function showError(message) {
  $("error").textContent = message || "";
  $("error").hidden = !message;
}

async function load(refresh = false) {
  try {
    state = await api("GET", `api/state${refresh ? "?refresh=true" : ""}`);
    $("demo").hidden = !state.demo;
    showError("");
  } catch (error) {
    showError(error.message || "Can't reach the server.");
  }
  render();
}

// Commands run one at a time so a slow earlier one can't overwrite a later one.
let queue = Promise.resolve();
function run(task) {
  queue = queue.then(async () => {
    let problem = "";
    try {
      const result = await task();
      const failed = result && result.failures;
      if (failed && failed.length) problem = `${failed.length} light(s) did not respond: ${failed[0].error}`;
    } catch (error) {
      problem = error.message;
    }
    await load();
    if (problem) showError(problem);
  });
  return queue;
}

const control = (type, id, change) =>
  run(() => api("POST", type === "all" ? "api/all/control" : `api/${type}s/${encodeURIComponent(id)}/control`, change));

function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

function toggle(label, on, disabled, onClick) {
  const button = el("button", { className: "switch", disabled, onclick: onClick });
  button.setAttribute("role", "switch");
  button.setAttribute("aria-checked", on);
  button.setAttribute("aria-label", label);
  return button;
}

function dotColor(light) {
  if (!light.online || !light.on) return "";
  if (light.mode === "colour" && light.color) {
    return `hsl(${light.color.h} 100% ${100 - light.color.s / 2}%)`;
  }
  const t = light.temperature ?? 30;
  return t < 50 ? "#ffc97a" : "#e8f1ff";
}

function card(light) {
  const detail = !light.online ? "Offline" : !light.on ? "Off"
    : light.brightness != null ? `On · ${light.brightness}%` : "On";
  const dot = el("span", { className: "dot" });
  dot.style.background = dotColor(light);
  return el("div", { className: "card" }, dot,
    el("button", { className: "open", onclick: () => openSheet("light", light.id) },
      light.name, el("small", { textContent: detail })),
    toggle(`Power ${light.name}`, light.on && light.online, !light.online,
      () => control("light", light.id, { on: !light.on })));
}

function section(room, lights) {
  const head = el("div", { className: "room-head" }, el("h2", { textContent: room ? room.name : "Unassigned" }));
  if (room) {
    const online = lights.filter((l) => l.online);
    const anyOn = online.some((l) => l.on);
    head.append(
      el("button", { className: "pill", textContent: "Adjust", onclick: () => openSheet("room", room.id) }),
      toggle(`Power ${room.name}`, anyOn, !online.length, () => control("room", room.id, { on: !anyOn })));
  }
  const body = lights.length ? lights.map(card)
    : [el("p", { className: "empty", textContent: "No lights yet. Tap a light and choose this room." })];
  return el("section", { className: "room" }, head, ...body);
}

function render() {
  const sections = state.rooms.map((room) => section(room, state.lights.filter((l) => l.room_id === room.id)));
  const loose = state.lights.filter((l) => l.room_id == null);
  if (loose.length) sections.push(section(null, loose));
  if (!sections.length) sections.push(el("p", { className: "empty", textContent: "No lights found." }));
  $("rooms").replaceChildren(...sections);
}

function openSheet(type, id) {
  target = { type, id };
  const isLight = type === "light";
  const item = (isLight ? state.lights : state.rooms).find((x) => x.id === id);
  const members = isLight ? [item] : state.lights.filter((l) => l.room_id === id);
  const first = members.find((l) => l.online && l.on) || members.find((l) => l.online);

  $("sheet-title").textContent = item.name;
  for (const feature of ["brightness", "temperature", "color"]) {
    $(`f-${feature}`).hidden = !members.some((l) => l.online && l.supports[feature]);
  }
  $("controls").hidden = !first;
  $("brightness").value = first?.brightness ?? 100;
  $("f-brightness").querySelector("output").textContent = `${$("brightness").value}%`;
  $("temperature").value = first?.temperature ?? 50;
  $("hue").value = first?.color?.h ?? 0;
  $("saturation").value = first?.color?.s ?? 100;
  paintSaturation();

  $("light-settings").hidden = !isLight;
  $("room-settings").hidden = isLight;
  if (isLight) {
    $("light-name").value = item.name;
    $("light-room").replaceChildren(
      new Option("Unassigned", ""),
      ...state.rooms.map((r) => new Option(r.name, r.id)));
    $("light-room").value = item.room_id ?? "";
  }
  sheet.showModal();
}

function paintSaturation() {
  $("saturation").style.background = `linear-gradient(90deg, #fff, hsl(${$("hue").value} 100% 50%))`;
}

const send = (change) => control(target.type, target.id, change);
const sendColor = () => send({ color: { h: Number($("hue").value), s: Number($("saturation").value) } });

// "change" fires on release, which keeps API usage low while dragging.
$("brightness").oninput = (e) => { $("f-brightness").querySelector("output").textContent = `${e.target.value}%`; };
$("brightness").onchange = (e) => send({ brightness: Number(e.target.value) });
$("temperature").onchange = (e) => send({ temperature: Number(e.target.value) });
$("hue").oninput = paintSaturation;
$("hue").onchange = sendColor;
$("saturation").onchange = sendColor;
for (const button of document.querySelectorAll("[data-on]")) {
  button.onclick = () => send({ on: button.dataset.on === "true" });
}
for (const [h, s] of [[0, 100], [30, 100], [55, 100], [120, 100], [190, 100], [230, 100], [275, 100], [320, 80]]) {
  const swatch = el("button", { className: "swatch", onclick: () => {
    $("hue").value = h;
    $("saturation").value = s;
    paintSaturation();
    sendColor();
  } });
  swatch.style.background = `hsl(${h} 100% ${100 - s / 2}%)`;
  swatch.setAttribute("aria-label", `Color hue ${h}`);
  $("swatches").append(swatch);
}

const patchLight = (changes) => {
  const { id } = target;
  run(() => api("PATCH", `api/lights/${encodeURIComponent(id)}`, changes));
};
$("light-name").onchange = (e) => {
  const name = e.target.value.trim();
  patchLight({ name: name || null });
  if (name) $("sheet-title").textContent = name;
};
$("light-room").onchange = (e) => patchLight({ room_id: e.target.value ? Number(e.target.value) : null });

$("add-room").onclick = () => {
  const name = prompt("Room name")?.trim();
  if (name) run(() => api("POST", "api/rooms", { name }));
};
$("room-rename").onclick = () => {
  const { id } = target;
  const name = prompt("New room name", $("sheet-title").textContent)?.trim();
  if (!name) return;
  sheet.close();
  run(() => api("PATCH", `api/rooms/${id}`, { name }));
};
$("room-delete").onclick = () => {
  const { id } = target;
  if (!confirm("Delete this room? Its lights become unassigned.")) return;
  sheet.close();
  run(() => api("DELETE", `api/rooms/${id}`));
};

$("sheet-close").onclick = () => sheet.close();
sheet.onclick = (e) => { if (e.target === sheet && e.clientY < sheet.getBoundingClientRect().top) sheet.close(); };
$("all-off").onclick = () => control("all", null, { on: false });
$("refresh").onclick = () => load(true);
// Reload when returning to the app instead of polling, to save API quota.
document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
load();
