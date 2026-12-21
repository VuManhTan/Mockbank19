const crypto = require("crypto");
const { db } = require("./firebase");

const sessions = db.collection("chatbotSessions");
const requests = db.collection("chatbotRequests");
const heartbeats = db.collection("workerHeartbeats");
const settings = db.collection("appSettings");
const SESSION_TTL_MS = 4 * 60 * 60 * 1000;
const REQUEST_TTL_MS = 24 * 60 * 60 * 1000;
const MAX_TEXT_LENGTH = 1500;
const MAX_PENDING_PER_SESSION = 5;
const MAX_REQUESTS_PER_SESSION = 30;
const MAX_ATTEMPTS = 3;
const LEASE_MS = 5 * 60 * 1000;
const UI_ACTION_TYPES = new Set([
    "SHOW_MENU", "OPEN_CART", "CLOSE_CART", "SEARCH_PRODUCT", "SCROLL_TO_PRODUCT", "OPEN_PRODUCT_DETAILS",
    "HIGHLIGHT_PRODUCT", "ADD_TO_CART", "REMOVE_FROM_CART", "UPDATE_QUANTITY",
    "SELECT_TABLE", "SELECT_PAYMENT_METHOD", "SHOW_TABLE_SELECTION", "SHOW_ORDER_SUMMARY", "OPEN_CHECKOUT", "CLOSE_CHATBOT"
]);
const BRIDGE_SECRET = process.env.CHATBOT_BRIDGE_SECRET || "";
let lastChatbotHeartbeatWrite = 0;
let availabilityCache = null;
let availabilityCacheUntil = 0;

function hash(value) {
    return crypto.createHash("sha256").update(String(value)).digest("hex");
}

function safeEqual(left, right) {
    const a = Buffer.from(String(left || ""));
    const b = Buffer.from(String(right || ""));
    return a.length === b.length && a.length > 0 && crypto.timingSafeEqual(a, b);
}

function requireBridgeSecret(value) {
    if (!BRIDGE_SECRET || !safeEqual(value, BRIDGE_SECRET)) {
        const error = new Error("CHATBOT_BRIDGE_UNAUTHORIZED");
        error.status = 401;
        throw error;
    }
}

function sanitizeUiActions(actions) {
    if (!Array.isArray(actions)) return [];
    return actions.slice(0, 20).flatMap(action => {
        if (!action || typeof action !== "object" || !UI_ACTION_TYPES.has(action.type)) return [];
        const type = action.type;
        if (type === "SEARCH_PRODUCT") return typeof action.keyword === "string" && action.keyword.trim() ? [{ type, keyword: action.keyword.trim().slice(0, 100) }] : [];
        if (["SCROLL_TO_PRODUCT", "HIGHLIGHT_PRODUCT", "OPEN_PRODUCT_DETAILS", "ADD_TO_CART", "REMOVE_FROM_CART", "UPDATE_QUANTITY"].includes(type)) {
            if (typeof action.productId !== "string" || !action.productId || action.productId.length > 120) return [];
            if (type === "ADD_TO_CART") {
                const quantity = Number(action.quantity);
                if (!Number.isInteger(quantity) || quantity < 1 || quantity > 99) return [];
                return [{ type, productId: action.productId, quantity, note: String(action.note || "").slice(0, 200) }];
            }
            if (type === "UPDATE_QUANTITY") {
                const quantity = Number(action.quantity);
                if (!Number.isInteger(quantity) || quantity < 0 || quantity > 99) return [];
                return [{ type, productId: action.productId, quantity }];
            }
            return [{ type, productId: action.productId }];
        }
        if (type === "SELECT_TABLE") return /^0[1-4]$/.test(String(action.tableId || "")) ? [{ type, tableId: String(action.tableId) }] : [];
        if (type === "SELECT_PAYMENT_METHOD") return ["QR", "CASH"].includes(String(action.paymentMethod || "").toUpperCase()) ? [{ type, paymentMethod: String(action.paymentMethod).toUpperCase() }] : [];
        return [{ type }];
    });
}

