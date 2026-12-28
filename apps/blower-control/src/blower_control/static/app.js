"use strict";
const $ = id => document.getElementById(id);
const input = $("input"),
    list = document.querySelector("ol"),
    api = "/api/v1/";
const session = "Tab-" + crypto.getRandomValues(new Uint32Array(1))[0].toString(16).slice(0, 6);
$("session").textContent = session;
let cfg, snap, tick, online = false,
    dirty = false,
    base, busy = false,
    stopping = false;
let historyRows = [],
    filter = "all",
    paused = false,
    message = "";
const fields = [
    ["Output frequency", "frequency_hz", "Hz"],
    ["Requested frequency", "requested_hz", "Hz"],
    ["Motor current", "current_a", "A"],
    ["Motor torque", "torque_percent", "%"],
    ["Drive ready", "ready"],
    ["Running", "running"],
    ["Standby", "standby"],
    ["Fault active", "tripped"],
    ["Fault code", "fault_code"]
];
const cells = fields.map(([name, key, unit]) => {
    const row = document.querySelector("tbody").insertRow();
    for (const value of [name, "—", unit || "", "—"]) row.insertCell().textContent = value;
    return row.cells;
});

function text(el, value) {
    if (el.textContent !== value) el.textContent = value
}

function lamp(id, ok, label) {
    const el = $(id);
    el.className = "dot " + (ok ? "ok" : "bad");
    text(el, label);
}

function render() {
    if (!cfg) return;
    const elapsed = (performance.now() - tick) / 1000;
    const age = snap?.age == null ? null : snap.age + elapsed;
    const server = online && elapsed < Math.max(3, 3 / cfg.update_hz);
    const stale = !server || snap.stale || age == null || age > cfg.timeout_s + 2 / cfg.poll_hz + 1 / cfg.update_hz;
    const phase = stale ? "offline" : snap.phase,
        status = snap?.status;
    lamp("stream", server, server ? "Server online" : "Server offline");
    lamp("link", !stale, stale ? "Drive offline" : "Drive online");
    const rec = server ? snap.recording : null;
    text($("serial"), "S/N " + (server && snap.serial_number || "—") +
        (rec?.serial_override ? " · Tag override " + rec.serial_override : ""));
    const indicator = $("recording");
    const active = rec?.phase === "active" && !stale;
    const warning = rec?.phase === "error" || rec?.dropped_events;
    indicator.className = "dot" + (warning ? " bad" : active ? " ok" : "");
    const state = rec?.phase === "active" && stale ? "waiting" : rec?.phase;
    text(indicator, active ? "Recording " + rec.sample_hz + " Hz" : "Recorder " + (state ?? "unknown"));
    indicator.title = rec ? "Last local batch: " + (rec.last_batch ? new Date(rec.last_batch).toLocaleString() : "none") +
        " · Dropped events: " + rec.dropped_events + " · Remote delivery unverified" : "";
    document.body.classList.toggle("stale", stale);
    text($("phase"), phase);
    $("phase").dataset.state = phase;
    const alarm = !server ? "Dashboard disconnected · Reconnecting…" : stale ? snap.error || "Waiting for fresh drive data" : status.tripped ? "Drive tripped · Fault " + status.fault_code : "";
    $("alarm").hidden = !alarm;
    text($("alarm"), alarm);
    const ageText = age == null ? "—" : age.toFixed(1) + " s";
    text($("fresh"), stale ? "Stale" : cfg.update_hz + " Hz display");
    fields.forEach(([, key, unit], i) => {
        const requested = key === "requested_hz";
        const value = requested ? snap?.requested_hz : status?.[key];
        const formatted = value == null ? "—" : unit ? value.toFixed(1) : typeof value === "boolean" ? value ? "Yes" : "No" : String(value);
        text(cells[i][1], formatted);
        text(cells[i][3], requested ? "—" : ageText);
        if ([0, 2, 3].includes(i)) text($({
            0: "hz",
            2: "amps",
            3: "torque"
        } [i]), formatted);
    });
    if (!dirty && input.valueAsNumber !== snap?.requested_hz) input.value = snap?.requested_hz?.toFixed(1) ?? "";
    const conflict = dirty && base !== snap?.requested_hz;
    input.disabled = stale || cfg.max_hz == null || !["running", "stopped"].includes(phase) || busy || stopping;
    $("apply").disabled = input.disabled || !input.validity.valid || input.valueAsNumber === snap?.requested_hz;
    $("start").disabled = busy || stopping || dirty || phase !== "stopped" || !status?.ready || snap?.requested_hz == null;
    $("stop").disabled = !server || snap.stale || stopping;
    $("reset").disabled = busy || stopping || phase !== "faulted";
    text($("notice"), message || (dirty && !input.validity.valid ? "Enter a value in range in 0.1 Hz steps." : conflict ? "Setpoint changed to " + (snap.requested_hz ?? "unset") + ". Review before applying." : dirty ? "Unapplied edit · Esc to discard" : ""));
}
input.oninput = () => {
    if (!dirty) base = snap.requested_hz;
    dirty = input.valueAsNumber !== snap.requested_hz;
    message = "";
    render();
};
input.onkeydown = e => {
    if (e.key === "Escape") {
        dirty = false;
        message = "";
        input.blur();
        render()
    }
};
async function send(action) {
    const stop = action === "stop";
    if (stop) stopping = true;
    else busy = true;
    const body = {
        revision: snap.revision
    };
    if (action === "frequency") body.hz = input.valueAsNumber;
    message = "";
    render();
    try {
        const response = await fetch(api + "control/" + action, {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-Session": session
            },
            body: JSON.stringify(body),
            signal: AbortSignal.timeout(10000)
        });
        const result = await response.json();
        if (!response.ok) {
            message = result.error || "Command rejected";
            return
        }
        if (action === "frequency") dirty = false;
        if (snap.revision === body.revision) {
            snap = result;
            tick = performance.now()
        }
    } catch {
        message = "Command outcome unknown. Check drive status."
    } finally {
        if (stop) stopping = false;
        else busy = false;
        render()
    }
}
for (const id of ["start", "stop", "reset"]) $(id).onclick = () => send(id);
document.querySelector("form").onsubmit = e => {
    e.preventDefault();
    if (!$("apply").disabled) send("frequency")
};

