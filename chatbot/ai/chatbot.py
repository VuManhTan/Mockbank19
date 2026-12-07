
import json

from openai import OpenAI

from config import OPENAI_API_KEY, OPENAI_MODEL
from ai.prompt import SYSTEM_PROMPT


class ChatBot:

    def __init__(self, order_manager):
        self.client = OpenAI(api_key=OPENAI_API_KEY)
        self.order_manager = order_manager

        self.conversation_history = []
        self.max_history = 30

        # Hành động để main.py xử lý sau khi AI trả lời.
        self.last_action = None

    def _get_tools(self):
        return [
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
                    "Ghi nhận đơn lên Web Order/Firebase. Chỉ gọi khi người dùng "
                    "đã yêu cầu đặt đơn và đã chọn bàn cùng phương thức thanh toán."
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

            if name == "search_menu":
                products = self.order_manager.search_products(
                    args["keyword"]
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

            if name == "add_item":
                return self.order_manager.add_item(
                    product_id=args["product_id"],
                    quantity=args["quantity"],
                    note=args["note"]
                )

            if name == "update_quantity":
                return self.order_manager.update_quantity(
                    args["product_id"],
                    args["quantity"]
                )

            if name == "remove_item":
                return self.order_manager.remove_item(
                    args["product_id"]
                )

            if name == "view_cart":
                return self.order_manager.get_cart_summary()

            if name == "clear_cart":
                return self.order_manager.clear_cart()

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
                    "total": self.order_manager.get_total()
                }

                return {
                    "success": True,
                    "message": (
                        "Giỏ hàng đã được chuẩn bị. "
                        "Chưa tạo đơn hàng và chưa chọn phương thức "
                        "thanh toán."
                    ),
                    "items": items,
                    "total": self.order_manager.get_total()
                }

            if name == "place_order":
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
                "message": "Không thể thực hiện thao tác này."
            }

    def ask(self, question):

        if not question or not question.strip():
            return "Bạn chưa nói gì với tôi."

        self.last_action = None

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

            return "Xin lỗi, hiện tại tôi chưa xử lý được yêu cầu."

    def reset(self):
        self.conversation_history.clear()
        print("[CHATBOT] Conversation history cleared.")
