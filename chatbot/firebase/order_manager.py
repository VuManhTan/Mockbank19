
import re
import time
import uuid
import unicodedata
import requests

from config import WEB_ORDER_API_URL, CHATBOT_BRIDGE_SECRET

MENU_API_CONNECT_TIMEOUT = 10
MENU_API_READ_TIMEOUT = 120  # Render Free can take about a minute to wake up.


class OrderManager:
    def __init__(self, shared_session_id=None, defer_checkout=False):
        self.api_url = WEB_ORDER_API_URL
        self.menu = []
        self.menu_loaded_at = 0
        self.menu_cache_seconds = 60

        # Giỏ hàng của phiên Jerry hiện tại.
        # Key là product ID lấy từ backend.
        self.cart = {}
        # Giữ nguyên key nếu request timeout để retry không tạo đơn trùng.
        self.pending_order = None
        self.shared_session_id = str(shared_session_id or "")
        self.defer_checkout = defer_checkout is True
        self.bridge_secret = CHATBOT_BRIDGE_SECRET
        self.table_id = None
        self.active_request_id = ""
        self.active_operation_id = ""

    def _shared_cart(self):
        if not self.shared_session_id:
            return None
        if not self.bridge_secret:
            raise RuntimeError("Chưa cấu hình CHATBOT_BRIDGE_SECRET cho đồng bộ giỏ hàng.")
        response = requests.get(
            f"{self.api_url}/api/chatbot/bridge/sessions/{self.shared_session_id}/cart",
            headers={"X-Chatbot-Bridge-Key": self.bridge_secret},
            timeout=(MENU_API_CONNECT_TIMEOUT, MENU_API_READ_TIMEOUT)
        )
        response.raise_for_status()
        data = response.json()
        if not data.get("success"):
            raise RuntimeError(data.get("message", "Không tải được giỏ hàng phiên."))
        cart = data["cart"]
        self.cart = {str(item["id"]): item for item in cart.get("items", [])}
        self.table_id = cart.get("tableId")
        return cart

    def _mutate_shared_cart(self, action):
        if not self.shared_session_id:
            return None
        self._shared_cart()
        if self.active_request_id and self.active_operation_id:
            action = {**action, "requestId": self.active_request_id, "operationId": self.active_operation_id}
        response = requests.post(
            f"{self.api_url}/api/chatbot/bridge/sessions/{self.shared_session_id}/cart/actions",
            json=action,
            headers={"X-Chatbot-Bridge-Key": self.bridge_secret},
            timeout=(MENU_API_CONNECT_TIMEOUT, MENU_API_READ_TIMEOUT)
        )
        response.raise_for_status()
        data = response.json()
        if not data.get("success"):
            raise RuntimeError(data.get("message", "Không cập nhật được giỏ hàng phiên."))
        cart = data["cart"]
        self.cart = {str(item["id"]): item for item in cart.get("items", [])}
        self.table_id = cart.get("tableId")
        return cart

    @staticmethod
    def normalize(text):
        """Chuẩn hóa tên món để tìm kiếm không phân biệt dấu."""
        text = str(text or "").lower().strip()
        text = unicodedata.normalize("NFD", text)
        text = "".join(
            char for char in text
            if unicodedata.category(char) != "Mn"
        )
        text = text.replace("đ", "d")
        text = re.sub(r"[^a-z0-9\s]", " ", text)
        return " ".join(text.split())

    def load_menu(self, force=False):
        """Lấy danh sách món đang hoạt động từ Web Order API."""
        now = time.monotonic()

        if (
            self.menu
            and not force
            and now - self.menu_loaded_at < self.menu_cache_seconds
        ):
            return self.menu

        try:
            print("[ORDER] Đang kết nối Web Order để tải thực đơn...")
            response = requests.get(
                f"{self.api_url}/api/products",
                timeout=(
                    MENU_API_CONNECT_TIMEOUT,
                    MENU_API_READ_TIMEOUT
                )
            )
            response.raise_for_status()

            data = response.json()

            if not data.get("success"):
                raise RuntimeError(
                    data.get("message", "Không lấy được thực đơn.")
                )

            products = data.get("products", [])

            self.menu = [
                product for product in products
                if product.get("active") is not False
            ]

            self.menu_loaded_at = now

            print(f"[ORDER] Đã tải {len(self.menu)} món từ Web Order.")

            return self.menu

        except requests.RequestException as error:
            print("[ORDER API ERROR]", error)
            raise RuntimeError(
                "Không thể kết nối đến hệ thống thực đơn."
            ) from error

        except (ValueError, TypeError) as error:
            print("[ORDER DATA ERROR]", error)
            raise RuntimeError(
                "Dữ liệu thực đơn trả về không hợp lệ."
            ) from error

    def search_products(self, keyword):
        """Tìm món theo tên, không phân biệt chữ hoa và dấu tiếng Việt."""
        menu = self.load_menu()
        query = self.normalize(keyword)

        if not query:
            return []

        results = []

        for product in menu:
            name = self.normalize(product.get("name", ""))

            if query in name or name in query:
                results.append(product)

        return results

    def get_product(self, product_id):
        """Tìm món bằng ID."""
        menu = self.load_menu()

        for product in menu:
            if str(product.get("id")) == str(product_id):
                return product

        return None

    def get_menu_for_ai(self):
        """Tạo danh sách thực đơn gọn để cung cấp cho AI."""
        menu = self.load_menu()

        result = []

        for product in menu:
            result.append({
                "id": str(product.get("id")),
                "name": product.get("name", ""),
                "price": product.get("price", 0),
                "category": product.get("categoryName")
                    or product.get("category", "")
            })

        return result

    def select_table(self, table_id):
        """Chọn bàn và đồng bộ ngay với phiên Web Order nếu đang được chia sẻ."""
        table_id = str(table_id or "")
        if table_id not in {"01", "02", "03", "04"}:
            return {"success": False, "message": "Bàn phải từ 01 đến 04."}
        try:
            if self.shared_session_id:
                self._mutate_shared_cart({"type": "SELECT_TABLE", "tableId": table_id})
            self.table_id = table_id
            return {"success": True, "message": f"Đã chọn bàn {table_id}.", "tableId": table_id}
        except (requests.RequestException, ValueError, RuntimeError) as error:
            return {"success": False, "message": str(error) or "Không thể đồng bộ bàn với Web Order."}

    def add_item(self, product_id, quantity=1, note=""):
        """Thêm món vào giỏ bằng product ID."""
        product = self.get_product(product_id)

        if not product:
            return {
                "success": False,
                "message": "Không tìm thấy món trong thực đơn."
            }

        try:
            quantity = int(quantity)
        except (TypeError, ValueError):
            quantity = 0

        if quantity < 1 or quantity > 99:
            return {
                "success": False,
                "message": "Số lượng mỗi món phải từ 1 đến 99."
            }

        if self.shared_session_id:
            try:
                cart = self._mutate_shared_cart({"type": "ADD_ITEM", "productId": str(product["id"]), "quantity": quantity, "note": str(note or "")})
                return {"success": True, "message": f"Đã thêm {quantity} {product.get('name')} vào giỏ.", "cart": self.get_cart_summary(), "cartVersion": cart["version"]}
            except (requests.RequestException, ValueError, RuntimeError) as error:
                return {"success": False, "message": str(error) or "Không thể cập nhật giỏ hàng."}

        key = str(product["id"])

        current_quantity = self.cart.get(key, {}).get("quantity", 0)

        if current_quantity + quantity > 99:
            return {
                "success": False,
                "message": "Số lượng món không được vượt quá 99."
            }

        if key not in self.cart:
            self.cart[key] = {
                "id": key,
                "name": product.get("name", ""),
                "price": product.get("price", 0),
                "quantity": 0,
                "note": note.strip()
            }

        self.cart[key]["quantity"] += quantity

        if note.strip():
            self.cart[key]["note"] = note.strip()

        return {
            "success": True,
            "message": f"Đã thêm {quantity} {product.get('name')} vào giỏ.",
            "cart": self.get_cart_summary()
        }

    def update_quantity(self, product_id, quantity):
        """Cập nhật số lượng món trong giỏ."""
        key = str(product_id)

        if self.shared_session_id:
            try:
                self._shared_cart()
            except (requests.RequestException, ValueError, RuntimeError) as error:
                return {"success": False, "message": str(error) or "Không thể tải giỏ hàng."}

        if key not in self.cart:
            return {
                "success": False,
                "message": "Món này chưa có trong giỏ hàng."
            }

        try:
            quantity = int(quantity)
        except (TypeError, ValueError):
            quantity = 0

        if quantity <= 0:
            return self.remove_item(product_id)

        if quantity > 99:
            return {
                "success": False,
                "message": "Số lượng tối đa là 99."
            }

        if self.shared_session_id:
            try:
                cart = self._mutate_shared_cart({"type": "SET_QUANTITY", "productId": key, "quantity": quantity})
                return {"success": True, "message": "Đã cập nhật số lượng.", "cart": self.get_cart_summary(), "cartVersion": cart["version"]}
            except (requests.RequestException, ValueError, RuntimeError) as error:
                return {"success": False, "message": str(error) or "Không thể cập nhật giỏ hàng."}

        self.cart[key]["quantity"] = quantity

        return {
            "success": True,
            "message": "Đã cập nhật số lượng.",
            "cart": self.get_cart_summary()
        }

    def remove_item(self, product_id):
        """Xóa một món khỏi giỏ."""
        key = str(product_id)

        if self.shared_session_id:
            try:
                existed = key in self.cart
                self._mutate_shared_cart({"type": "REMOVE_ITEM", "productId": key})
                return {"success": True, "message": "Đã xóa món khỏi giỏ hàng." if existed else "Món này không có trong giỏ hàng.", "cart": self.get_cart_summary()}
            except (requests.RequestException, ValueError, RuntimeError) as error:
                return {"success": False, "message": str(error) or "Không thể cập nhật giỏ hàng."}

        if key not in self.cart:
            return {
                "success": False,
                "message": "Món này không có trong giỏ hàng."
            }

        name = self.cart[key]["name"]
        del self.cart[key]

        return {
            "success": True,
            "message": f"Đã xóa {name} khỏi giỏ hàng.",
            "cart": self.get_cart_summary()
        }

    def clear_cart(self):
        """Xóa toàn bộ giỏ hàng."""
        if self.shared_session_id:
            try:
                self._mutate_shared_cart({"type": "CLEAR_CART"})
            except (requests.RequestException, ValueError, RuntimeError) as error:
                return {"success": False, "message": str(error) or "Không thể xóa giỏ hàng."}
        self.cart.clear()
        return {
            "success": True,
            "message": "Đã xóa toàn bộ giỏ hàng."
        }

    def get_cart(self):
        """Trả về danh sách món trong giỏ."""
        if self.shared_session_id:
            try: self._shared_cart()
            except (requests.RequestException, ValueError, RuntimeError) as error: print("[CART SYNC ERROR]", error)
        return list(self.cart.values())

    def get_total(self):
        """Tính tổng tiền tạm tính."""
        total = 0

        for item in self.cart.values():
            try:
                price = float(item["price"])
                quantity = int(item["quantity"])
                total += price * quantity
            except (TypeError, ValueError, KeyError):
                continue

        return int(total)

    def get_cart_summary(self):
        """Tạo thông tin giỏ hàng để chatbot đọc cho khách."""
        items = self.get_cart()

        if not items:
            return {
                "items": [],
                "total": 0,
                "message": "Giỏ hàng hiện đang trống."
            }

        lines = []

        for item in items:
            subtotal = int(item["price"]) * item["quantity"]

            lines.append({
                "name": item["name"],
                "quantity": item["quantity"],
                "price": item["price"],
                "subtotal": subtotal,
                "note": item.get("note", "")
            })

        return {
            "items": lines,
            "total": self.get_total()
        }

    def get_checkout_items(self):
        """
        Dữ liệu gửi sang Web Order.
        Backend sẽ tự kiểm tra lại giá theo Firebase.
        """
        self.get_cart()
        return [
            {
                "productId": item["id"],
                "quantity": item["quantity"],
                "note": item.get("note", "")
            }
            for item in self.cart.values()
        ]

    def create_order(self, table_id, payment_method):
        """Gửi đơn qua Web Order API; Render xác minh giá và lưu Firebase."""
        if self.shared_session_id:
            try:
                self._mutate_shared_cart({"type": "SELECT_TABLE", "tableId": str(table_id)})
            except (requests.RequestException, ValueError, RuntimeError) as error:
                return {"success": False, "message": str(error) or "Không thể đồng bộ bàn."}
        if not self.cart:
            return {"success": False, "message": "Giỏ hàng đang trống."}

        table_id = str(table_id)
        payment_method = str(payment_method).upper()
        if table_id not in {"01", "02", "03", "04"}:
            return {"success": False, "message": "Bàn phải từ 01 đến 04."}
        if payment_method not in {"QR", "CASH"}:
            return {"success": False, "message": "Chọn thanh toán QR hoặc tiền mặt."}

        items = self.get_checkout_items()
        request_data = {
            "tableId": table_id,
            "paymentMethod": payment_method,
            "items": items
        }

        if self.pending_order:
            if self.pending_order["request_data"] != request_data:
                return {
                    "success": False,
                    "message": (
                        "Một yêu cầu đặt món trước đó chưa xác định được kết quả. "
                        "Hãy thử lại đúng giỏ hàng, bàn và phương thức thanh toán "
                        "đã gửi để kiểm tra an toàn, tránh tạo đơn trùng."
                    )
                }
        else:
            self.pending_order = {
                "request_data": request_data,
                "idempotency_key": uuid.uuid4().hex
            }

        try:
            print("[ORDER] Gửi đơn đến Web Order để Render lưu vào Firebase...")
            response = requests.post(
                f"{self.api_url}/api/orders",
                json=request_data,
                headers={
                    "Idempotency-Key": self.pending_order["idempotency_key"]
                },
                timeout=(MENU_API_CONNECT_TIMEOUT, MENU_API_READ_TIMEOUT)
            )
            data = response.json()

            if not response.ok or not data.get("success"):
                raise RuntimeError(
                    data.get("message", "Web Order không tạo được đơn.")
                )

            order = data.get("order") or {}
            if not order.get("orderId"):
                raise RuntimeError("Web Order trả về đơn hàng không hợp lệ.")

            result = {
                "success": True,
                "message": "Đơn hàng đã được ghi nhận trên Web Order.",
                "orderId": order["orderId"],
                "tableId": order.get("tableId", table_id),
                "amount": order.get("amount", 0),
                "paymentMethod": order.get("paymentMethod", payment_method),
                "paymentStatus": order.get("paymentStatus", "PENDING"),
                "items": order.get("items", []),
                "paymentUrl": data.get("paymentUrl")
            }

            if self.shared_session_id:
                try: self._mutate_shared_cart({"type": "CLEAR_CART"})
                except (requests.RequestException, ValueError, RuntimeError) as error: print("[CART CLEAR ERROR]", error)
            self.cart.clear()
            self.pending_order = None
            self.menu = []
            self.menu_loaded_at = 0
            return result

        except (requests.RequestException, ValueError, RuntimeError) as error:
            print("[ORDER CREATE ERROR]", error)
            return {
                "success": False,
                "message": str(error) or "Không thể kết nối Web Order."
            }
