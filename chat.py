import os
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

client = OpenAI(
    api_key=os.getenv("LLM_API_KEY"),
    base_url=os.getenv("LLM_BASE_URL"),
)

response = client.chat.completions.create(
    model=os.getenv("LLM_MODEL"),
    messages=[
        {
            "role": "system",
            "content": "你是一位专业的企业AI解决方案顾问。"
        },
        {
            "role": "user",
            "content": "请解释企业为什么需要RAG知识库。"
        }
    ],
    temperature=0.3,
)

print(response.choices[0].message.content)
print("Usage:", response.usage)