function sanitizeActionResults(results) {
    if (!Array.isArray(results)) return [];
    return results.slice(0, 20).map(result => ({
        type: UI_ACTION_TYPES.has(result?.type) ? result.type : "UNKNOWN",
        success: result?.success === true,
        message: String(result?.message || "").slice(0, 200),
        productIds: Array.isArray(result?.productIds) ? result.productIds.map(String).slice(0, 20) : [],
        summary: result?.summary && typeof result.summary === "object" ? {
            tableId: /^0[1-4]$/.test(String(result.summary.tableId || "")) ? String(result.summary.tableId) : null,
            total: Number.isSafeInteger(Number(result.summary.total)) ? Number(result.summary.total) : 0,
            items: Array.isArray(result.summary.items) ? result.summary.items.slice(0, 50).map(item => ({
                id: String(item.id || "").slice(0, 120),
                name: String(item.name || "").slice(0, 120),
                quantity: Number.isInteger(Number(item.quantity)) ? Number(item.quantity) : 0
            })) : []
        } : null
    }));
}

async function lastActionContext(sessionId) {
    const snapshot = await requests.where("sessionId", "==", sessionId).limit(30).get();
    const previous = snapshot.docs
        .filter(doc => Array.isArray(doc.get("uiActionResults")) && doc.get("uiActionResults").length && !doc.get("uiActionContextDeliveredAt"))
        .sort((a, b) => String(b.get("createdAt")).localeCompare(String(a.get("createdAt"))))[0];
    return previous ? { requestId: previous.id, results: previous.get("uiActionResults") } : { requestId: null, results: [] };
}

async function recordChatbotHeartbeat() {
    if (Date.now() - lastChatbotHeartbeatWrite < 25_000) return;
    lastChatbotHeartbeatWrite = Date.now();
    await heartbeats.doc("chatbot").set({ lastSeen: new Date().toISOString() }, { merge: true });
}

async function getAvailability() {
    if (availabilityCache && Date.now() < availabilityCacheUntil) return availabilityCache;
    const [chatbot, speaker] = await Promise.all([
        heartbeats.doc("chatbot").get(),
        heartbeats.doc("speaker").get()
    ]);
    const fresh = snapshot => snapshot.exists && Date.now() - Date.parse(snapshot.get("lastSeen") || "") < 60_000;
    availabilityCache = { chatbotAvailable: fresh(chatbot), speakerAvailable: fresh(speaker) };
    availabilityCacheUntil = Date.now() + 15_000;
    return availabilityCache;
}

async function createSession() {
    const availability = await getAvailability();
    const sessionId = crypto.randomUUID();
    const sessionToken = crypto.randomBytes(32).toString("base64url");
    const now = Date.now();
    await sessions.doc(sessionId).create({
        tokenHash: hash(sessionToken),
        status: "ACTIVE",
        createdAt: new Date(now).toISOString(),
        expiresAt: new Date(now + SESSION_TTL_MS).toISOString(),
        cartItems: [], tableId: null, cartVersion: 0, historyVersion: 0, historyClearing: false
    });
    return { sessionId, sessionToken, expiresAt: new Date(now + SESSION_TTL_MS).toISOString(), availability };
}

async function createKioskSession() {
    const created = await createSession();
    await settings.doc("integratedChatbotKiosk").set({ sessionId: created.sessionId, updatedAt: new Date().toISOString() });
    return { ...created, channel: "KIOSK" };
}

async function getKioskSession() {
    const active = await settings.doc("integratedChatbotKiosk").get();
    if (!active.exists) return null;
    const session = await sessions.doc(String(active.get("sessionId") || "")).get();
    if (!session.exists || session.get("status") !== "ACTIVE" || Date.parse(session.get("expiresAt") || "") <= Date.now()) return null;
    return { sessionId: session.id, historyVersion: Number(session.get("historyVersion") || 0) };
}

async function beginTerminalTurn(sessionId, requestId, text) {
    const session = await sessions.doc(String(sessionId || "")).get();
    if (!session.exists || session.get("status") !== "ACTIVE" || Date.parse(session.get("expiresAt") || "") <= Date.now()) throw Object.assign(new Error("CHAT_SESSION_INVALID"), { status: 401 });
    if (session.get("historyClearing")) throw Object.assign(new Error("CHAT_HISTORY_CLEARING"), { status: 409 });
    if (typeof requestId !== "string" || !/^[a-zA-Z0-9_-]{12,80}$/.test(requestId)) throw Object.assign(new Error("CHAT_REQUEST_ID_INVALID"), { status: 400 });
    const cleanText = String(text || "").trim().slice(0, MAX_TEXT_LENGTH);
    if (!cleanText) throw Object.assign(new Error("CHAT_MESSAGE_INVALID"), { status: 400 });
    const now = new Date().toISOString();
    await requests.doc(requestId).create({ sessionId, kind: "TERMINAL", source: "PI_TERMINAL", text: cleanText, transcript: cleanText, answer: null, actions: [], speak: false, status: "PROCESSING", createdAt: now, updatedAt: now, cartOperationIds: [] });
    return { requestId };
}

