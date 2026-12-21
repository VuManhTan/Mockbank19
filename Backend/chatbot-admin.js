const crypto = require("crypto");
const { db } = require("./firebase");
const { loginAdmin } = require("./auth");

const IDLE_TTL_MS = Math.max(60_000, Number(process.env.CHATBOT_ADMIN_IDLE_TTL_MS) || 5 * 60_000);
const ABSOLUTE_TTL_MS = 12 * 60 * 60_000;
const sessions = new Map();
const REPORT_INTENTS = new Set([
    "unknown", "revenue_today", "revenue_yesterday", "revenue_month", "revenue_week",
    "revenue_total", "revenue_compare", "revenue_growth", "revenue_highest_day",
    "orders_today", "orders_paid", "orders_paid_today", "orders_unpaid", "orders_unpaid_today",
    "orders_payment_outcomes", "orders_payment_outcomes_today",
    "orders_select", "orders_details", "orders_details_today", "orders_details_all",
    "orders_cancelled", "orders_cancelled_today", "orders_month", "orders_latest", "orders_list_today",
    "products_count", "products_list", "products_price", "products_stock", "products_bestsellers",
    "products_sold_today", "transactions_today", "transactions_today_total", "transactions_total",
    "transactions_latest", "transactions_list_today", "transactions_successful_today",
    "transactions_successful_total",
]);

function tokenHash(token) {
    return crypto.createHash("sha256").update(String(token || "")).digest("hex");
}

function cleanupSessions(now = Date.now()) {
    for (const [hash, session] of sessions) {
        if (now - session.lastActivityAt >= IDLE_TTL_MS || now - session.createdAt >= ABSOLUTE_TTL_MS) sessions.delete(hash);
    }
}

function createDeviceSession() {
    const username = process.env.ADMIN_USERNAME || "admin";
    const password = process.env.ADMIN_PASSWORD;
    if (!password) throw new Error("Admin authentication is not configured.");
    const admin = loginAdmin({ username, password });
    if (!admin) throw new Error("Admin authentication failed.");
    cleanupSessions();
    const token = crypto.randomBytes(32).toString("base64url");
    const now = Date.now();
    sessions.set(tokenHash(token), {
        username: admin.username,
        createdAt: now,
        lastActivityAt: now,
        lastIntent: null,
        revenueContext: null,
    });
    return { token, username: admin.username, expiresInSeconds: Math.floor(IDLE_TTL_MS / 1000) };
}

function verifyDeviceSession(token) {
    cleanupSessions();
    const session = sessions.get(tokenHash(token));
    if (!session) return null;
    session.lastActivityAt = Date.now();
    return session;
}

function revokeDeviceSession(token) {
    return sessions.delete(tokenHash(token));
}

function normalize(text) {
    return String(text || "").toLowerCase().replace(/đ/g, "d").normalize("NFD")
        .replace(/[\u0300-\u036f]/g, "").replace(/[^a-z0-9]+/g, " ").trim();
}

function asDate(value) {
    if (value === undefined || value === null || value === "") return new Date(NaN);
    if (typeof value?.toDate === "function") return value.toDate();
    if (value instanceof Date) return value;
    if (typeof value === "number") return new Date(value);
    return new Date(value || 0);
}

function dateKey(value) {
    const date = asDate(value);
    if (!Number.isFinite(date.getTime())) return "";
    if (!Number.isFinite(date.getTime())) return "";
    const parts = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Ho_Chi_Minh", year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(date);
    const record = Object.fromEntries(parts.map(part => [part.type, part.value]));
    return `${record.year}-${record.month}-${record.day}`;
}

function todayKey() { return dateKey(new Date()); }
function shiftDate(key, days) {
    const [year, month, day] = key.split("-").map(Number);
    return new Date(Date.UTC(year, month - 1, day + days)).toISOString().slice(0, 10);
}
function mondayOf(key) {
    const [year, month, day] = key.split("-").map(Number);
    const weekday = new Date(Date.UTC(year, month - 1, day)).getUTCDay();
    return shiftDate(key, -(weekday === 0 ? 6 : weekday - 1));
}
function money(amount) { return `${Math.round(Number(amount) || 0).toLocaleString("vi-VN")} đồng`; }

