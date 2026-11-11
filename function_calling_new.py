"""函数调用（tool calling）完整流程演示。

链路：
    用户提问 → 模型判断要不要调工具 → 后端执行 Python 函数
    → 结果以 role="tool" 回传 → 模型基于结果生成最终回答

工具实现放在 tool.py，这里只负责声明、调度和对话编排。
"""

import json
import os
import sys

from dotenv import load_dotenv
from openai import OpenAI

from tool import search_solution_catalog

load_dotenv()

MODEL_NAME = os.getenv("LLM_MODEL")

# 防止模型反复调工具停不下来
MAX_ROUNDS = 5

client = OpenAI(
    api_key=os.getenv("LLM_API_KEY"),
    base_url=os.getenv("LLM_BASE_URL"),
)

# 1. 向模型声明工具：名字、用途、参数结构
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_solution_catalog",
            "description": ("根据行业和业务场景，" "查询本地企业 AI 解决方案目录"),
            "parameters": {
                "type": "object",
                "properties": {
                    "industry": {"type": "string", "description": "客户所属行业"},
                    "scenario": {"type": "string", "description": "希望改善的业务场景"},
                },
                "required": ["industry", "scenario"],
            },
        },
    }
]

# 2. 函数名 → Python 函数。模型只会返回名字字符串，执行必须靠这张表
AVAILABLE_FUNCTIONS = {
    "search_solution_catalog": search_solution_catalog,
}

DEFAULT_QUESTION = "客户是一家物流企业，希望改善客户咨询自动化，有没有合适的方案？"

messages = [
    {
        "role": "system",
        "content": "你是一位企业 AI 解决方案顾问。需要查询方案时必须调用工具，不要凭记忆编造方案。",
    },
    {
        "role": "user",
        # 允许 python function_calling_new.py "你的问题" 临时换问题
        "content": sys.argv[1] if len(sys.argv) > 1 else DEFAULT_QUESTION,
    },
]

for round_no in range(1, MAX_ROUNDS + 1):
    response = client.chat.completions.create(
        model=MODEL_NAME,
        messages=messages,
        tools=TOOLS,
        tool_choice="auto",
    )

    assistant_message = response.choices[0].message
    

    # 模型没请求工具，说明它可以直接回答，结束循环
    if not assistant_message.tool_calls:
        print(f"=== 第 {round_no} 轮：模型直接回答 ===")
        print(assistant_message.content)
        break

    print(f"=== 第 {round_no} 轮：模型请求调用 {len(assistant_message.tool_calls)} 个工具 ===")

    # 3. 把 assistant 的工具调用消息加入历史。
    #    必须整条 append（含 tool_calls），只存 content 会导致下一轮 400：
    #    "tool message must follow an assistant message with tool_calls"
    messages.append(assistant_message)

    for tool_call in assistant_message.tool_calls:
        function_name = tool_call.function.name
        raw_arguments = tool_call.function.arguments

        print(f"  工具名：{function_name}")
        print(f"  原始参数（JSON 字符串）：{raw_arguments}")

        # 4. 解析参数并执行。arguments 是字符串，不是 dict
        try:
            arguments = json.loads(raw_arguments) if raw_arguments else {}
        except json.JSONDecodeError as exc:
            result = {"error": f"模型给的参数不是合法 JSON：{exc}"}
        else:
            function = AVAILABLE_FUNCTIONS.get(function_name)
            if function is None:
                result = {"error": f"不支持的函数：{function_name}"}
            else:
                try:
                    result = function(**arguments)
                except Exception as exc:
                    # 工具报错也要回传给模型，让它自己决定怎么解释
                    result = {"error": f"工具执行失败：{exc}"}

        if isinstance(result, list) and not result:
            # 空结果补一句说明，避免模型看到 [] 后胡乱推测
            result = {"message": "目录中没有匹配的方案，请如实告知客户"}

        print(f"  执行结果：{json.dumps(result, ensure_ascii=False)}")

        # 5. 工具结果以 role="tool" 加入历史，tool_call_id 必须与请求一一对应
        messages.append(
            {
                "role": "tool",
                "tool_call_id": tool_call.id,
                "content": json.dumps(result, ensure_ascii=False),
            }
        )
else:
    print(f"达到最大轮数 {MAX_ROUNDS}，模型仍在请求调用工具，终止")
