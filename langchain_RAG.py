"""LangChain RAG 核心抽象学习示例。

本示例把 RAG 里的几个核心概念「串起来」，方便学习每个抽象的职责
以及它们之间是如何协作的：

Document          -> 一条带元数据的文本片段
DocumentLoader    -> 把原始数据加载成 Document（示例里是内置文本，可扩展到文件/数据库）
TextSplitter      -> 把长文本切成可检索的小块，并把元数据原封不动带过去
Embedding         -> 把文本转成向量（读取 .env 的云端语义嵌入模型）
VectorStore       -> 存储向量并支持相似度搜索
BaseRetriever     -> 封装「给 query 返回相关 Document」的检索逻辑（同步 + 异步）
LCEL 链           -> 检索 + 拼接上下文 +（可选）调用大模型生成答案

配置好 .env（LLM_API_KEY / LLM_BASE_URL）后，嵌入与生成都会走云端真实模型；
缺少密钥时会在启动阶段直接报错提示。

运行（在仓库根目录）：
    .venv/bin/python langchain_RAG.py
"""

from __future__ import annotations

import asyncio
import os
from typing import Iterable, Iterator

# 可选：加载 .env（与本仓库其他项目保持一致，缺失也不影响运行）
try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:  # pragma: no cover - 依赖缺失时静默降级
    pass

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.document_loaders import BaseLoader
from langchain_core.embeddings import Embeddings
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.retrievers import BaseRetriever
from langchain_core.runnables import RunnablePassthrough
from langchain_core.vectorstores import InMemoryVectorStore
from langchain_text_splitters import RecursiveCharacterTextSplitter
from pydantic import ConfigDict


# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------
CHUNK_SIZE = 150
CHUNK_OVERLAP = 30
TOP_K = 3

SEP = "=" * 60


# ===========================================================================
# 1. Embedding：把文本转成向量
# ===========================================================================
def _build_embeddings() -> Embeddings:
    """根据 .env 的「向量模型」配置构建云端语义嵌入模型（OpenAI 兼容接口）。

    读取 DASHSCOPE_API_KEY / EMBEDDING_BASE_URL / EMBEDDING_MODEL /
    EMBEDDING_BATCH_SIZE / EMBEDDING_TIMEOUT；其中 Key 与 Base URL 缺省时
    回退到 LLM 的同名配置。返回的 Embeddings 会被 VectorStore 直接调用。
    """
    api_key = os.getenv("DASHSCOPE_API_KEY") or os.getenv("LLM_API_KEY")
    base_url = os.getenv("EMBEDDING_BASE_URL") or os.getenv("LLM_BASE_URL")
    if not api_key:
        raise RuntimeError("缺少 DASHSCOPE_API_KEY / LLM_API_KEY，请在 .env 中配置后再运行。")

    from langchain_openai import OpenAIEmbeddings

    return OpenAIEmbeddings(
        model=os.getenv("EMBEDDING_MODEL", "qwen3.7-text-embedding"),
        base_url=base_url,
        api_key=api_key,
        chunk_size=int(os.getenv("EMBEDDING_BATCH_SIZE", "10")),
        request_timeout=float(os.getenv("EMBEDDING_TIMEOUT", "60")),
        # 兼容端点不保证支持 tiktoken 长度校验，关闭后直接发送原始文本
        check_embedding_ctx_length=False,
    )


# ===========================================================================
# 2. DocumentLoader：把原始数据加载成 Document
# ===========================================================================
class KnowledgeBaseLoader(BaseLoader):
    """从内置文本加载 Document 的加载器（教学用）。

    BaseLoader 只要求实现 lazy_load() -> Iterator[Document]，
    load() 会在基类里自动把迭代器收集成 list[Document]。

    元数据里的 source 字段在后面切块、检索、引用来源时会被原样传下去，
    这是 RAG 里「回答要带出处」的关键。
    """

    def __init__(self, docs: Iterable[tuple[str, str]]) -> None:
        self.docs = list(docs)

    def lazy_load(self) -> Iterator[Document]:
        for source, text in self.docs:
            yield Document(page_content=text, metadata={"source": source})

    @classmethod
    def from_texts(cls, texts: dict[str, str]) -> KnowledgeBaseLoader:
        return cls(list(texts.items()))