function paymentState(order) {
    const payment = String(order.paymentStatus || "").toUpperCase();
    const status = String(order.status || "").toUpperCase();
    if (payment === "PAID" || status === "PAID") return "paid";
    if (["PENDING", "UNPAID"].includes(payment) || status === "UNPAID") return "unpaid";
    return "other";
}

function cancelled(order) {
    return [order.orderStatus, order.status].some(value => ["CANCELLED", "CANCELED"].includes(String(value || "").toUpperCase()));
}

function transactionKey(transaction) {
    return String(transaction.transferId || transaction.transactionId || transaction.id);
}

function uniqueTransactions(records) {
    const result = new Map();
    for (const item of records) {
        const key = transactionKey(item);
        const prior = result.get(key);
        if (!prior || (item.direction === "OUT" && prior.direction !== "OUT")) result.set(key, item);
    }
    return [...result.values()];
}

function resolveIntent(question, session) {
    const text = normalize(question);
    const asksOrderField = /\b(mon|ban|tong tien|gia|thoi gian|luc nao|trang thai|thanh toan|ma don|tat ca|day du)\b/.test(text);
    if (session.selectedOrderId && asksOrderField && !text.includes("don hang")) return "orders_details";
    if (text.includes("ma don")) return asksOrderField && !/^.*ma don\s+[a-z]{1,8}[\s-]*\d{2,}\s*$/.test(text) ? "orders_details" : "orders_select";
    if (/^(con )?hom qua$/.test(text) && String(session.lastIntent || "").startsWith("revenue_")) return "revenue_yesterday";
    if ((text.includes("phan tram") || text.includes("tang bao nhieu")) && session.revenueContext) return "revenue_growth";
    if (text.includes("so sanh") && text.includes("doanh thu")) return "revenue_compare";
    if (text.includes("ngay nao") && text.includes("doanh thu cao nhat")) return "revenue_highest_day";
    if (text.includes("doanh thu") || text.includes("tien ban hang")) {
        if (text.includes("hom qua")) return "revenue_yesterday";
        if (text.includes("thang nay")) return "revenue_month";
        if (text.includes("tuan nay")) return "revenue_week";
        if (text.includes("hom nay")) return "revenue_today";
        return "revenue_total";
    }
    if (text.includes("don hang")) {
        const today = text.includes("hom nay");
        if (text.includes("chi tiet") || text.includes("thong tin") || text.includes("doc don")) {
            if (text.includes("tat ca") || text.includes("tung don") || text.includes("cac don")) {
                return today ? "orders_details_today" : "orders_details_all";
            }
            return "orders_details";
        }
        if (text.includes("ma don") && !text.includes("bao nhieu") && !text.includes("la gi")) return "orders_select";
        if (text.includes("that bai") || text.includes("thanh cong") || text.includes("ket qua thanh toan")) {
            return today ? "orders_payment_outcomes_today" : "orders_payment_outcomes";
        }
        if (text.includes("moi nhat") || text.includes("gan nhat")) return "orders_latest";
        if (text.includes("liet ke") || text.includes("danh sach")) return "orders_list_today";
        if (text.includes("huy")) return today ? "orders_cancelled_today" : "orders_cancelled";
        if (text.includes("chua thanh toan") || text.includes("chua tra")) return today ? "orders_unpaid_today" : "orders_unpaid";
        if (text.includes("da thanh toan") || text.includes("da tra")) return today ? "orders_paid_today" : "orders_paid";
        if (text.includes("thang nay")) return "orders_month";
        return "orders_today";
    }
    if (text.includes("san pham") || text.includes("mon an") || text.includes("mon ban")) {
        if (text.includes("het hang") || text.includes("ton kho") || text.includes("con bao nhieu")) return "products_stock";
        if (text.includes("ban chay") || text.includes("best seller")) return "products_bestsellers";
        if (text.includes("da ban") || text.includes("so luong ban") || text.includes("ban duoc bao nhieu")) return "products_sold_today";
        if (text.includes("danh sach") || text.includes("liet ke") || text.includes("nhung san pham nao")) return "products_list";
        if (text.includes("gia bao nhieu") || text.includes("gia cua")) return "products_price";
        return "products_count";
    }
    if (text.includes("gia bao nhieu") || text.includes("gia cua")) return "products_price";
    if (text.includes("giao dich") || text.includes("chuyen khoan")) {
        if (text.includes("gan nhat") || text.includes("moi nhat")) return "transactions_latest";
        if (text.includes("liet ke") || text.includes("danh sach")) return "transactions_list_today";
        if (text.includes("thanh cong")) return text.includes("hom nay") ? "transactions_successful_today" : "transactions_successful_total";
        if (text.includes("hom nay") && (text.includes("tong") || text.includes("bao nhieu tien"))) return "transactions_today_total";
        if (text.includes("tong tien") || text.includes("tong so tien")) return "transactions_total";
        return "transactions_today";
    }
    return null;
}