async function completeTerminalTurn(sessionId, requestId, answer, actions) {
    const ref = requests.doc(String(requestId || ""));
    await db.runTransaction(async tx => {
        const snap = await tx.get(ref);
        if (!snap.exists || snap.get("sessionId") !== sessionId || snap.get("source") !== "PI_TERMINAL" || snap.get("status") !== "PROCESSING") throw Object.assign(new Error("TERMINAL_TURN_INVALID"), { status: 404 });
        tx.update(ref, { status: "DONE", answer: String(answer || "").slice(0, 6000), actions: sanitizeUiActions(actions), speakerStatus: "SPEAKING", speakerUpdatedAt: new Date().toISOString(), updatedAt: new Date().toISOString() });
    });
    return { success: true };
}

async function finishTerminalSpeech(sessionId, requestId) {
    const ref = requests.doc(String(requestId || ""));
    await db.runTransaction(async tx => {
        const snap = await tx.get(ref);
        if (!snap.exists || snap.get("sessionId") !== sessionId || snap.get("source") !== "PI_TERMINAL") return;
        tx.update(ref, { speakerStatus: "DONE", speakerUpdatedAt: new Date().toISOString() });
    });
    return { success: true };
}

async function getSessionCart(sessionId, token) {
    const snapshot = token ? await authorizeSession(sessionId, token) : await sessions.doc(sessionId).get();
    if (!snapshot?.exists) { const error = new Error("CHAT_SESSION_INVALID"); error.status = 401; throw error; }
    const data = snapshot.data();
    if (data.status !== "ACTIVE" || Date.parse(data.expiresAt || "") <= Date.now()) { const error = new Error("CHAT_SESSION_INVALID"); error.status = 401; throw error; }
    return { items: Array.isArray(data.cartItems) ? data.cartItems : [], tableId: data.tableId || null, version: Number(data.cartVersion || 0) };
}


async function mutateSessionCart(sessionId, action, token) {
    if (token && !(await authorizeSession(sessionId, token))) { const error = new Error("CHAT_SESSION_INVALID"); error.status = 401; throw error; }
    const type = String(action?.type || "");
    const requestId = String(action?.requestId || "");
    const operationId = String(action?.operationId || "");
    if ((requestId || operationId) && (!/^[a-zA-Z0-9_-]{12,80}$/.test(requestId) || !/^[a-f0-9]{64}$/.test(operationId))) {
        const error = new Error("CART_OPERATION_INVALID"); error.status = 400; throw error;
    }
    const validTypes = new Set(["ADD_ITEM", "REMOVE_ITEM", "SET_QUANTITY", "SET_NOTE", "CLEAR_CART", "SELECT_TABLE", "REPLACE_CART"]);
    if (!validTypes.has(type)) { const error = new Error("CART_ACTION_INVALID"); error.status = 400; throw error; }
    const products = type === "ADD_ITEM" || type === "REPLACE_CART" ? await require("./orders").getProducts() : [];
    const catalog = new Map(products.filter(p => ["rice", "food", "noodles", "drinks"].includes(p.category)).map(p => [p.id, p]));
    const ref = sessions.doc(sessionId);
    const requestRef = requestId ? requests.doc(requestId) : null;
    return db.runTransaction(async tx => {
        const snap = await tx.get(ref);
        if (!snap.exists || snap.get("status") !== "ACTIVE" || Date.parse(snap.get("expiresAt") || "") <= Date.now()) { const error = new Error("CHAT_SESSION_INVALID"); error.status = 401; throw error; }
        const requestSnapshot = requestRef ? await tx.get(requestRef) : null;
        if (requestRef && (!requestSnapshot?.exists || requestSnapshot.get("sessionId") !== sessionId || !["PROCESSING", "DONE"].includes(requestSnapshot.get("status")))) {
            const error = new Error("CART_OPERATION_INVALID"); error.status = 409; throw error;
        }
        let items = Array.isArray(snap.get("cartItems")) ? snap.get("cartItems").map(i => ({ ...i })) : [];
        let tableId = snap.get("tableId") || null;
        const priorOperationIds = requestRef && Array.isArray(requestSnapshot.get("cartOperationIds")) ? requestSnapshot.get("cartOperationIds") : [];
        if (operationId && priorOperationIds.includes(operationId)) {
            return { items, tableId, version: Number(snap.get("cartVersion") || 0) };
        }
        const productId = String(action.productId || "");
        if (type === "SELECT_TABLE") { if (!/^0[1-4]$/.test(String(action.tableId || ""))) throw Object.assign(new Error("CART_ACTION_INVALID"), { status: 400 }); tableId = String(action.tableId); }
        if (type === "CLEAR_CART") items = [];
        if (type === "REPLACE_CART") {
            if (!Array.isArray(action.items) || action.items.length > 30) throw Object.assign(new Error("CART_ACTION_INVALID"), { status: 400 });
            items = action.items.map(input => { const p = catalog.get(String(input.id || input.productId)); const q = Number(input.quantity); if (!p || !Number.isInteger(q) || q < 1 || q > 99) return null; return { id:p.id,name:p.name,price:Number(p.price),imageUrl:p.imageUrl||"",quantity:q,note:String(input.note||"").slice(0,200) }; }).filter(Boolean);
            if (action.tableId && /^0[1-4]$/.test(String(action.tableId))) tableId = String(action.tableId);
        }
        const idx = items.findIndex(i => i.id === productId);
        if (type === "ADD_ITEM") { const p = catalog.get(productId), q = Number(action.quantity || 1); if (!p || !Number.isInteger(q) || q < 1 || q > 99 || (idx >= 0 && items[idx].quantity + q > 99)) throw Object.assign(new Error("CART_ACTION_INVALID"), { status: 400 }); if (idx >= 0) { items[idx].quantity += q; if (action.note) items[idx].note = String(action.note).slice(0,200); } else items.push({id:p.id,name:p.name,price:Number(p.price),imageUrl:p.imageUrl||"",quantity:q,note:String(action.note||"").slice(0,200)}); }
        if (type === "REMOVE_ITEM") items = items.filter(i => i.id !== productId);
        if (type === "SET_QUANTITY") { const q = Number(action.quantity); if (!Number.isInteger(q) || q < 0 || q > 99) throw Object.assign(new Error("CART_ACTION_INVALID"), { status: 400 }); if (idx >= 0) { if (!q) items.splice(idx,1); else items[idx].quantity=q; } }
        if (type === "SET_NOTE" && idx >= 0) items[idx].note = String(action.note||"").slice(0,200);
        const version = Number(snap.get("cartVersion") || 0) + 1;
        tx.update(ref, { cartItems: items, tableId, cartVersion: version, cartUpdatedAt: new Date().toISOString() });
        if (requestRef && operationId) tx.update(requestRef, { cartOperationIds: [...priorOperationIds.filter(id => id !== operationId), operationId].slice(-100) });
        return { items, tableId, version };
    });
}

