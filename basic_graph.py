from typing_extensions import TypedDict
from langgraph.graph import (
    StateGraph,
    START,
    END,
)
from typing import Annotated
from operator import add

class BasicState(TypedDict):
    question: str
    result: Annotated[str,add]


class RepairInput(TypedDict):
    question: str

def receive_question(state: BasicState):
    return {
        "result": f"收到问题：{state['question']}"
    }


def generate_answer(state: BasicState):
    return {
        "result": (
            # state["result"] +
            "，这是 LangGraph 的第一个工作流。"
        )
    }


builder = StateGraph(BasicState,input_schema=RepairInput)

builder.add_node(
    "receive_question",
    receive_question
)

builder.add_node(
    "generate_answer",
    generate_answer
)

builder.add_edge(
    START,
    "receive_question"
)

builder.add_edge(
    "receive_question",
    "generate_answer"
)

builder.add_edge(
    "generate_answer",
    END
)

graph = builder.compile()


result = graph.invoke({
    "question": "什么是设备维修 Agent",
    "result": ""
})

print(result)