function orderDate(order) { return dateKey(order.createdAt); }
function paymentDate(order) { return dateKey(order.paidAt || order.paymentConfirmedAt || order.createdAt); }
function shortOrder(order) {
    const status = cancelled(order) ? "đã hủy" : paymentState(order) === "paid" ? "đã thanh toán" : paymentState(order) === "unpaid" ? "chưa thanh toán" : String(order.orderStatus || order.status || "chưa rõ");
    return `Đơn ${order.orderId || order.id}, bàn ${order.tableId || "chưa chọn"}, ${money(order.amount)}, ${status}`;
}

function detailedOrder(order) {
    const id = String(order.orderId || order.id || "không rõ");
    const table = order.tableId ? `bàn ${order.tableId}` : "chưa ghi số bàn";
    const items = Array.isArray(order.items) && order.items.length
        ? order.items.map(item => `${item.name || item.productName || "món chưa rõ"} số lượng ${Number(item.quantity) || 1}${item.note ? `, ghi chú ${item.note}` : ""}`).join("; ")
        : "không có thông tin món trong dữ liệu đơn";
    const createdAt = asDate(order.createdAt);
    const time = Number.isFinite(createdAt.getTime())
        ? createdAt.toLocaleString("vi-VN", { timeZone: "Asia/Ho_Chi_Minh" })
        : "không có thời gian tạo";
    const status = cancelled(order) ? "đã hủy"
        : order.paymentStatus === "PAID" || order.status === "PAID" ? "thanh toán thành công"
            : order.paymentStatus === "FAILED" ? "thanh toán thất bại"
                : "đang chờ thanh toán";
    const reason = order.paymentStatus === "FAILED" && order.paymentFailureReason
        ? ` Lý do thất bại: ${order.paymentFailureReason}.` : "";
    return `Mã đơn ${id}; ${table}; các món: ${items}; tổng tiền ${money(order.amount)}; thời gian tạo ${time}; trạng thái ${status}.${reason}`;
}

function compactId(value) { return normalize(value).replace(/\s+/g, ""); }

function requestedOrderFields(question) {
    const text = normalize(question);
    if (text.includes("tat ca") || text.includes("day du") || text.includes("toan bo thong tin")) {
        return ["id", "table", "items", "amount", "time", "status"];
    }
    const fields = [];
    if (text.includes("ma don")) fields.push("id");
    if (text.includes("ban so") || /\bban\b/.test(text)) fields.push("table");
    if (text.includes("mon") || text.includes("san pham") || text.includes("mon gi")) fields.push("items");
    if (text.includes("tong tien") || text.includes("bao nhieu tien") || text.includes("gia tri")) fields.push("amount");
    if (text.includes("thoi gian") || text.includes("luc nao") || text.includes("ngay nao")) fields.push("time");
    if (text.includes("trang thai") || text.includes("thanh toan") || text.includes("that bai") || text.includes("thanh cong")) fields.push("status");
    return [...new Set(fields)];
}