async function authorizeSession(sessionId, token) {
    if (typeof sessionId !== "string" || !/^[0-9a-f-]{36}$/i.test(sessionId)) return null;
    const snapshot = await sessions.doc(sessionId).get();
    if (!snapshot.exists || snapshot.get("status") !== "ACTIVE") return null;
    if (Date.parse(snapshot.get("expiresAt")) <= Date.now()) return null;
    if (!safeEqual(snapshot.get("tokenHash"), hash(token))) return null;
    if (snapshot.get("historyClearing")) {
        const error = new Error("CHAT_HISTORY_CLEARING");
        error.status = 409;
        throw error;
    }
    return snapshot;
}

async function clearSessionHistory(sessionId, token) {
    const authorized = await authorizeSession(sessionId, token);
    if (!authorized) throw Object.assign(new Error("CHAT_SESSION_INVALID"), { status: 401 });
    const sessionRef = sessions.doc(sessionId);
    const historyVersion = await db.runTransaction(async transaction => {
        const snapshot = await transaction.get(sessionRef);
        if (!snapshot.exists || snapshot.get("status") !== "ACTIVE" || !safeEqual(snapshot.get("tokenHash"), hash(token))) {
            throw Object.assign(new Error("CHAT_SESSION_INVALID"), { status: 401 });
        }
        if (snapshot.get("historyClearing")) throw Object.assign(new Error("CHAT_HISTORY_CLEARING"), { status: 409 });
        const nextVersion = Number(snapshot.get("historyVersion") || 0) + 1;
        transaction.update(sessionRef, {
            historyClearing: true,
            historyVersion: nextVersion,
            historyClearedAt: new Date().toISOString()
        });
        return nextVersion;
    });

    try {
        const [chatRequests, speakerJobs] = await Promise.all([
            requests.where("sessionId", "==", sessionId).get(),
            db.collection("speakerNotifications").where("sessionId", "==", sessionId).get()
        ]);
        const refs = [
            ...chatRequests.docs.map(document => document.ref),
            ...speakerJobs.docs.filter(document => document.get("type") === "CHATBOT").map(document => document.ref)
        ];
        for (let offset = 0; offset < refs.length; offset += 400) {
            const batch = db.batch();
            refs.slice(offset, offset + 400).forEach(ref => batch.delete(ref));
            await batch.commit();
        }
        return { success: true, historyVersion, deletedCount: refs.length };
    } finally {
        await sessionRef.set({ historyClearing: false }, { merge: true });
    }
}