# ===========================================================================
# 3. 知识库内容（内置，便于离线运行）
# ===========================================================================
KNOWLEDGE_BASE: dict[str, str] = {
    "设备维护手册.txt": """
        冷却系统每 500 运行小时需要更换冷却液，滤网每 250 小时清洗一次。
        轴承温度超过 85 摄氏度时必须停机检查，否则会造成永久性损坏。
        液压油建议每 1000 小时更换，且更换后需排空系统内残留空气。
    """.strip(),
    "安全操作规程.txt": """
        操作设备前必须佩戴防护眼镜与防滑手套。
        禁止在设备运行期间打开防护罩，清理堵塞前必须先断电并上锁挂牌。
        发现异常噪声或震动时应立即停机，严禁带病运行。
    """.strip(),
    "备件管理制度.txt": """
        常用易损件（密封圈、滤芯、皮带）库存应保持不低于 2 个月用量。
        采购请采用原厂备件，非原厂配件可能导致设备保修失效。
        备件领用需填写领用单并注明设备编号与故障现象。
    """.strip(),
}


# ===========================================================================
# 4. TextSplitter：把长文档切成可检索的小块
# ===========================================================================
def split_documents(docs: list[Document]) -> list[Document]:
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        separators=["\n\n", "\n", "。", "！", "？", "；", " ", ""],
    )
    chunks = splitter.split_documents(docs)
    return chunks


# ===========================================================================
# 5. VectorStore：存储向量并做相似度检索
# ===========================================================================
def build_vector_store(chunks: list[Document]) -> InMemoryVectorStore:
    embeddings = _build_embeddings()
    store = InMemoryVectorStore(embedding=embeddings)
    store.add_documents(chunks)
    return store