function formatOrderFields(order, fields) {
    const id = String(order.orderId || order.id || "không rõ");
    const paymentStatus = cancelled(order) ? "đã hủy"
        : order.paymentStatus === "PAID" || order.status === "PAID" ? "thanh toán thành công"
            : order.paymentStatus === "FAILED" ? `thanh toán thất bại${order.paymentFailureReason ? `, lý do ${order.paymentFailureReason}` : ""}`
                : "đang chờ thanh toán";
    const createdAt = asDate(order.createdAt);
    const values = {
        id: `Mã đơn ${id}`,
        table: order.tableId ? `Bàn ${order.tableId}` : "Đơn này chưa lưu số bàn",
        items: Array.isArray(order.items) && order.items.length
            ? `Các món: ${order.items.map(item => `${item.name || item.productName || "món chưa rõ"}, số lượng ${Number(item.quantity) || 1}${item.note ? `, ghi chú ${item.note}` : ""}`).join("; ")}`
            : "Đơn này không có thông tin món được lưu",
        amount: `Tổng tiền ${money(order.amount)}`,
        time: Number.isFinite(createdAt.getTime())
            ? `Thời gian tạo ${createdAt.toLocaleString("vi-VN", { timeZone: "Asia/Ho_Chi_Minh" })}`
            : "Đơn này không có thời gian tạo được lưu",
        status: `Trạng thái ${paymentStatus}`,
    };
    return fields.map(field => values[field]).join(". ");
}