async function enqueueMessage(sessionId, sessionToken, requestId, text, speak = true) {
    const session = await authorizeSession(sessionId, sessionToken);
    if (!session) {
        const error = new Error("CHAT_SESSION_INVALID");
        error.status = 401;
        throw error;
    }
    const availability = await getAvailability();
    if (!availability.chatbotAvailable) {
        const error = new Error("CHATBOT_OFFLINE");
        error.status = 503;
        throw error;
    }
    const cleanText = String(text || "").trim();
    if (!cleanText || cleanText.length > MAX_TEXT_LENGTH) {
        const error = new Error("CHAT_MESSAGE_INVALID");
        error.status = 400;
        throw error;
    }
    if (typeof requestId !== "string" || !/^[a-zA-Z0-9_-]{12,80}$/.test(requestId)) {
        const error = new Error("CHAT_REQUEST_ID_INVALID");
        error.status = 400;
        throw error;
    }

    const sessionRequests = await requests.where("sessionId", "==", sessionId).limit(100).get();
    const customerRequests = sessionRequests.docs.filter(doc => doc.get("source") !== "PI_TERMINAL");
    if (customerRequests.length >= MAX_REQUESTS_PER_SESSION && !customerRequests.some(doc => doc.id === requestId)) {
        const error = new Error("CHAT_SESSION_LIMIT");
        error.status = 429;
        throw error;
    }
    const ref = requests.doc(requestId);
    const pendingCount = customerRequests.filter(doc => ["PENDING", "PROCESSING"].includes(doc.get("status"))).length;
    if (pendingCount >= MAX_PENDING_PER_SESSION && !sessionRequests.docs.some(doc => doc.id === requestId)) {
        const error = new Error("CHAT_QUEUE_FULL");
        error.status = 429;
        throw error;
    }
    const now = new Date().toISOString();
    const actionContext = await lastActionContext(sessionId);
    await db.runTransaction(async transaction => {
        const activeSession = await transaction.get(sessions.doc(sessionId));
        if (!activeSession.exists || activeSession.get("status") !== "ACTIVE" || Date.parse(activeSession.get("expiresAt") || "") <= Date.now()) {
            throw Object.assign(new Error("CHAT_SESSION_INVALID"), { status: 401 });
        }
        if (activeSession.get("historyClearing")) throw Object.assign(new Error("CHAT_HISTORY_CLEARING"), { status: 409 });
        const existing = await transaction.get(ref);
        if (existing.exists) {
            if (existing.get("sessionId") !== sessionId) {
                const error = new Error("CHAT_REQUEST_CONFLICT");
                error.status = 409;
                throw error;
            }
            return;
        }
        const contextRef = actionContext.requestId ? requests.doc(actionContext.requestId) : null;
        const contextSnapshot = contextRef ? await transaction.get(contextRef) : null;
        transaction.create(ref, {
            sessionId,
            kind: "TEXT",
            text: cleanText,
            actionContext: actionContext.results,
            speak: speak !== false,
            status: "PENDING",
            createdAt: now,
            updatedAt: now,
            expiresAt: new Date(Date.now() + REQUEST_TTL_MS).toISOString(),
            attempts: 0,
            answer: null,
            lastError: null
        });
        if (contextRef && contextSnapshot?.exists && !contextSnapshot.get("uiActionContextDeliveredAt")) {
            transaction.update(contextRef, { uiActionContextDeliveredAt: new Date().toISOString() });
        }
    });
    return { requestId, status: "PENDING" };
}

