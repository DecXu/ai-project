"""三个版本的 Prompt 对比实验：看约束和 Few-shot 分别带来什么变化。

V1：只有角色和任务说明
V2：角色 + 任务 + 约束 + 输出字段
V3：V2 + 2 个 Few-shot 示例

运行：python prompt_new.py
"""

import os

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

SYSTEM_PROMPT_V1 = """
你是一名企业 AI 解决方案售前顾问。

你的任务是分析客户提供的沟通记录，识别客户的业务背景、业务痛点和潜在 AI 应用场景。
"""

SYSTEM_PROMPT_V2 = """
你是一名企业 AI 解决方案售前顾问。

你的任务是分析客户提供的沟通记录，识别客户的业务背景、业务痛点和潜在 AI 应用场景。

请遵守以下约束：
1. 只能根据客户提供的信息提取事实。
2. 不允许编造客户的预算、企业规模和技术环境。
3. 无法确定的信息填写 null，不要猜测。
4. 将客户明确提出的需求和你的建议分开。
5. 不要直接认定客户一定需要 RAG 或 Agent。
6. 只输出 JSON 对象，不要输出解释文字，不要使用 Markdown 代码块。

输出字段：
{
  "industry": "客户所属行业",
  "business_pains": ["客户提到的业务痛点"],
  "potential_ai_scenarios": ["潜在 AI 应用场景"],
  "deployment_requirements": "客户提出的部署或数据合规要求，没有则为 null",
  "missing_information": ["需要向客户进一步确认的信息"]
}
"""

SYSTEM_PROMPT_V3 = """
你是一名企业 AI 解决方案售前顾问。

你的任务是分析客户提供的沟通记录，识别客户的业务背景、业务痛点和潜在 AI 应用场景。

请遵守以下约束：
1. 只能根据客户提供的信息提取事实。
2. 不允许编造客户的预算、企业规模和技术环境。
3. 无法确定的信息填写 null，不要猜测。
4. 将客户明确提出的需求和你的建议分开。
5. 不要直接认定客户一定需要 RAG 或 Agent。
6. 只输出 JSON 对象，不要输出解释文字，不要使用 Markdown 代码块。

输出字段：
{
  "industry": "客户所属行业",
  "business_pains": ["客户提到的业务痛点"],
  "potential_ai_scenarios": ["潜在 AI 应用场景"],
  "deployment_requirements": "客户提出的部署或数据合规要求，没有则为 null",
  "missing_information": ["需要向客户进一步确认的信息"]
}

下面给出两个示例，请严格参照示例的字段取值方式和判断标准。
"""

# Few-shot 用真实的 user/assistant 多轮消息表达，比写在 system 里更稳定
FEW_SHOT_MESSAGES = [
    {
        "role": "user",
        "content": """输入：我们是一家物流企业，每天有大量客服咨询，
主要涉及货物状态查询、异常件处理和投诉。
目前客服人员需要手动查询多个系统。""",
    },
    {
        "role": "assistant",
        "content": """{
  "industry": "物流",
  "business_pains": [
    "客服需要手动查询多个系统",
    "每天有大量重复咨询"
  ],
  "potential_ai_scenarios": [
    "智能客服",
    "物流异常处理助手"
  ],
  "deployment_requirements": null,
  "missing_information": [
    "现有系统是否开放 API",
    "每天客服咨询量",
    "是否需要人工转接"
  ]
}""",
    },
    {
        "role": "user",
        "content": """输入：我们是一家做工业设备维保的公司，全国有几百个售后工程师。
工程师遇到问题基本靠微信群问老师傅，历史工单和维修手册堆在系统里没人翻。
新人上手特别慢，同一个型号的常见故障能反复问十几遍。
老板很在意数据安全，说不能把资料传到外面去。具体预算还没定。""",
    },
    {
        "role": "assistant",
        "content": """{
  "industry": "工业设备维保",
  "business_pains": [
    "工程师遇到问题依赖微信群询问老师傅",
    "历史工单和维修手册利用率低",
    "新人上手慢，常见故障被反复询问"
  ],
  "potential_ai_scenarios": [
    "设备维保知识问答助手",
    "工单与维修手册知识检索"
  ],
  "deployment_requirements": "客户要求资料不能传出企业外部",
  "missing_information": [
    "项目预算范围",
    "工单系统是否提供可用的接口文档",
    "历史工单和维修手册的数据量与格式"
  ]
}""",
    },
]

# 待分析的真实输入，与上面两个示例领域不同，用于观察泛化效果
CUSTOMER_RECORD = """输入：我们是本地一家城市商业银行，做零售信贷，客户经理大概有两百多人。
现在最头疼的是写尽职调查报告，一份报告要翻企业征信、流水、工商信息，
还有行内的风控政策，一个客户经理写一份要两三个小时，质量还参差不齐，
风控那边经常打回来重写。
我们行里对数据管得很严，所有系统都在内网，外部 API 调用都要走安全评估。
想问问能不能用大模型帮客户经理把报告初稿写出来。
我们科技部有十几个人，今年预算还没批下来。"""

VERSIONS = {
    # 值为 (system 提示词, few-shot 消息列表)，V1/V2 没有示例，V3 追加两组问答
    "V1": (SYSTEM_PROMPT_V1, []),
    "V2": (SYSTEM_PROMPT_V2, []),
    "V3": (SYSTEM_PROMPT_V3, FEW_SHOT_MESSAGES),
}


def ask(client: OpenAI, system_prompt: str, few_shot: list[dict]) -> str:
    response = client.chat.completions.create(
        model=os.getenv("LLM_MODEL"),
        messages=[
            {"role": "system", "content": system_prompt},
            *few_shot,  # 展开示例消息，V1/V2 是空列表，等于没有示例
            {"role": "user", "content": CUSTOMER_RECORD},
        ],
        temperature=0.3,
    )
    return response.choices[0].message.content


def main() -> None:
    client = OpenAI(
        api_key=os.getenv("LLM_API_KEY"),
        base_url=os.getenv("LLM_BASE_URL"),
    )
    for name, (system_prompt, few_shot) in VERSIONS.items():
        print(f"\n{'=' * 24} {name} {'=' * 24}")
        print(ask(client, system_prompt, few_shot))


if __name__ == "__main__":
    main()