async function queryAdminReport(question, session, requestedIntent) {
    // The LLM may choose only a known read-only report. Unknown values fall
    // back to the server's parser; no model-provided query reaches Firestore.
    const requested = String(requestedIntent || "");
    const intent = requested && requested !== "unknown" && REPORT_INTENTS.has(requested)
        ? requested
        : resolveIntent(question, session);
    if (!intent) return { answer: "Mình chưa rõ yêu cầu quản trị. Bạn có thể hỏi doanh thu, đơn hàng, sản phẩm hoặc giao dịch.", data: null, intent: "unknown" };

    const needsOrders = intent.startsWith("revenue_") || intent.startsWith("orders_") || intent.startsWith("products_sold") || intent === "products_bestsellers";
    const needsProducts = intent.startsWith("products_");
    const needsTransactions = intent.startsWith("transactions_");
    const [orderSnapshot, productSnapshot, transactionSnapshot, settlementSnapshot] = await Promise.all([
        needsOrders ? db.collection("orders").get() : Promise.resolve(null),
        needsProducts ? db.collection("products").get() : Promise.resolve(null),
        needsTransactions ? db.collection("bankTransactions").get() : Promise.resolve(null),
        intent.startsWith("revenue_") ? db.collection("bankOrderSettlements").get() : Promise.resolve(null),
    ]);
    const orders = (orderSnapshot?.docs || []).map(document => ({ id: document.id, ...document.data() }));
    const products = (productSnapshot?.docs || []).map(document => ({ id: document.id, ...document.data() })).filter(product => product.active !== false);
    const transactions = uniqueTransactions((transactionSnapshot?.docs || []).map(document => ({ id: document.id, ...document.data() })));
    const refundedOrderIds = new Set((settlementSnapshot?.docs || []).filter(document => String(document.get("status") || "").toUpperCase() === "REFUNDED").map(document => document.id));
    const paidOrders = orders.filter(order => paymentState(order) === "paid" && !cancelled(order) && !refundedOrderIds.has(String(order.orderId || order.id)));
    const today = todayKey();
    const yesterday = shiftDate(today, -1);
    const month = today.slice(0, 7);
    const revenueOn = key => paidOrders.filter(order => paymentDate(order) === key).reduce((sum, order) => sum + Number(order.amount || 0), 0);
    const todayRevenue = revenueOn(today);
    const yesterdayRevenue = revenueOn(yesterday);
    if (intent.startsWith("revenue_")) session.revenueContext = { today: todayRevenue, yesterday: yesterdayRevenue };
    session.lastIntent = intent;

    if (intent === "revenue_today" || intent === "revenue_yesterday" || intent === "revenue_month" || intent === "revenue_week" || intent === "revenue_total") {
        const selected = intent === "revenue_today" ? paidOrders.filter(order => paymentDate(order) === today)
            : intent === "revenue_yesterday" ? paidOrders.filter(order => paymentDate(order) === yesterday)
                : intent === "revenue_month" ? paidOrders.filter(order => paymentDate(order).startsWith(month))
                    : intent === "revenue_week" ? paidOrders.filter(order => paymentDate(order) >= mondayOf(today) && paymentDate(order) <= today)
                        : paidOrders;
        const label = intent === "revenue_today" ? "hôm nay" : intent === "revenue_yesterday" ? "hôm qua" : intent === "revenue_month" ? "tháng này" : intent === "revenue_week" ? "tuần này" : "từ trước đến nay";
        const amount = selected.reduce((sum, order) => sum + Number(order.amount || 0), 0);
        return { intent, data: { period: label, revenue: amount, paidOrders: selected.length }, answer: selected.length ? `Doanh thu ${label} là ${money(amount)}, từ ${selected.length} đơn đã thanh toán.` : `Hiện chưa có dữ liệu doanh thu ${label}.` };
    }
    if (intent === "revenue_compare") return { intent, data: { today: todayRevenue, yesterday: yesterdayRevenue }, answer: `Doanh thu hôm nay là ${money(todayRevenue)}; hôm qua là ${money(yesterdayRevenue)}.` };
    if (intent === "revenue_growth") {
        const change = todayRevenue - yesterdayRevenue;
        const percent = yesterdayRevenue === 0 ? null : change / yesterdayRevenue * 100;
        return { intent, data: { today: todayRevenue, yesterday: yesterdayRevenue, change, percent }, answer: yesterdayRevenue === 0 ? `Hôm nay ${todayRevenue > 0 ? `có ${money(todayRevenue)}` : "chưa có doanh thu"}; hôm qua không có doanh thu nên không tính được phần trăm thay đổi.` : `Doanh thu hôm nay ${change >= 0 ? "tăng" : "giảm"} ${money(Math.abs(change))}, tương đương ${Math.abs(percent).toFixed(1)} phần trăm so với hôm qua.` };
    }
    if (intent === "revenue_highest_day") {
        const byDay = new Map();
        for (const order of paidOrders) {
            const key = paymentDate(order);
            if (key) byDay.set(key, (byDay.get(key) || 0) + Number(order.amount || 0));
        }
        const [day, amount] = [...byDay].sort((a, b) => b[1] - a[1])[0] || [];
        return { intent, data: { day: day || null, revenue: amount || 0 }, answer: day ? `Ngày có doanh thu cao nhất trong dữ liệu hiện có là ${day}, đạt ${money(amount)}.` : "Hiện chưa có dữ liệu doanh thu." };
    }

    const todayOrders = orders.filter(order => orderDate(order) === today);
    if (intent.startsWith("orders_")) {
        const latest = [...orders].sort((a, b) => asDate(b.createdAt).getTime() - asDate(a.createdAt).getTime());
        const normalizedQuestion = normalize(question);
        const questionId = compactId(normalizedQuestion.match(/(?:ma\s+don\s+)?([a-z]{1,8}[\s-]*\d{2,})/i)?.[1] || "");
        const matchingOrder = questionId
            ? orders.find(order => compactId(order.orderId || order.id) === questionId)
            : session.selectedOrderId
                ? orders.find(order => compactId(order.orderId || order.id) === compactId(session.selectedOrderId))
                : null;
        if (intent === "orders_select" || intent === "orders_details") {
            if (questionId && !matchingOrder) {
                return { intent, data: null, answer: `Mình không tìm thấy đơn có mã ${questionId}. Bạn kiểm tra lại mã đơn nhé.` };
            }
            const order = matchingOrder;
            if (!order) return { intent, data: null, answer: "Bạn hãy đọc mã đơn hàng cần tra cứu trước nhé. Mình sẽ chỉ đọc thông tin bạn hỏi." };
            session.selectedOrderId = String(order.orderId || order.id);
            const fields = requestedOrderFields(question);
            if (intent === "orders_select" || fields.length === 0 || (fields.length === 1 && fields[0] === "id")) {
                return { intent: "orders_select", data: { orderId: session.selectedOrderId }, answer: `Đã chọn đơn ${session.selectedOrderId}. Bạn muốn biết món, số bàn, tổng tiền, thời gian hay trạng thái thanh toán?` };
            }
            return { intent, data: { orderId: session.selectedOrderId, fields }, answer: formatOrderFields(order, fields) };
        }
        if (["orders_details", "orders_details_today", "orders_details_all"].includes(intent)) {
            const selected = intent === "orders_details_today" ? todayOrders : latest;
            const normalizedQuestion = normalize(question);
            const matchingOrder = selected.find(order => {
                const id = normalize(order.orderId || order.id);
                return id && normalizedQuestion.includes(id);
            });
            if (matchingOrder) {
                session.selectedOrderId = String(matchingOrder.orderId || matchingOrder.id);
                const fields = requestedOrderFields(question);
                if (fields.length && !(fields.length === 1 && fields[0] === "id")) return { intent, data: { orderId: session.selectedOrderId, fields }, answer: formatOrderFields(matchingOrder, fields) };
                return { intent: "orders_select", data: { orderId: session.selectedOrderId }, answer: `Đã chọn đơn ${session.selectedOrderId}. Bạn muốn biết món, số bàn, tổng tiền, thời gian hay trạng thái thanh toán?` };
            }
            if (intent === "orders_details") {
                if (!session.selectedOrderId) return { intent, data: null, answer: "Bạn hãy đọc mã đơn hàng cần tra cứu trước nhé. Mình sẽ chỉ đọc thông tin bạn hỏi." };
                return { intent, data: null, answer: "Không tìm thấy đơn hàng đã chọn. Bạn hãy đọc lại mã đơn nhé." };
            }
            const rows = selected.slice(0, 20).map(detailedOrder);
            const period = intent === "orders_details_today" ? "hôm nay" : "trong toàn bộ dữ liệu hiện có";
            const suffix = selected.length > rows.length ? ` Mình đã đọc ${rows.length} đơn mới nhất trong tổng số ${selected.length} đơn. Hãy nói mã đơn cụ thể để nghe chi tiết đơn khác.` : "";
            return {
                intent,
                data: rows,
                answer: rows.length
                    ? `Có ${selected.length} đơn ${period}. ${rows.map((row, index) => `Đơn thứ ${index + 1}. ${row}`).join(" ")}${suffix}`
                    : `Không có đơn hàng ${period}.`,
            };
        }
        if (intent === "orders_payment_outcomes" || intent === "orders_payment_outcomes_today") {
            const selected = intent === "orders_payment_outcomes_today" ? todayOrders : orders;
            const paid = selected.filter(order => order.paymentStatus === "PAID" || order.status === "PAID").length;
            const failed = selected.filter(order => order.paymentStatus === "FAILED").length;
            const cancelledCount = selected.filter(cancelled).length;
            const pending = selected.filter(order => !cancelled(order)
                && order.paymentStatus !== "PAID" && order.status !== "PAID"
                && order.paymentStatus !== "FAILED").length;
            const period = intent === "orders_payment_outcomes_today" ? "hôm nay" : "trong toàn bộ dữ liệu hiện có";
            return {
                intent,
                data: { period, total: selected.length, successful: paid, failed, pending, cancelled: cancelledCount },
                answer: `${period === "hôm nay" ? "Hôm nay" : "Trong toàn bộ dữ liệu hiện có"} có ${paid} đơn thanh toán thành công, ${failed} đơn thanh toán thất bại, ${pending} đơn đang chờ thanh toán và ${cancelledCount} đơn đã hủy.`,
            };
        }
        if (intent === "orders_latest") {
            const order = latest[0];
            return { intent, data: order ? { orderId: order.orderId || order.id, tableId: order.tableId, amount: order.amount, status: order.paymentStatus || order.status, createdAt: order.createdAt } : null, answer: order ? `Đơn hàng mới nhất: ${shortOrder(order)}.` : "Hiện chưa có đơn hàng." };
        }
        if (intent === "orders_list_today") return { intent, data: todayOrders.slice(0, 10).map(order => ({ orderId: order.orderId || order.id, tableId: order.tableId, amount: order.amount, status: order.paymentStatus || order.status })), answer: todayOrders.length ? `Hôm nay có ${todayOrders.length} đơn. ${todayOrders.slice(0, 10).map(shortOrder).join(". ")}.` : "Hôm nay chưa có đơn hàng." };
        const todayOnly = intent.endsWith("_today");
        const selected = intent === "orders_month" ? orders.filter(order => orderDate(order).startsWith(month)) : todayOnly ? todayOrders : orders;
        const status = intent.startsWith("orders_paid") ? "paid" : intent.startsWith("orders_unpaid") ? "unpaid" : null;
        const count = intent.startsWith("orders_cancelled") ? selected.filter(cancelled).length : status ? selected.filter(order => !cancelled(order) && paymentState(order) === status).length : selected.length;
        const label = intent.startsWith("orders_cancelled") ? "đã hủy" : intent.startsWith("orders_paid") ? "đã thanh toán" : intent.startsWith("orders_unpaid") ? "chưa thanh toán" : intent === "orders_month" ? "đơn trong tháng này" : "đơn hôm nay";
        return { intent, data: { periodCount: count }, answer: `Có ${count} ${label}.` };
    }

    if (intent.startsWith("products_")) {
        const active = products.filter(product => product.active !== false);
        if (intent === "products_count") return { intent, data: { activeProducts: active.length }, answer: `Hiện có ${active.length} sản phẩm đang được đăng bán.` };
        if (intent === "products_list") return { intent, data: active.map(product => ({ id: product.id, name: product.name, price: product.price })), answer: active.length ? `Các sản phẩm đang bán: ${active.map(product => product.name).join(", ")}.` : "Hiện chưa có sản phẩm đang bán." };
        if (intent === "products_price") {
            const text = normalize(question);
            const product = [...active].sort((a, b) => normalize(b.name).length - normalize(a.name).length).find(item => normalize(item.name) && text.includes(normalize(item.name)));
            return { intent, data: product ? { id: product.id, name: product.name, price: product.price } : null, answer: product ? `${product.name} hiện có giá ${money(product.price)}.` : "Mình chưa xác định được sản phẩm. Bạn hãy nói rõ tên món nhé." };
        }
        if (intent === "products_stock") {
            const stockRows = active.filter(product => ["stock", "inventory", "quantityInStock"].some(key => product[key] !== undefined && product[key] !== null && product[key] !== "" && Number.isFinite(Number(product[key]))));
            if (!stockRows.length) return { intent, data: null, answer: "Firestore hiện chưa lưu dữ liệu tồn kho cho sản phẩm." };
            const unavailable = stockRows.filter(product => Number(product.stock ?? product.inventory ?? product.quantityInStock) <= 0);
            return { intent, data: unavailable.map(product => ({ id: product.id, name: product.name, stock: Number(product.stock ?? product.inventory ?? product.quantityInStock) })), answer: unavailable.length ? `Sản phẩm hết hàng: ${unavailable.map(product => product.name).join(", ")}.` : "Không có sản phẩm nào hết hàng theo dữ liệu tồn kho hiện có." };
        }
        const paid = paidOrders.filter(order => intent !== "products_sold_today" || orderDate(order) === today);
        const counts = new Map();
        for (const order of paid) for (const item of Array.isArray(order.items) ? order.items : []) {
            const key = String(item.productId || item.id || item.name || "");
            counts.set(key, (counts.get(key) || 0) + Number(item.quantity || 0));
        }
        const ranking = active.map(product => ({ id: product.id, name: product.name || product.id, quantity: counts.get(String(product.id)) || counts.get(String(product.name)) || 0 })).sort((a, b) => b.quantity - a.quantity);
        if (intent === "products_sold_today") {
            const total = ranking.reduce((sum, product) => sum + product.quantity, 0);
            return { intent, data: { quantity: total }, answer: total ? `Hôm nay đã bán ${total} sản phẩm trong các đơn đã thanh toán.` : "Hôm nay chưa có sản phẩm nào trong đơn đã thanh toán." };
        }
        const top = ranking.filter(product => product.quantity > 0).slice(0, 5);
        return { intent, data: top, answer: top.length ? `Sản phẩm bán chạy theo đơn đã thanh toán: ${top.map(product => `${product.name}, ${product.quantity} phần`).join("; ")}.` : "Chưa có sản phẩm nào trong đơn đã thanh toán." };
    }

    if (intent.startsWith("transactions_")) {
        const todayTransactions = transactions.filter(transaction => dateKey(transaction.timestamp || transaction.createdAt) === today);
        const successful = transactions.filter(transaction => ["COMPLETED", "SUCCESS", "PAID"].includes(String(transaction.status || "").toUpperCase()));
        const latest = [...transactions].sort((a, b) => asDate(b.timestamp || b.createdAt).getTime() - asDate(a.timestamp || a.createdAt).getTime());
        if (intent === "transactions_latest") {
            const transaction = latest[0];
            return { intent, data: transaction ? { transactionId: transaction.transactionId || transaction.id, amount: transaction.amount, status: transaction.status, timestamp: dateKey(transaction.timestamp || transaction.createdAt) } : null, answer: transaction ? `Giao dịch gần nhất là ${money(transaction.amount)}, trạng thái ${transaction.status || "không rõ"}, vào ${asDate(transaction.timestamp || transaction.createdAt).toLocaleString("vi-VN", { timeZone: "Asia/Ho_Chi_Minh" })}.` : "Hiện chưa có giao dịch." };
        }
        if (intent === "transactions_list_today") {
            const latestToday = [...todayTransactions].sort((a, b) => asDate(b.timestamp || b.createdAt).getTime() - asDate(a.timestamp || a.createdAt).getTime());
            return { intent, data: latestToday.slice(0, 10).map(transaction => ({ id: transaction.transactionId || transaction.id, amount: transaction.amount, status: transaction.status, timestamp: dateKey(transaction.timestamp || transaction.createdAt) })), answer: latestToday.length ? `Hôm nay có ${latestToday.length} giao dịch. ${latestToday.slice(0, 10).map(transaction => `${money(transaction.amount)}, ${transaction.status || "không rõ trạng thái"}`).join("; ")}.` : "Hôm nay chưa có giao dịch." };
        }
        if (intent === "transactions_successful_today" || intent === "transactions_successful_total") {
            const selected = intent === "transactions_successful_today" ? successful.filter(transaction => dateKey(transaction.timestamp || transaction.createdAt) === today) : successful;
            const label = intent === "transactions_successful_today" ? "hôm nay" : "tổng cộng";
            return { intent, data: { count: selected.length, successfulToday: intent === "transactions_successful_today" ? selected.length : undefined }, answer: `Có ${selected.length} giao dịch thành công ${label}.` };
        }
        const selected = intent === "transactions_total" ? successful : todayTransactions;
        const todaySuccessful = todayTransactions.filter(transaction => ["COMPLETED", "SUCCESS", "PAID"].includes(String(transaction.status || "").toUpperCase()));
        const reportTransactions = intent === "transactions_today_total" ? todaySuccessful : selected;
        const amount = reportTransactions.reduce((sum, transaction) => sum + Number(transaction.amount || 0), 0);
        if (intent === "transactions_today_total") return { intent, data: { count: todaySuccessful.length, amount }, answer: `Hôm nay có ${todaySuccessful.length} giao dịch chuyển khoản thành công, tổng số tiền ${money(amount)}.` };
        return { intent, data: { count: selected.length, amount }, answer: intent === "transactions_total" ? `Tổng giá trị giao dịch thành công là ${money(amount)} qua ${selected.length} giao dịch.` : `Hôm nay có ${todayTransactions.length} giao dịch, tổng giá trị ${money(amount)}.` };
    }
    return { intent: "unknown", data: null, answer: "Mình chưa thể lấy báo cáo quản trị." };
}

module.exports = { createDeviceSession, verifyDeviceSession, revokeDeviceSession, queryAdminReport };