async function enqueueAudio(sessionId, sessionToken, requestId, audio, speak = true) {
    const session = await authorizeSession(sessionId, sessionToken);
    if (!session) {
        const error = new Error("CHAT_SESSION_INVALID");
        error.status = 401;
        throw error;
    }
    const availability = await getAvailability();
    if (!availability.chatbotAvailable) {
        const error = new Error("CHATBOT_OFFLINE");
        error.status = 503;
        throw error;
    }
    if (typeof requestId !== "string" || !/^[a-zA-Z0-9_-]{12,80}$/.test(requestId)) {
        const error = new Error("CHAT_REQUEST_ID_INVALID");
        error.status = 400;
        throw error;
    }
    if (!Buffer.isBuffer(audio) || audio.length < 44 || audio.length > 500 * 1024 || audio.toString("ascii", 0, 4) !== "RIFF" || audio.toString("ascii", 8, 12) !== "WAVE") {
        const error = new Error("CHAT_AUDIO_INVALID");
        error.status = 400;
        throw error;
    }
    const sessionRequests = await requests.where("sessionId", "==", sessionId).limit(100).get();
    const customerRequests = sessionRequests.docs.filter(doc => doc.get("source") !== "PI_TERMINAL");
    if (customerRequests.length >= MAX_REQUESTS_PER_SESSION) {
        const error = new Error("CHAT_SESSION_LIMIT");
        error.status = 429;
        throw error;
    }
    const pendingCount = customerRequests.filter(doc => ["PENDING", "PROCESSING"].includes(doc.get("status"))).length;
    if (pendingCount >= MAX_PENDING_PER_SESSION) {
        const error = new Error("CHAT_QUEUE_FULL");
        error.status = 429;
        throw error;
    }
    const ref = requests.doc(requestId);
    const now = new Date().toISOString();
    const actionContext = await lastActionContext(sessionId);
    await db.runTransaction(async transaction => {
        const activeSession = await transaction.get(sessions.doc(sessionId));
        if (!activeSession.exists || activeSession.get("status") !== "ACTIVE" || Date.parse(activeSession.get("expiresAt") || "") <= Date.now()) {
            throw Object.assign(new Error("CHAT_SESSION_INVALID"), { status: 401 });
        }
        if (activeSession.get("historyClearing")) throw Object.assign(new Error("CHAT_HISTORY_CLEARING"), { status: 409 });
        const existing = await transaction.get(ref);
        if (existing.exists) {
            if (existing.get("sessionId") !== sessionId) {
                const error = new Error("CHAT_REQUEST_CONFLICT");
                error.status = 409;
                throw error;
            }
            return;
        }
        const contextRef = actionContext.requestId ? requests.doc(actionContext.requestId) : null;
        const contextSnapshot = contextRef ? await transaction.get(contextRef) : null;
        transaction.create(ref, {
            sessionId,
            kind: "AUDIO",
            audioBase64: audio.toString("base64"),
            actionContext: actionContext.results,
            text: null,
            transcript: null,
            speak: speak !== false,
            status: "PENDING",
            createdAt: now,
            updatedAt: now,
            expiresAt: new Date(Date.now() + REQUEST_TTL_MS).toISOString(),
            attempts: 0,
            answer: null,
            lastError: null
        });
        if (contextRef && contextSnapshot?.exists && !contextSnapshot.get("uiActionContextDeliveredAt")) {
            transaction.update(contextRef, { uiActionContextDeliveredAt: new Date().toISOString() });
        }
    });
    return { requestId, status: "PENDING" };
}

async function listMessages(sessionId, sessionToken, since = "") {
    const session = await authorizeSession(sessionId, sessionToken);
    if (!session) {
        const error = new Error("CHAT_SESSION_INVALID");
        error.status = 401;
        throw error;
    }
    let messageQuery = requests.where("sessionId", "==", sessionId);
    const sinceTime = Date.parse(String(since || ""));
    if (Number.isFinite(sinceTime) && sinceTime > 0) {
        messageQuery = messageQuery
            .where("updatedAt", ">=", new Date(sinceTime).toISOString())
            .orderBy("updatedAt", "asc");
    }
    const snapshot = await messageQuery.limit(50).get();
    const messages = snapshot.docs.map(doc => {
        const value = doc.data();
        return {
            requestId: doc.id,
            text: value.text,
            transcript: value.transcript || null,
            answer: value.answer || null,
            action: value.action || null,
            actions: sanitizeUiActions(value.actions),
            speak: value.speak !== false,
            status: value.status,
            audioStatus: value.speakerStatus || null,
            lastError: value.lastError || null,
            createdAt: value.createdAt,
            updatedAt: value.updatedAt
        };
    }).sort((a, b) => String(a.createdAt).localeCompare(String(b.createdAt)));
    return {
        messages,
        historyVersion: Number(session.get("historyVersion") || 0),
        cart: {
            items: Array.isArray(session.get("cartItems")) ? session.get("cartItems") : [],
            tableId: session.get("tableId") || null,
            version: Number(session.get("cartVersion") || 0)
        },
        availability: await getAvailability()
    };
}

