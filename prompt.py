"""单文件 Prompt 试验：读取 .env，用 flash 模型分析一份售前沟通记录。

运行：python prompt.py
"""

import os

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

SYSTEM_PROMPT_V1 = """
你是一名企业 AI 解决方案售前顾问。

你的任务是分析客户提供的沟通记录，
识别客户的业务背景、业务痛点和潜在 AI 应用场景。

请遵守以下要求：

1. 只能根据客户提供的信息提取事实。
2. 不允许编造客户预算、企业规模和技术环境。
3. 无法确定的信息填写 null。
4. 将客户明确提出的需求和你的建议分开。
5. 不要直接认定客户一定需要 RAG 或 Agent。
6. 输出简洁、专业、便于售前人员阅读。
7. 使用纯文本输出，不要使用 Markdown 语法（不要用 **、#、|、代码块、表格）。
8. 层级关系用「-」加缩进表示，每条信息单独一行，不要使用行尾空格。

请先输出以下字段：
- 客户行业
- 企业背景
- 业务痛点
- 潜在 AI 应用场景
- 部署要求
- 待确认问题
- 下一步销售建议
"""

# 故意留白（没提预算、没提服务器），用来检验模型会不会编造信息
CUSTOMER_RECORD = """
客户：我们是一家做工业设备维保的公司，全国大概有几百个售后工程师。

我们现在的麻烦是，工程师遇到问题时，基本靠微信群问老师傅，
历史工单和维修手册堆在系统里，但没人愿意去翻。

新人上手特别慢，一个设备型号的常见故障，能反复问上十几遍。

客户：另外我们老板很在意数据安全，说不能把资料传到外面去。

客户：我们内部现在有一套老的 OA，还有个工单系统，是外包做的，
接口文档应该还能找到。我们想先看看能不能做个“问答机器人”。

客户：具体预算还没定，得等我们信息化负责人回来再谈。
"""


def main() -> None:
    client = OpenAI(
        api_key=os.getenv("LLM_API_KEY"),
        base_url=os.getenv("LLM_BASE_URL"),
    )
    response = client.chat.completions.create(
        model=os.getenv("LLM_MODEL"),
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT_V1},
            {"role": "user", "content": CUSTOMER_RECORD},
        ],
        temperature=0.3,
    )
    print(response.choices[0].message.content)
    print("Usage:", response.usage)


if __name__ == "__main__":
    main()
