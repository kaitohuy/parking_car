//------------------------------------------------------
// MQTT CONFIG
//------------------------------------------------------
const broker = "test.mosquitto.org";
const port = 8080;
const topicSensor = "parking/hanoi/sensors";
const topicBarrier = "parking/hanoi/barrier";

const clientID = "WebUI-" + Math.random().toString(16).substr(2, 8);
const client = new Paho.MQTT.Client(broker, port, clientID);

client.onConnectionLost = onConnectionLost;
client.onMessageArrived = onMessageArrived;

client.connect({
    onSuccess: onConnect,
    onFailure: onFail,
    keepAliveInterval: 30
});

// Barrier sync params (phù hợp với ESP32 BARRIER_HOLD_MS ~5000)
const BARRIER_HOLD_MS = 4800;
let barrierOpen = false;
let lastOpenAt = 0;

//------------------------------------------------------
// CONNECT HANDLERS
//------------------------------------------------------
function onConnect() {
    const cs = document.getElementById("connection-status");
    cs.innerHTML = "🟢 Hệ thống Online";
    cs.style.color = "#16a34a";

    client.subscribe(topicSensor);
    client.subscribe(topicBarrier);
}

function onFail() {
    const cs = document.getElementById("connection-status");
    cs.innerHTML = "🔴 Không thể kết nối!";
    cs.style.color = "#b91c1c";
}

function onConnectionLost(r) {
    if (r.errorCode !== 0) {
        console.log("MQTT lost:", r.errorMessage);
    }
    const cs = document.getElementById("connection-status");
    cs.innerHTML = "🔴 Mất kết nối!";
    cs.style.color = "#b91c1c";
}

//------------------------------------------------------
// MESSAGE HANDLER
//------------------------------------------------------
function onMessageArrived(message) {
    const topic = message.destinationName;
    const payload = message.payloadString;

    if (topic === topicSensor) {
        try {
            const data = JSON.parse(payload);
            updateSlot("s1", data.s1);
            updateSlot("s2", data.s2);
            updateSlot("s3", data.s3);
            updateSlot("s4", data.s4);
            updateStats(data);
        } catch (e) {
            console.warn("Sensor JSON parse error:", e);
        }
    }

    if (topic === topicBarrier && payload === "OPEN") {
        registerOpenPulse();
    }
}

//------------------------------------------------------
// SLOT + DASHBOARD
//------------------------------------------------------
function updateSlot(id, status) {
    const el = document.getElementById(id);
    if (!el) return;

    if (status == 1) {
        if (!el.classList.contains("busy")) {
            el.classList.remove("free");
            el.classList.add("busy");
        }
    } else {
        if (!el.classList.contains("free")) {
            el.classList.remove("busy");
            el.classList.add("free");
        }
    }
}

function updateStats(data) {
    const total = 4;
    let free = 0;
    if (data.s1 === 0) free++;
    if (data.s2 === 0) free++;
    if (data.s3 === 0) free++;
    if (data.s4 === 0) free++;

    document.getElementById("free-count").innerText = free;
    document.getElementById("total-count").innerText = total;

    const stats = document.querySelector(".garage-stats");
    if (free === 0) {
        stats.style.background = "rgba(239,68,68,0.10)";
        stats.style.color = "#b91c1c";
    } else {
        stats.style.background = "rgba(34,197,94,0.08)";
        stats.style.color = "#15803d";
    }
}

//------------------------------------------------------
// BARRIER SYNC (pulse-based, giống ESP32)
//------------------------------------------------------
function applyBarrierState(isOpen) {
    const viz = document.getElementById("barrier-viz");
    const btnText = document.getElementById("btn-text");

    if (isOpen) {
        viz.classList.add("open");
        btnText.innerText = "✅ CỔNG ĐANG MỞ...";
    } else {
        viz.classList.remove("open");
        btnText.innerText = "🚧 MỞ CỔNG KHẨN CẤP";
    }
}

function registerOpenPulse() {
    lastOpenAt = Date.now();
    if (!barrierOpen) {
        barrierOpen = true;
        applyBarrierState(true);
    }
}

// Timer: nếu quá BARRIER_HOLD_MS không có OPEN mới → tự đóng UI
setInterval(() => {
    if (!barrierOpen) return;
    const now = Date.now();
    if (now - lastOpenAt > BARRIER_HOLD_MS) {
        barrierOpen = false;
        applyBarrierState(false);
    }
}, 100);

//------------------------------------------------------
// SEND OPEN FROM WEB
//------------------------------------------------------
function openBarrier() {
    if (client.isConnected()) {
        const msg = new Paho.MQTT.Message("OPEN");
        msg.destinationName = topicBarrier;
        client.send(msg);
        registerOpenPulse();   // đồng bộ UI ngay
    }
}

//------------------------------------------------------
// ALPR LOG POLLING
//------------------------------------------------------
async function refreshAlprLogs() {
    const container = document.getElementById("alpr-logs");
    if (!container) return;
    try {
        const res = await fetch("/api/logs");
        if (!res.ok) return;
        const rows = await res.json();
        if (!rows.length) {
            container.innerText = "Chưa có xe qua cổng...";
            return;
        }
        container.innerHTML = rows
            .map(r => `<div style="display:flex;justify-content:space-between;padding:3px 0;border-bottom:1px solid rgba(255,255,255,0.06);">
                <span><b>${r.plate_number}</b> (${r.vehicle_type})</span>
                <span>${r.timestamp.split(" ")[1]} · ${r.infer_ms}ms</span>
            </div>`)
            .join("");
    } catch (e) {
        // Ignore transient fetch errors
    }
}

setInterval(refreshAlprLogs, 3000);
refreshAlprLogs();