async function recordUiActionResults(sessionId, sessionToken, requestId, results) {
    const session = await authorizeSession(sessionId, sessionToken);
    if (!session) {
        const error = new Error("CHAT_SESSION_INVALID");
        error.status = 401;
        throw error;
    }
    if (typeof requestId !== "string" || !/^[a-zA-Z0-9_-]{12,80}$/.test(requestId)) {
        const error = new Error("CHAT_REQUEST_ID_INVALID");
        error.status = 400;
        throw error;
    }
    const ref = requests.doc(String(requestId || ""));
    const safeResults = sanitizeActionResults(results);
    await db.runTransaction(async transaction => {
        const snapshot = await transaction.get(ref);
        if (!snapshot.exists || snapshot.get("sessionId") !== sessionId || snapshot.get("status") !== "DONE") {
            const error = new Error("CHAT_ACTION_RESULT_INVALID");
            error.status = 404;
            throw error;
        }
        transaction.update(ref, { uiActionResults: safeResults, uiActionsAppliedAt: new Date().toISOString() });
    });
    return { success: true, results: safeResults };
}

async function cancelSessionAudio(sessionId, sessionToken) {
    const session = await authorizeSession(sessionId, sessionToken);
    if (!session) {
        const error = new Error("CHAT_SESSION_INVALID");
        error.status = 401;
        throw error;
    }
    const turns = await requests.where("sessionId", "==", sessionId).limit(50).get();
    for (const turn of turns.docs.filter(doc => ["PENDING", "PROCESSING"].includes(doc.get("status")))) {
        await db.runTransaction(async transaction => {
            const ref = requests.doc(turn.id);
            const current = await transaction.get(ref);
            if (current.exists && ["PENDING", "PROCESSING"].includes(current.get("status"))) transaction.update(ref, { cancelAudioRequested: true, updatedAt: new Date().toISOString() });
        });
    }
    const snapshot = await db.collection("speakerNotifications").where("sessionId", "==", sessionId).limit(50).get();
    let cancelled = 0;
    for (const candidate of snapshot.docs.filter(doc => doc.get("type") === "CHATBOT" && ["PENDING", "PROCESSING"].includes(doc.get("status")))) {
        await db.runTransaction(async transaction => {
            const jobRef = db.collection("speakerNotifications").doc(candidate.id);
            const requestRef = candidate.get("requestId") ? requests.doc(candidate.get("requestId")) : null;
            const [job, request] = await Promise.all([
                transaction.get(jobRef),
                requestRef ? transaction.get(requestRef) : Promise.resolve(null)
            ]);
            if (!job.exists || job.get("type") !== "CHATBOT") return;
            const status = job.get("status");
            if (status === "PENDING") {
                transaction.update(jobRef, { status: "CANCELLED", cancelRequested: true, workerId: null, leaseUntil: null, updatedAt: new Date().toISOString() });
                if (requestRef && request?.exists) transaction.update(requestRef, { speakerStatus: "CANCELLED", speakerUpdatedAt: new Date().toISOString() });
                cancelled += 1;
            } else if (status === "PROCESSING") {
                transaction.update(jobRef, { cancelRequested: true, updatedAt: new Date().toISOString() });
                if (requestRef && request?.exists) transaction.update(requestRef, { speakerStatus: "CANCEL_REQUESTED", speakerUpdatedAt: new Date().toISOString() });
            }
        });
    }
    return { cancelled };
}

async function claimNextMessage() {
    const queue = await requests.where("status", "in", ["PENDING", "PROCESSING"]).limit(60).get();
    const now = Date.now();
    const ordered = [
        ...queue.docs.filter(doc => doc.get("status") === "PENDING"),
        ...queue.docs.filter(doc => doc.get("status") === "PROCESSING" && Date.parse(doc.get("leaseUntil") || "") <= now)
    ].sort((a, b) => String(a.get("createdAt")).localeCompare(String(b.get("createdAt"))));
    for (const candidate of ordered) {
        const claimed = await db.runTransaction(async transaction => {
            const ref = requests.doc(candidate.id);
            const current = await transaction.get(ref);
            if (!current.exists) return null;
            const value = current.data();
            const sessionSnapshot = await transaction.get(sessions.doc(value.sessionId));
            if (sessionSnapshot.exists && sessionSnapshot.get("historyClearing")) return null;
            const expiredLease = value.status === "PROCESSING" && Date.parse(value.leaseUntil || "") <= Date.now();
            if (value.status !== "PENDING" && !expiredLease) return null;
            if (Number(value.attempts || 0) >= MAX_ATTEMPTS) {
                transaction.update(ref, { status: "FAILED", lastError: "Chatbot bridge worker không phản hồi.", updatedAt: new Date().toISOString() });
                return null;
            }
            transaction.update(ref, {
                status: "PROCESSING",
                attempts: Number(value.attempts || 0) + 1,
                leaseUntil: new Date(Date.now() + LEASE_MS).toISOString(),
                updatedAt: new Date().toISOString()
            });
            return {
                requestId: candidate.id,
                sessionId: value.sessionId,
                historyVersion: Number(sessionSnapshot.get("historyVersion") || 0),
                kind: value.kind || "TEXT",
                text: value.text,
            actionContext: value.actionContext || [],
                audioBase64: value.audioBase64 || null
            };
        });
        if (claimed) return claimed;
    }
    return null;
}