# ===========================================================================
# 6. BaseRetriever：自定义检索器
# ===========================================================================
class VectorStoreRetriever(BaseRetriever):
    """围绕 VectorStore 实现的自定义 Retriever。

    BaseRetriever 本身是 Runnable，只需要实现同步 _get_relevant_documents
    和异步 _aget_relevant_documents 即可。上面两个方法都接收 query 字符串，
    返回 list[Document]。

    这里额外演示了如何用相似度得分做阈值过滤：得分低于 min_score 的片段
    会被丢弃，避免把完全不相关的内容塞进上下文。
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    vector_store: InMemoryVectorStore
    top_k: int = TOP_K
    min_score: float = 0.0

    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun
    ) -> list[Document]:
        hits = self.vector_store.similarity_search_with_score(query, k=self.top_k)
        return [doc for doc, score in hits if score >= self.min_score]

    async def _aget_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun
    ) -> list[Document]:
        hits = await self.vector_store.asimilarity_search_with_score(query, k=self.top_k)
        return [doc for doc, score in hits if score >= self.min_score]


# ===========================================================================
# 7. LCEL 检索 + 生成链
# ===========================================================================
def format_docs(docs: list[Document]) -> str:
    """把检索到的 Document 拼成上下文文本，并保留出处。"""
    if not docs:
        return "(无相关上下文)"
    parts = []
    for doc in docs:
        source = doc.metadata.get("source", "未知")
        parts.append(f"[来源：{source}]\n{doc.page_content}")
    return "\n\n".join(parts)


def build_rag_chain(retriever: BaseRetriever):
    """构建「检索 -> 拼上下文 -> 组提示词 -> (可选) 生成」的 LCEL 链。"""
    prompt = ChatPromptTemplate.from_messages(
        [
            ("system", "你是一名设备维护助手。只根据提供的上下文回答问题，不要编造。"),
            ("human", "上下文：\n{context}\n\n问题：{question}\n\n请用中文简要回答。"),
        ]
    )

    # 检索 + 上下文拼接：query -> [Document] -> str
    context_chain = (
        {"context": retriever | format_docs, "question": RunnablePassthrough()}
        | prompt
    )

    llm = _maybe_build_llm()
    if llm is not None:
        return context_chain | llm | StrOutputParser()
    return context_chain


def _maybe_build_llm():
    """若配置了 LLM_API_KEY，返回真实的聊天模型；否则返回 None。"""
    api_key = os.getenv("LLM_API_KEY")
    base_url = os.getenv("LLM_BASE_URL")
    if not api_key:
        return None
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        model=os.getenv("LLM_MODEL", "qwen3.8-flash"),
        base_url=base_url or "https://dashscope.aliyuncs.com/compatible-mode/v1",
        api_key=api_key,
        temperature=0,
    )


# ===========================================================================
# 演示入口
# ===========================================================================
def _print_docs(docs: list[Document], label: str) -> None:
    print(f"\n--- {label} ---")
    for i, doc in enumerate(docs, 1):
        src = doc.metadata.get("source", "?")
        print(f"  [{i}] source={src}")
        print(f"      {doc.page_content}")


def demo_document_and_loader() -> tuple[list[Document], list[Document]]:
    print(f"\n{SEP}\n步骤 1：Document 与 DocumentLoader\n{SEP}")
    print("Document = page_content（正文）+ metadata（元数据，如来源、页号等）。\n")

    loader = KnowledgeBaseLoader.from_texts(KNOWLEDGE_BASE)
    docs = loader.load()
    print(f"加载完成：{len(docs)} 篇文档")
    _print_docs(docs, "原始文档")

    print("\n步骤 2：TextSplitter 切分文档")
    chunks = split_documents(docs)
    print(f"切分后得到 {len(chunks)} 个片段（原文档 {len(docs)} 篇）")
    print("注意：元数据（source）会被原样保留到每个片段上，用于检索后引用出处。")
    _print_docs(chunks[:4], "前 4 个片段（示例）")
    return docs, chunks


def demo_vector_store(chunks: list[Document]) -> InMemoryVectorStore:
    print(f"\n{SEP}\n步骤 3：Embedding + VectorStore 建索引\n{SEP}")
    store = build_vector_store(chunks)
    used_model = os.getenv("EMBEDDING_MODEL", "qwen3.7-text-embedding")
    print(f"已向量库写入 {len(chunks)} 个片段的向量（嵌入模型：{used_model}）\n")

    query = "冷却液多久更换一次"
    print(f"查询：{query!r}")
    results = store.similarity_search_with_score(query, k=TOP_K)
    print("相似度搜索结果（带得分）：")
    for doc, score in results:
        print(f"  score={score:.4f}  source={doc.metadata.get('source')}")
        print(f"      {doc.page_content[:120]}")
    return store


def demo_retriever(store: InMemoryVectorStore) -> None:
    print(f"\n{SEP}\n步骤 4：BaseRetriever / Retriever 检索\n{SEP}")

    # 方式 A：VectorStore 自带的 as_retriever（内置 VectorStoreRetriever 适配器）
    built_in = store.as_retriever(search_kwargs={"k": TOP_K})
    print("方式 A：store.as_retriever(...)  ->  类型：", type(built_in).__name__)

    # 方式 B：手写 BaseRetriever 子类（本示例重点演示）
    custom = VectorStoreRetriever(vector_store=store, top_k=TOP_K, min_score=0.0)

    question = "液压油更换周期是多少？"
    print(f"\n问题：{question}\n")

    print("--- custom retriever.invoke(question) ---")
    docs = custom.invoke(question)
    _print_docs(docs, "自定义检索器返回")

    print("--- custom retriever.batch([q1, q2]) 批量检索 ---")
    batch_docs = custom.batch(["轴承温度过高怎么办", "备件必须用原厂吗"])
    for q, ds in zip(["轴承温度过高怎么办", "备件必须用原厂吗"], batch_docs):
        print(f"  Q: {q} -> {len(ds)} 条片段")

    print("--- custom retriever.ainvoke(question) 异步检索 ---")
    async_docs = asyncio.run(custom.ainvoke(question))
    print(f"  异步返回 {len(async_docs)} 条片段")


def demo_rag_chain(retriever: BaseRetriever) -> None:
    print(f"\n{SEP}\n步骤 5：LCEL 检索 + 生成链\n{SEP}")
    chain = build_rag_chain(retriever)
    question = "设备异常噪声该怎么处理？"

    print(f"问题：{question}\n")
    result = chain.invoke(question)

    # 有 LLM 时 result 是字符串答案；没 LLM 时 result 是 PromptValue（只展示提示词）
    print("--- 链输出 ---")
    if hasattr(result, "to_messages"):
        print("（未配置 LLM_API_KEY，下面是构造好的提示词，供你查看上下文是否已注入）")
        messages = result.to_messages()
        print(messages[1].content if len(messages) > 1 else result)
    else:
        print(result)


def main() -> None:
    _, chunks = demo_document_and_loader()
    store = demo_vector_store(chunks)

    # 同时暴露两种 Retriever：自定义子类 + 内置 as_retriever，供步骤 4/5 使用
    custom_retriever = VectorStoreRetriever(vector_store=store, top_k=TOP_K, min_score=0.0)
    demo_retriever(store)
    demo_rag_chain(custom_retriever)

    print(f"\n{SEP}\n学习要点小结\n{SEP}")
    print("1. Document：page_content 是正文，metadata 承载来源等索引信息。")
    print("2. DocumentLoader：实现 lazy_load 即可，load() 自动收集成列表。")
    print("3. TextSplitter：切分后元数据原样带下，便于检索结果回溯出处。")
    print("4. VectorStore：add_documents 写入向量，similarity_search 做近邻检索。")
    print("5. BaseRetriever：实现 _get_relevant_documents / _aget_relevant_documents，")
    print("   即得到一个可与 LCEL 链直接组合的 Retriever（支持 invoke / batch / ainvoke）。")
    print("6. 想接入真实数据：把 KnowledgeBaseLoader 换成真实的文件/数据库加载器即可；")
    print("   嵌入模型通过 .env 的 EMBEDDING_MODEL 配置，无需改代码。")


if __name__ == "__main__":
    main()
