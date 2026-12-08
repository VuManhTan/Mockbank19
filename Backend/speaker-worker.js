const { spawn } = require("child_process");
const path = require("path");
const crypto = require("crypto");
const { db } = require("./firebase");
const { createMessage } = require("./tts");

const notifications = db.collection("speakerNotifications");
const deviceLock = db.collection("speakerDeviceLocks").doc("raspberry-pi-output");
const workerId = `${process.env.HOSTNAME || "raspberry-pi"}-${crypto.randomBytes(4).toString("hex")}`;
const script = path.resolve(__dirname, "..", "scripts", "speak.py");
const python = process.env.PYTHON_COMMAND || (process.platform === "win32" ? "python" : "python3");
const audioLockFile = process.env.SPEAKER_DEVICE_LOCK_FILE || "/tmp/mockbank-audio-device.lock";
const pollDelayMs = Math.max(500, Number(process.env.SPEAKER_POLL_MS) || 1500);
const maxAttempts = 5;
let stopping = false;
let heartbeatInFlight = false;

async function recordHeartbeat() {
    if (heartbeatInFlight) return;
    heartbeatInFlight = true;
    try {
        await db.collection("workerHeartbeats").doc("speaker").set({ lastSeen: new Date().toISOString(), workerId }, { merge: true });
    } catch (error) {
        console.error("[Speaker] Không cập nhật được heartbeat:", error.message);
    } finally {
        heartbeatInFlight = false;
    }
}

function timestamp(value) {
    if (value && typeof value.toMillis === "function") return value.toMillis();
    if (typeof value === "string") return Date.parse(value) || 0;
    return Number(value) || 0;
}

async function claimNext() {
    const [pending, processing] = await Promise.all([
        notifications.where("status", "==", "PENDING").limit(25).get(),
        notifications.where("status", "==", "PROCESSING").limit(25).get()
    ]);
    const now = Date.now();
    const jobs = [...pending.docs, ...processing.docs];
    const hasWaitingTransaction = jobs.some(doc => doc.get("type") !== "CHATBOT" && ["PENDING", "PROCESSING"].includes(doc.get("status")));
    const readyCandidates = [
        ...pending.docs,
        ...processing.docs.filter(doc => timestamp(doc.get("leaseUntil")) <= now)
    ].filter(doc => timestamp(doc.get("retryAfter")) <= now);
    if (hasWaitingTransaction && !readyCandidates.some(doc => doc.get("type") !== "CHATBOT")) return null;
    const candidates = readyCandidates
        .sort((a, b) => {
            const priorityA = a.get("type") === "CHATBOT" ? 1 : 0;
            const priorityB = b.get("type") === "CHATBOT" ? 1 : 0;
            return priorityA - priorityB || String(a.get("createdAt")).localeCompare(String(b.get("createdAt")));
        });

    for (const candidate of candidates) {
        const claimed = await db.runTransaction(async transaction => {
            const ref = notifications.doc(candidate.id);
            const snapshot = await transaction.get(ref);
            if (!snapshot.exists) return null;
            const job = snapshot.data();
            const expiredLease = job.status === "PROCESSING" && timestamp(job.leaseUntil) <= Date.now();
            if (job.status !== "PENDING" && !expiredLease) return null;
            if (timestamp(job.retryAfter) > Date.now()) return null;
            if (job.type === "CHATBOT" && job.cancelRequested) {
                const requestRef = job.requestId ? db.collection("chatbotRequests").doc(job.requestId) : null;
                const request = requestRef ? await transaction.get(requestRef) : null;
                transaction.update(ref, { status: "CANCELLED", workerId: null, leaseUntil: null, updatedAt: new Date().toISOString() });
                if (requestRef && request?.exists) transaction.update(requestRef, { speakerStatus: "CANCELLED", speakerUpdatedAt: new Date().toISOString() });
                return null;
            }
            const attempts = Number(job.attempts || 0) + 1;
            const chatbotRef = job.type === "CHATBOT" && job.requestId
                ? db.collection("chatbotRequests").doc(job.requestId)
                : null;
            const chatbotSnapshot = chatbotRef ? await transaction.get(chatbotRef) : null;
            transaction.update(ref, {
                status: "PROCESSING",
                workerId,
                attempts,
                leaseUntil: new Date(Date.now() + 3 * 60 * 1000),
                playbackStatus: "PREPARING",
                retryAfter: null,
                updatedAt: new Date().toISOString()
            });
            if (chatbotRef && chatbotSnapshot?.exists) transaction.update(chatbotRef, { speakerStatus: "PREPARING", speakerUpdatedAt: new Date().toISOString() });
            return { ...job, notificationId: candidate.id, attempts };
        });
        if (claimed) return claimed;
    }
    return null;
}