async function completeMessage(requestId, answer, failure, transcript = null, action = null, actions = null) {
    const ref = requests.doc(String(requestId || ""));
    const safeAction = action && ["order_created", "checkout"].includes(action.type)
        ? JSON.parse(JSON.stringify(action))
        : null;
    await db.runTransaction(async transaction => {
        const snapshot = await transaction.get(ref);
        if (!snapshot.exists || snapshot.get("status") !== "PROCESSING") return;
        const speakerRef = db.collection("speakerNotifications").doc(`chatbot-${requestId}`);
        const shouldSpeak = !failure && !snapshot.get("cancelAudioRequested") && snapshot.get("speak") !== false && String(answer || "").trim();
        const speakerSnapshot = shouldSpeak ? await transaction.get(speakerRef) : null;
        const patch = {
            status: failure ? "FAILED" : "DONE",
            updatedAt: new Date().toISOString(),
            leaseUntil: null,
            answer: failure ? null : String(answer || "").slice(0, 6000),
            transcript: transcript ? String(transcript).slice(0, MAX_TEXT_LENGTH) : null,
            action: failure ? null : safeAction,
            actions: failure ? [] : sanitizeUiActions(actions),
            speakerNotificationId: shouldSpeak ? speakerRef.id : null,
            speakerStatus: shouldSpeak ? (speakerSnapshot?.exists ? speakerSnapshot.get("status") : "PENDING") : null,
            audioBase64: null,
            lastError: failure ? String(failure).slice(0, 500) : null
        };
        transaction.update(ref, patch);
        if (shouldSpeak && !speakerSnapshot?.exists) {
            transaction.create(speakerRef, {
                notificationId: speakerRef.id,
                type: "CHATBOT",
                requestId: String(requestId),
                sessionId: snapshot.get("sessionId"),
                text: String(answer).slice(0, 6000),
                priority: 10,
                status: "PENDING",
                attempts: 0,
                createdAt: new Date().toISOString(),
                playedAt: null,
                workerId: null,
                leaseUntil: null,
                retryAfter: null,
                lastError: null
            });
        }
    });
}

async function enqueueLocalSpeech(text) {
    const cleanText = String(text || "").trim().slice(0, 6000);
    if (!cleanText) throw new Error("CHAT_SPEECH_EMPTY");
    const jobId = `chatbot-local-${crypto.randomUUID()}`;
    await db.collection("speakerNotifications").doc(jobId).create({
        notificationId: jobId,
        type: "CHATBOT",
        text: cleanText,
        priority: 10,
        status: "PENDING",
        attempts: 0,
        createdAt: new Date().toISOString(),
        playedAt: null,
        workerId: null,
        leaseUntil: null,
        retryAfter: null,
        lastError: null
    });
    return jobId;
}

async function getSpeakerJob(jobId) {
    const snapshot = await db.collection("speakerNotifications").doc(String(jobId || "")).get();
    return snapshot.exists ? {
        jobId: snapshot.id,
        status: snapshot.get("status"),
        playbackStatus: snapshot.get("playbackStatus") || null,
        lastError: snapshot.get("lastError") || null
    } : null;
}

module.exports = {
    createSession,
    createKioskSession,
    getKioskSession,
    beginTerminalTurn,
    completeTerminalTurn,
    finishTerminalSpeech,
    getSessionCart,
    mutateSessionCart,
    recordChatbotHeartbeat,
    enqueueMessage,
    enqueueAudio,
    listMessages,
    clearSessionHistory,
    recordUiActionResults,
    cancelSessionAudio,
    claimNextMessage,
    completeMessage,
    enqueueLocalSpeech,
    getSpeakerJob,
    requireBridgeSecret
};