function row(event) {
    const li = document.createElement("li"),
        head = document.createElement("div");
    const date = new Date(event.time);
    const time = date.toTimeString().slice(0, 8) + "." + String(date.getMilliseconds()).padStart(3, "0");
    for (const value of [time, event.kind, event.source]) {
        const el = document.createElement("span");
        el.textContent = value;
        head.append(el);
    }
    head.children[1].className = "kind " + event.kind;
    li.append(head, event.message);
    return li;
}
const groups = {
    commands: ["command", "write"],
    state: ["state", "system"],
    faults: ["fault", "warning"]
};
let redraw = false;

function display() {
    if (paused || redraw) return;
    redraw = true;
    requestAnimationFrame(() => {
        redraw = false;
        if (paused) return;
        const items = historyRows.filter(item => filter === "all" || groups[filter].includes(item.kind)).reverse();
        list.replaceChildren(...items.map(item => item.node ??= row(item)));
        $("empty").hidden = !!items.length;
        text($("count"), String(items.length));
    });
}
for (const btn of document.querySelectorAll("[data-kind]")) btn.onclick = () => {
    filter = btn.dataset.kind;
    for (const other of document.querySelectorAll("[data-kind]")) other.setAttribute("aria-pressed", String(other === btn));
    display();
};
$("pause").onclick = () => {
    paused = !paused;
    text($("pause"), paused ? "Resume" : "Pause");
    lamp("activity", !paused, paused ? "Paused" : "Live");
    display();
};
$("clear").onclick = () => {
    historyRows = [];
    list.replaceChildren();
    $("empty").hidden = false;
    text($("count"), "0")
};
async function connect() {
    cfg = await (await fetch(api + "config", {
        cache: "no-store"
    })).json();
    text($("hostname"), cfg.hostname);
    document.title = "Blower Control · " + cfg.hostname;
    text($("mode"), cfg.mode === "rtu" ? "Modbus RTU" : "Simulation");
    text($("node"), "Node " + String(cfg.address).padStart(2, "0"));
    text($("rate"), cfg.poll_hz + " Hz polling");
    input.min = cfg.min_hz;
    input.max = cfg.max_hz ?? "";
    text($("range"), cfg.max_hz == null ? "Monitoring only" : cfg.min_hz.toFixed(1) + " – " + cfg.max_hz.toFixed(1) + " Hz");
    const events = new EventSource(api + "stream");
    events.addEventListener("snapshot", e => {
        const next = JSON.parse(e.data);
        if (snap && next.revision.split(":")[0] !== snap.revision.split(":")[0]) {
            location.reload();
            return
        }
        snap = next;
        tick = performance.now();
        online = true;
        render();
    });
    events.addEventListener("log", e => {
        historyRows.push(JSON.parse(e.data));
        if (historyRows.length > cfg.history) historyRows.shift();
        display();
    });
    events.addEventListener("history_reset", () => {
        historyRows = [];
        display()
    });
    events.onerror = () => {
        online = false;
        render()
    };
    lamp("activity", true, "Live");
    setInterval(render, 200);
}
connect().catch(() => {
    text($("alarm"), "Server unavailable · Retrying…");
    $("alarm").hidden = false;
    setTimeout(() => location.reload(), 3000)
});