async function acquireDeviceLock() {
    return db.runTransaction(async transaction => {
        const snapshot = await transaction.get(deviceLock);
        const leaseUntil = timestamp(snapshot.get("leaseUntil"));
        if (snapshot.exists && snapshot.get("workerId") !== workerId && leaseUntil > Date.now()) return false;
        transaction.set(deviceLock, {
            workerId,
            leaseUntil: new Date(Date.now() + 3 * 60 * 1000),
            updatedAt: new Date().toISOString()
        }, { merge: true });
        return true;
    });
}

async function renewDeviceLock() {
    await db.runTransaction(async transaction => {
        const snapshot = await transaction.get(deviceLock);
        if (!snapshot.exists || snapshot.get("workerId") !== workerId) return;
        transaction.update(deviceLock, { leaseUntil: new Date(Date.now() + 3 * 60 * 1000), updatedAt: new Date().toISOString() });
    });
}

async function releaseDeviceLock() {
    await db.runTransaction(async transaction => {
        const snapshot = await transaction.get(deviceLock);
        if (!snapshot.exists || snapshot.get("workerId") !== workerId) return;
        transaction.update(deviceLock, { workerId: null, leaseUntil: null, updatedAt: new Date().toISOString() });
    });
}

function play(message, job, onPlaybackStarted = () => {}) {
    return new Promise((resolve, reject) => {
        // Share an OS-level lock with the original local Python chatbot TTS.
        // The Firestore lease coordinates workers; flock also protects direct
        // local playback from overlapping this worker on the same Pi device.
        const command = process.platform === "win32" ? python : "flock";
        const args = process.platform === "win32"
            ? ["-u", script, message]
            : ["-x", audioLockFile, python, "-u", script, message];
        const child = spawn(command, args, {
            stdio: ["ignore", "pipe", "inherit"],
            env: { ...process.env, PYTHONUNBUFFERED: "1" },
            windowsHide: true
        });
        let output = "";
        let playbackStarted = false;
        let cancelledByRequest = false;
        const cancelTimer = job.type === "CHATBOT" ? setInterval(async () => {
            try {
                const snapshot = await notifications.doc(job.notificationId).get();
                if (snapshot.exists && snapshot.get("cancelRequested") && !cancelledByRequest) {
                    cancelledByRequest = true;
                    child.kill("SIGTERM");
                }
            } catch (error) {
                console.error("[Speaker] Không kiểm tra được yêu cầu hủy:", error.message);
            }
        }, 500) : null;
        child.stdout.setEncoding("utf8");
        child.stdout.on("data", chunk => {
            output = (output + chunk).slice(-4000);
            if (!playbackStarted && output.includes("[TTS] Đang phát âm thanh")) {
                playbackStarted = true;
                Promise.resolve().then(() => onPlaybackStarted())
                    .catch(error => console.error("[Speaker] Không cập nhật được trạng thái phát:", error.message));
            }
            const lines = output.split("\n");
            output = lines.pop() || "";
            for (const line of lines) if (line.trim()) console.log(line);
        });
        child.once("error", error => {
            if (cancelTimer) clearInterval(cancelTimer);
            reject(error);
        });
        child.once("close", code => {
            if (cancelTimer) clearInterval(cancelTimer);
            if (cancelledByRequest) {
                const error = new Error("Chatbot TTS cancelled.");
                error.code = "CHATBOT_CANCELLED";
                reject(error);
            } else if (code === 0) resolve();
            else reject(new Error(`speak.py kết thúc với mã ${code}`));
        });
    });
}

