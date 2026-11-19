import os

from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain_openai import ChatOpenAI
from pydantic import BaseModel

load_dotenv()


class Weather(BaseModel):
    """最终抽取的结构化天气数据。"""

    temperature: int
    weather: str


def get_weather(city: str) -> str:
    """查询城市天气。

    Args:
        city: 中文城市名，例如 "上海"、"北京"。

    Returns:
        该城市的天气描述；查不到时返回错误信息。
    """
    weather_data = {
        "上海": {"temperature": 22, "weather": "晴天"},
        "北京": {"temperature": 18, "weather": "多云"},
        "深圳": {"temperature": 28, "weather": "小雨"},
    }
    result = weather_data.get(city, {"error": "没有找到该城市的天气数据"})
    return str(result)


model = ChatOpenAI(
    model=os.getenv("LLM_MODEL"),
    base_url=os.getenv("LLM_BASE_URL"),
    api_key=os.getenv("LLM_API_KEY"),
)

# Agent 负责调用工具、返回有来源的自然语言回答。
agent = create_agent(
    model=model,
    tools=[get_weather],
)

# 第二步：用结构化模型把 Agent 的文本回答抽取为结构化对象。
# （create_agent 的 response_format 对当前 qwen/DashScope 组合不可靠，
# 后置抽取更稳）
extractor = model.with_structured_output(Weather)


def run(city: str):
    result = agent.invoke(
        {"messages": [{"role": "user", "content": f"{city}的天气如何?"}]}
    )
    answer = result["messages"][-1].content

    weather: Weather = extractor.invoke(
        "请把下面的文字抽取为结构化天气数据，只包含温度与天气状况：\n" + answer
    )
    return answer, weather


if __name__ == "__main__":
    answer, weather = run("上海")
    print("=== Agent 原始回答 ===")
    print(answer)
    print("\n=== 结构化输出 ===")
    print("类型:", type(weather).__name__)
    print("温度:", weather.temperature)
    print("天气:", weather.weather)
