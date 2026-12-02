"""LangChain LCEL 链：展示 ChatPromptTemplate | model 的可组合写法。"""

from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from ...services.model_factory import build_chat_model, build_structured_model


class MaintenanceSummary(BaseModel):
    conclusion: str = Field(description="维修问题结论")
    evidence: list[str] = Field(description="证据来源，例如 FC-001 第1页")
    actions: list[str] = Field(description="建议的安全处理步骤")


def build_answer_chain(alias: str | None = None):
    prompt = ChatPromptTemplate.from_messages(
        [
            ("system", "根据给定证据回答维修问题，不得补充证据之外的事实。"),
            ("human", "问题：{question}\n\n证据：\n{evidence}"),
        ]
    )
    return prompt | build_chat_model(alias=alias)


def build_summary_chain(alias: str | None = None):
    prompt = ChatPromptTemplate.from_messages(
        [
            ("system", "将维修结论整理为结构化结果。证据和安全步骤不得遗漏。"),
            ("human", "问题：{question}\n\n回答：\n{answer}"),
        ]
    )
    return prompt | build_structured_model(MaintenanceSummary, alias=alias)