async function finish(job, status, error = null) {
    const ref = notifications.doc(job.notificationId);
    await db.runTransaction(async transaction => {
        const chatbotRef = job.type === "CHATBOT" && job.requestId
            ? db.collection("chatbotRequests").doc(job.requestId)
            : null;
        const [snapshot, chatbotSnapshot] = await Promise.all([
            transaction.get(ref),
            chatbotRef ? transaction.get(chatbotRef) : Promise.resolve(null)
        ]);
        if (!snapshot.exists || snapshot.get("workerId") !== workerId) return;
        if (status === "CANCELLED") {
            transaction.update(ref, { status: "CANCELLED", workerId: null, leaseUntil: null, playbackStatus: "CANCELLED", updatedAt: new Date().toISOString() });
            if (chatbotRef && chatbotSnapshot?.exists) transaction.update(chatbotRef, { speakerStatus: "CANCELLED", speakerUpdatedAt: new Date().toISOString() });
            return;
        }
        if (status === "DONE") {
            transaction.update(ref, {
                status: "DONE",
                playedAt: new Date().toISOString(),
                playbackStatus: "DONE",
                workerId: null,
                leaseUntil: null,
                lastError: null
            });
            if (chatbotRef && chatbotSnapshot?.exists) transaction.update(chatbotRef, { speakerStatus: "DONE", speakerUpdatedAt: new Date().toISOString() });
            return;
        }
        const exhausted = Number(snapshot.get("attempts") || 0) >= maxAttempts;
        const waitMs = Math.min(60_000, Number(snapshot.get("attempts") || 1) * 5_000);
        transaction.update(ref, {
            status: exhausted ? "FAILED" : "PENDING",
            playbackStatus: exhausted ? "ERROR" : null,
            workerId: null,
            leaseUntil: null,
            retryAfter: exhausted ? null : new Date(Date.now() + waitMs),
            lastError: String(error?.message || error || "TTS playback failed").slice(0, 500)
        });
        if (chatbotRef && chatbotSnapshot?.exists) transaction.update(chatbotRef, {
            speakerStatus: exhausted ? "FAILED" : "PENDING",
            speakerLastError: String(error?.message || error || "TTS playback failed").slice(0, 500),
            speakerUpdatedAt: new Date().toISOString()
        });
    });
}

async function markPlaybackStarted(job) {
    if (job.type !== "CHATBOT" || !job.requestId) return;
    const notificationRef = notifications.doc(job.notificationId);
    const requestRef = db.collection("chatbotRequests").doc(job.requestId);
    await db.runTransaction(async transaction => {
        const [notification, request] = await Promise.all([transaction.get(notificationRef), transaction.get(requestRef)]);
        if (!notification.exists || notification.get("workerId") !== workerId || !request.exists) return;
        transaction.update(notificationRef, { playbackStatus: "SPEAKING", playbackStartedAt: new Date().toISOString() });
        transaction.update(requestRef, { speakerStatus: "SPEAKING", speakerUpdatedAt: new Date().toISOString() });
    });
}

async function run() {
    console.log(`[Speaker] Worker ${workerId} đang chạy; Python: ${python}`);
    await recordHeartbeat();
    const heartbeatTimer = setInterval(recordHeartbeat, 5000);
    while (!stopping) {
        try {
            const locked = await acquireDeviceLock();
            if (!locked) {
                await new Promise(resolve => setTimeout(resolve, pollDelayMs));
                continue;
            }
            const renewalTimer = setInterval(() => renewDeviceLock().catch(error => console.error("[Speaker] Không gia hạn được khóa loa:", error.message)), 20_000);
            try {
                const job = await claimNext();
                if (!job) {
                    await new Promise(resolve => setTimeout(resolve, pollDelayMs));
                    continue;
                }
                console.log(job.type === "CHATBOT"
                    ? `[Speaker] Đọc câu trả lời chatbot ${job.notificationId}.`
                    : `[Speaker] Đọc giao dịch ${job.transactionId}, đơn ${job.orderId}.`);
                try {
                    await play(job.type === "CHATBOT" ? String(job.text || "") : createMessage({ amount: job.amount }), job, () => markPlaybackStarted(job));
                    await finish(job, "DONE");
                    console.log(`[Speaker] Đã phát xong job ${job.notificationId}.`);
                } catch (error) {
                    await finish(job, error.code === "CHATBOT_CANCELLED" ? "CANCELLED" : "FAILED", error);
                    console.error(`[Speaker] Phát thông báo thất bại (${job.attempts}/${maxAttempts}):`, error.message);
                }
            } finally {
                clearInterval(renewalTimer);
                await releaseDeviceLock();
            }
        } catch (error) {
            console.error("[Speaker] Lỗi xử lý hàng đợi:", error.message);
            await new Promise(resolve => setTimeout(resolve, pollDelayMs));
        }
    }
    clearInterval(heartbeatTimer);
}

for (const signal of ["SIGINT", "SIGTERM"]) {
    process.once(signal, () => { stopping = true; });
}

run().catch(error => {
    console.error("[Speaker] Worker dừng do lỗi khởi tạo:", error);
    process.exitCode = 1;
});
