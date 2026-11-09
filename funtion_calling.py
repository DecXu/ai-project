import os
import json

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

client = OpenAI(
    api_key=os.getenv("LLM_API_KEY"),
    base_url=os.getenv("LLM_BASE_URL")
)


# 1. 定义真正执行的 Python 函数
def get_weather(city: str):
    weather_data = {
        "上海": {"temperature": 22, "weather": "晴天"},
        "北京": {"temperature": 18, "weather": "多云"},
        "深圳": {"temperature": 28, "weather": "小雨"}
    }

    return weather_data.get(
        city,
        {"error": "没有找到该城市的天气数据"}
    )


# 2. 向模型声明工具
tools = [
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "查询指定城市的天气",
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {
                        "type": "string",
                        "description": "城市名称"
                    }
                },
                "required": ["city"],
                "additionalProperties": False
            },
            "strict": True
        }
    }
]


# 3. 建立函数名称与 Python 函数的对应关系
available_functions = {
    "get_weather": get_weather
}


# 4. 向模型发送请求
messages = [
    {
        "role": "user",
        "content": "上海现在天气怎么样？"
    }
]

response = client.chat.completions.create(
    model=os.getenv("LLM_MODEL"),
    messages=messages,
    tools=tools,
    tool_choice="auto"
)

message = response.choices[0].message

# 5. 判断模型是否请求调用工具
if message.tool_calls:
    print("有工具调用")
    print(message)

    # 保存模型发出的工具调用消息
    messages.append(message)

    # 6. 执行模型请求的工具
    for tool_call in message.tool_calls:

        function_name = tool_call.function.name

        arguments = json.loads(
            tool_call.function.arguments
        )

        function = available_functions.get(function_name)

        if function is None:
            result = {"error": "不支持的函数"}
        else:
            result = function(**arguments)

        # 7. 把执行结果交还给模型
        messages.append({
            "role": "tool",
            "tool_call_id": tool_call.id,
            "content": json.dumps(
                result,
                ensure_ascii=False
            )
        })

    # 8. 再次请求模型，生成最终回答
    final_response = client.chat.completions.create(
        model=os.getenv("LLM_MODEL"),
        messages=messages
    )

    print(final_response.choices[0].message.content)

else:
    print("没有工具调用")
    print(message.content)