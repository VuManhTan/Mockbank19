
import json
import hashlib
import re
import unicodedata
from datetime import datetime
from collections import OrderedDict
from zoneinfo import ZoneInfo

from openai import OpenAI

from config import OPENAI_API_KEY, OPENAI_MODEL
from ai.prompt import SYSTEM_PROMPT


class ChatBot:

    def __init__(self, order_manager):
        # Bound provider stalls so a single slow request does not leave the
        # bridge worker occupied for several minutes. A retry still covers
        # transient connection failures without multiplying the wait time.
        self.client = OpenAI(api_key=OPENAI_API_KEY, timeout=25.0, max_retries=1)
        self.order_manager = order_manager

        self.conversation_history = []
        # Keep enough context for follow-up questions while avoiding sending
        # a long transcript on every turn (including both sides of tool calls).
        self.max_history = 20

        # Hành động để main.py xử lý sau khi AI trả lời.
        self.last_action = None
        self.last_ui_actions = []
        self.completed_web_requests = OrderedDict()

    def _record_ui_action(self, action_type, **payload):
        self.last_ui_actions.append({"type": action_type, **payload})

    @staticmethod
    def _normalize_intent(text):
        text = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
        text = "".join(char for char in text if unicodedata.category(char) != "Mn")
        return re.sub(r"[^a-z0-9]+", " ", text).strip()

    def _handle_navigation_shortcut(self, question, request_id):
        """Handle common global navigation commands without an LLM round trip."""
        normalized = self._normalize_intent(question)
        table_intent = any(phrase in normalized for phrase in (
            "chon ban", "ve ban", "tro ve ban", "quay ve ban", "chon lai ban",
            "mo chon ban", "hien chon ban"
        ))
        menu_intent = any(phrase in normalized for phrase in (
            "chon menu", "ve menu", "tro ve menu", "quay ve menu", "chon lai menu",
            "xem menu", "mo menu", "hien menu", "thuc don", "chon mon",
            "quay lai thuc don", "tro lai thuc don"
        ))
        action = "SHOW_TABLE_SELECTION" if table_intent else "SHOW_MENU" if menu_intent else None
        if not action:
            return None

        self._record_ui_action(action)
        answer = "Mình mở phần chọn bàn nhé." if table_intent else "Mình mở thực đơn nhé."
        self.conversation_history.extend([
            {"role": "user", "content": question.strip()},
            {"role": "assistant", "content": answer}
        ])
        self.conversation_history = self.conversation_history[-self.max_history:]
        if request_id:
            self.completed_web_requests[request_id] = {
                "answer": answer, "action": None, "actions": list(self.last_ui_actions)
            }
            self.completed_web_requests.move_to_end(request_id)
            while len(self.completed_web_requests) > 100:
                self.completed_web_requests.popitem(last=False)
        return answer

    def _handle_clock_shortcut(self, question, request_id):
        normalized = self._normalize_intent(question)
        asks_time = any(phrase in normalized for phrase in (
            "may gio roi", "bay gio la may gio", "bay gio may gio",
            "bay gio la may gio roi", "cho hoi may gio", "gio hien tai", "gio bay gio"
        ))
        asks_date = any(phrase in normalized for phrase in (
            "hom nay la ngay bao nhieu", "hom nay ngay may", "ngay hom nay la ngay bao nhieu",
            "hom nay la ngay nao", "hom nay ngay nao", "hom nay la ngay may",
            "ngay may hom nay", "ngay hom nay"
        ))
        if not asks_time and not asks_date:
            return None

        now = datetime.now(ZoneInfo("Asia/Ho_Chi_Minh"))
        if asks_date:
            answer = f"Hôm nay là ngày {now.day} tháng {now.month} năm {now.year}."
        else:
            answer = f"Bây giờ là {now.hour:02d} giờ {now.minute:02d} phút."
        self.conversation_history.extend([
            {"role": "user", "content": question.strip()},
            {"role": "assistant", "content": answer}
        ])
        self.conversation_history = self.conversation_history[-self.max_history:]
        if request_id:
            self.completed_web_requests[request_id] = {
                "answer": answer, "action": None, "actions": []
            }
            self.completed_web_requests.move_to_end(request_id)
            while len(self.completed_web_requests) > 100:
                self.completed_web_requests.popitem(last=False)
        return answer

    def observe_ui_action_results(self, results):
        if not isinstance(results, list) or not results:
            return
        summary = [
            {
                "type": result.get("type"),
                "success": result.get("success") is True,
                "message": str(result.get("message", ""))[:160],
                "summary": result.get("summary")
            }
            for result in results[:20]
            if isinstance(result, dict)
        ]
        if summary:
            self.conversation_history.append({
                "role": "assistant",
                "content": "Kết quả thực thi giao diện Web Order: " + json.dumps(summary, ensure_ascii=False)
            })

    def _get_tools(self):
        return [
            {
                "type": "function",
                "name": "show_menu",
                "description": "Mở và cuộn Web Order đến thực đơn khi khách nói muốn xem món/thực đơn, không cần từ khóa món cụ thể.",
                "parameters": {
                    "type": "object",
                    "properties": {},
                    "required": [],
                    "additionalProperties": False
                },
                "strict": True
            },
            {
                "type": "function",
                "name": "show_table_selection",
                "description": "Hiện giao diện chọn bàn khi khách muốn chọn bàn nhưng chưa nói số bàn.",
                "parameters": {
                    "type": "object",
                    "properties": {},
                    "required": [],
                    "additionalProperties": False
                },
                "strict": True
            },
            {
                "type": "function",
                "name": "select_table",
                "description": "Chọn bàn khách đã chỉ định và đồng bộ bàn lên Web Order. Chỉ gọi khi khách nêu rõ số bàn 01, 02, 03 hoặc 04.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "table_id": {"type": "string", "enum": ["01", "02", "03", "04"]}
                    },
                    "required": ["table_id"],
                    "additionalProperties": False
                },
                "strict": True
            },
            {
                "type": "function",
                "name": "search_menu",
                "description": "Tìm món ăn trong thực đơn Web Order.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "keyword": {
                            "type": "string",
                            "description": "Tên hoặc từ khóa món ăn."
                        }
                    },
                    "required": ["keyword"],
                    "additionalProperties": False
                },
                "strict": True
            },
            {
                "type": "function",
                "name": "show_product_details",
                "description": "Tìm món khách muốn biết chi tiết và mở hộp thoại Chi tiết trên Web Order. Không lọc danh sách thực đơn.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "keyword": {"type": "string", "description": "Tên món khách muốn xem chi tiết."}
                    },
                    "required": ["keyword"],
                    "additionalProperties": False
                },
                "strict": True
            },
            {
                "type": "function",
                "name": "add_item",
                "description": "Thêm món vào giỏ hàng bằng product ID.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "product_id": {"type": "string"},
                        "quantity": {"type": "integer"},
                        "note": {"type": "string"}
                    },
                    "required": ["product_id", "quantity", "note"],
                    "additionalProperties": False
                },
                "strict": True
            },
            {
                "type": "function",
                "name": "update_quantity",
                "description": "Cập nhật số lượng của một món trong giỏ.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "product_id": {"type": "string"},
                        "quantity": {"type": "integer"}
                    },
                    "required": ["product_id", "quantity"],
                    "additionalProperties": False
                },
                "strict": True
            },
            {
                "type": "function",
                "name": "remove_item",
                "description": "Xóa một món khỏi giỏ hàng.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "product_id": {"type": "string"}
                    },
                    "required": ["product_id"],
                    "additionalProperties": False
                },
                "strict": True
            },
            {
                "type": "function",
                "name": "view_cart",
                "description": "Xem các món và tổng tiền trong giỏ.",
                "parameters": {
                    "type": "object",
                    "properties": {},
                    "required": [],
                    "additionalProperties": False
                },
                "strict": True
            },
            {
                "type": "function",
                "name": "clear_cart",
                "description": "Xóa toàn bộ giỏ hàng khi người dùng yêu cầu.",
                "parameters": {
                    "type": "object",
                    "properties": {},
                    "required": [],
                    "additionalProperties": False
                },
                "strict": True
            },
            {
                "type": "function",
                "name": "prepare_checkout",
                "description": (
                    "Chuẩn bị giỏ hàng để chuyển sang giao diện "
                    "checkout khi người dùng muốn thanh toán."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {},
                    "required": [],
                    "additionalProperties": False
                },
                "strict": True
            },
            {
                "type": "function",
                "name": "place_order",
                "description": (
                    "Xử lý yêu cầu đặt đơn sau khi khách xác nhận và chọn bàn "
                    "cùng phương thức thanh toán. Trong phiên Web Order, chỉ mở "
                    "bước xác nhận checkout; không tự tạo đơn."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "table_id": {
                            "type": "string",
                            "enum": ["01", "02", "03", "04"]
                        },
                        "payment_method": {
                            "type": "string",
                            "enum": ["QR", "CASH"]
                        }
                    },
                    "required": ["table_id", "payment_method"],
                    "additionalProperties": False
                },
                "strict": True
            }
        ]

    def _execute_tool(self, name, arguments):
        try:
            args = json.loads(arguments)

            if name == "show_menu":
                self._record_ui_action("SHOW_MENU")
                return {"success": True, "message": "Đã mở thực đơn trên Web Order."}

            if name == "show_table_selection":
                self._record_ui_action("SHOW_TABLE_SELECTION")
                return {"success": True, "message": "Đã mở giao diện chọn bàn trên Web Order."}

            if name == "select_table":
                result = self.order_manager.select_table(args["table_id"])
                if result.get("success"):
                    self._record_ui_action("SELECT_TABLE", tableId=str(args["table_id"]))
                return result

            if name == "search_menu":
                products = self.order_manager.search_products(
                    args["keyword"]
                )
                self._record_ui_action(
                    "SEARCH_PRODUCT",
                    keyword=args["keyword"]
                )

                return {
                    "success": True,
                    "products": [
                        {
                            "id": str(p.get("id")),
                            "name": p.get("name"),
                            "price": p.get("price"),
                            "category": (
                                p.get("categoryName")
                                or p.get("category", "")
                            )
                        }
                        for p in products
                    ]
                }

            if name == "show_product_details":
                products = self.order_manager.search_products(args["keyword"])
                if len(products) == 1:
                    product = products[0]
                    self._record_ui_action("OPEN_PRODUCT_DETAILS", productId=str(product.get("id")))
                    return {"success": True, "product": {
                        "id": str(product.get("id")), "name": product.get("name"),
                        "price": product.get("price"), "description": product.get("description", ""),
                        "portion": product.get("portion", ""), "feature": product.get("feature", "")
                    }}
                if len(products) > 1:
                    self._record_ui_action("SHOW_MENU")
                return {
                    "success": bool(products),
                    "products": [{"id": str(p.get("id")), "name": p.get("name"), "price": p.get("price")} for p in products[:10]],
                    "message": "Có nhiều món phù hợp; hỏi khách chọn rõ tên món." if len(products) > 1 else "Không tìm thấy món phù hợp trong thực đơn."
                }

            if name == "add_item":
                result = self.order_manager.add_item(
                    product_id=args["product_id"],
                    quantity=args["quantity"],
                    note=args["note"]
                )
                if result.get("success"):
                    self._record_ui_action(
                        "ADD_TO_CART",
                        productId=str(args["product_id"]),
                        quantity=int(args["quantity"]),
                        note=str(args["note"] or "")
                    )
                return result

            if name == "update_quantity":
                result = self.order_manager.update_quantity(
                    args["product_id"],
                    args["quantity"]
                )
                if result.get("success"):
                    self._record_ui_action(
                        "UPDATE_QUANTITY",
                        productId=str(args["product_id"]),
                        quantity=int(args["quantity"])
                    )
                return result

            if name == "remove_item":
                result = self.order_manager.remove_item(
                    args["product_id"]
                )
                if result.get("success"):
                    self._record_ui_action(
                        "REMOVE_FROM_CART",
                        productId=str(args["product_id"])
                    )
                return result

            if name == "view_cart":
                self._record_ui_action("OPEN_CART")
                self._record_ui_action("SHOW_ORDER_SUMMARY")
                return self.order_manager.get_cart_summary()

            if name == "clear_cart":
                items = self.order_manager.get_cart()
                result = self.order_manager.clear_cart()
                if result.get("success"):
                    for item in items:
                        self._record_ui_action(
                            "REMOVE_FROM_CART",
                            productId=str(item["id"])
                        )
                return result

            if name == "prepare_checkout":
                items = self.order_manager.get_checkout_items()

                if not items:
                    return {
                        "success": False,
                        "message": "Giỏ hàng đang trống."
                    }

                self.last_action = {
                    "type": "checkout",
                    "items": items,
                    "total": self.order_manager.get_total(),
                    "tableId": self.order_manager.table_id
                }
                self._record_ui_action("OPEN_CART")
                self._record_ui_action("SHOW_ORDER_SUMMARY")

                return {
                    "success": True,
                    "message": (
                        "Giỏ hàng đã được chuẩn bị. "
                        "Chưa tạo đơn hàng và chưa chọn phương thức "
                        "thanh toán."
                    ),
                    "items": items,
                    "total": self.order_manager.get_total(),
                    "tableId": self.order_manager.table_id
                }

            if name == "place_order":
                # Web sessions must complete the existing checkout page's
                # explicit payment choice before the order API is called.
                if self.order_manager.shared_session_id and self.order_manager.defer_checkout:
                    cart = self.order_manager._shared_cart()
                    table_id = str(args["table_id"])
                    if not cart.get("items"):
                        return {"success": False, "message": "Giỏ hàng đang trống."}
                    if cart.get("tableId") != table_id:
                        return {"success": False, "message": "Bàn được chọn không khớp với bàn trong Web Order. Vui lòng chọn lại bàn."}
                    self.last_action = {"type": "checkout", "tableId": table_id, "paymentMethod": args["payment_method"]}
                    self._record_ui_action("OPEN_CHECKOUT")
                    return {
                        "success": True,
                        "status": "AWAITING_CUSTOMER_CONFIRMATION",
                        "message": "Đã mở bước xác nhận đơn hàng. Chọn phương thức thanh toán trên Web Order để gửi đơn.",
                        "tableId": table_id,
                        "paymentMethod": args["payment_method"]
                    }

                result = self.order_manager.create_order(
                    table_id=args["table_id"],
                    payment_method=args["payment_method"]
                )

                if result.get("success"):
                    self.last_action = {
                        "type": "order_created",
                        **result
                    }

                    # Keep the payment URL on the terminal; don't make the
                    # model try to read its long token aloud.
                    result = {
                        key: value for key, value in result.items()
                        if key != "paymentUrl"
                    }
                    if args["payment_method"] == "QR":
                        result["paymentInstructions"] = (
                            "Mở link thanh toán được in trên terminal để quét QR."
                        )

                return result

            return {
                "success": False,
                "message": "Không tìm thấy chức năng."
            }

        except Exception as error:
            print("[TOOL ERROR]", name, error)

            return {
                "success": False,
                "message": (
                    "Không thể tải thực đơn từ Web Order. Hãy báo khách hiện chưa kết nối được hệ thống thực đơn; "
                    "không kết luận rằng nhà hàng không có món."
                    if name == "search_menu"
                    else "Không thể thực hiện thao tác này."
                )
            }

    def ask(self, question, request_id=None):

        if not question or not question.strip():
            return "Bạn chưa nói gì với tôi."

        request_id = str(request_id or "")
        if request_id and request_id in self.completed_web_requests:
            cached = self.completed_web_requests[request_id]
            self.last_action = cached["action"]
            self.last_ui_actions = list(cached["actions"])
            return cached["answer"]

        self.last_action = None
        self.last_ui_actions = []

        clock_answer = self._handle_clock_shortcut(question, request_id)
        if clock_answer is not None:
            return clock_answer

        shortcut_answer = self._handle_navigation_shortcut(question, request_id)
        if shortcut_answer is not None:
            return shortcut_answer

        self.conversation_history.append({
            "role": "user",
            "content": question.strip()
        })

        try:
            response = self.client.responses.create(
                model=OPENAI_MODEL,
                instructions=SYSTEM_PROMPT,
                input=self.conversation_history,
                tools=self._get_tools(),
                tool_choice="auto",
                max_output_tokens=500
            )

            # Cho phép AI gọi công cụ nhiều lần trong một yêu cầu.
            for _ in range(5):

                function_calls = [
                    item for item in response.output
                    if item.type == "function_call"
                ]

                if not function_calls:
                    break

                # Lưu các lệnh gọi công cụ vào lịch sử hội thoại.
                for call in function_calls:
                    self.conversation_history.append(
                        call.model_dump(by_alias=True)
                    )

                tool_outputs = []

                for call in function_calls:
                    try:
                        canonical_arguments = json.dumps(
                            json.loads(call.arguments), sort_keys=True, separators=(",", ":")
                        )
                    except (TypeError, ValueError):
                        canonical_arguments = str(call.arguments)
                    operation_id = hashlib.sha256(
                        f"{request_id}:{call.name}:{canonical_arguments}".encode("utf-8")
                    ).hexdigest() if request_id else None
                    if hasattr(self.order_manager, "active_request_id"):
                        self.order_manager.active_request_id = request_id
                        self.order_manager.active_operation_id = operation_id
                    result = self._execute_tool(
                        call.name,
                        call.arguments
                    )

                    tool_outputs.append({
                        "type": "function_call_output",
                        "call_id": call.call_id,
                        "output": json.dumps(
                            result,
                            ensure_ascii=False
                        )
                    })

                self.conversation_history.extend(tool_outputs)

                response = self.client.responses.create(
                    model=OPENAI_MODEL,
                    instructions=SYSTEM_PROMPT,
                    input=self.conversation_history,
                    tools=self._get_tools(),
                    tool_choice="auto",
                    max_output_tokens=500
                )

            answer = response.output_text

            if not answer:
                answer = "Tôi chưa xử lý được yêu cầu này."

            self.conversation_history.append({
                "role": "assistant",
                "content": answer
            })

            self.conversation_history = (
                self.conversation_history[-self.max_history:]
            )

            if request_id:
                self.completed_web_requests[request_id] = {
                    "answer": answer,
                    "action": self.last_action,
                    "actions": list(self.last_ui_actions)
                }
                self.completed_web_requests.move_to_end(request_id)
                while len(self.completed_web_requests) > 100:
                    self.completed_web_requests.popitem(last=False)

            return answer

        except Exception as error:
            print("[OpenAI ERROR]", error)

            # Loại bỏ câu hỏi vừa thêm nếu xử lý thất bại.
            if self.conversation_history:
                last = self.conversation_history[-1]

                if (
                    isinstance(last, dict)
                    and last.get("role") == "user"
                ):
                    self.conversation_history.pop()

            answer = "Xin lỗi, hiện tại tôi chưa xử lý được yêu cầu."
            if request_id:
                self.completed_web_requests[request_id] = {
                    "answer": answer,
                    "action": self.last_action,
                    "actions": list(self.last_ui_actions)
                }
                self.completed_web_requests.move_to_end(request_id)
                while len(self.completed_web_requests) > 100:
                    self.completed_web_requests.popitem(last=False)
            return answer

    def reset(self):
        self.conversation_history.clear()
        print("[CHATBOT] Conversation history cleared.")
