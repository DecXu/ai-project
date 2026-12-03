# Manufacturing RAG Assistant 2.0

制造企业设备维修知识库 RAG 问答服务（进阶检索版）。在 1.0「解析 → 清洗 → 切块 → Embedding → 检索 → 生成」的基础上，2.0 引入了一套更接近生产环境的检索链路：

> **Query Rewrite（访问文本模型改写查询） → 向量 + BM25 混合召回 → RRF 融合 → qwen3-rerank 云端重排 → 大模型基于资料回答**

## 相比 1.0 新增能力

| 能力 | 说明 | 模块 |
| --- | --- | --- |
| **Query Rewrite** | 调用文本模型把口语化问题改写成更利于检索的表达，并抽取关键词，改写失败自动回退原始问题 | `services/query_rewriter.py` |
| **混合检索** | 向量语义召回 + BM25 关键词召回并行，兼顾「语义相近」与「型号/故障代码精确命中」 | `services/bm25_retriever.py`、`services/hybrid_retriever.py` |
| **RRF 融合** | 用 Reciprocal Rank Fusion 按名次而非分数融合两路结果，避免量纲不一致 | `services/rrf.py` |
| **Reranker 重排** | 调用云端 `qwen3-rerank` 对候选逐对打分精排，把真正相关的片段顶到最前；失败 fail-open | `services/reranker.py` |

其余基础能力（PDF 解析、清洗、切块、Embedding、Chroma、来源可追溯、防幻觉）与 1.0 保持一致。

## 检索流水线

```
用户问题
  │
  ▼  ① Query Rewrite（qwen 文本模型）
  │     └─ rewritten_query + keywords（失败则回退原问题）
  ▼  ② 混合召回（可优化为并行）
  │     ├─ 向量检索：embedding → Chroma Top-N（语义）
  │     └─ BM25 检索：jieba 分词 → rank_bm25 Top-N（关键词）
  ▼  ③ RRF 融合
  │     └─ 按名次融合两路候选，得到融合排序
  ▼  ④ qwen3-rerank 精排
  │     └─ 用原始问题逐对打分，截取 Top-K（失败则保留融合顺序）
  ▼  ⑤ 生成
        └─ 拼接带编号上下文 → 文本模型生成答案，返回来源与打分
```

## 目录结构

```
manufacturing-RAG-assistant-2.0/
├── app/
│   ├── main.py                 # FastAPI 入口与四个接口（上传/索引/问答/仅检索）
│   ├── config.py               # 环境变量配置（含改写/混合/重排参数）
│   ├── schemas.py              # 请求 / 响应模型
│   ├── prompts.py              # RAG 提示词
│   └── services/
│       ├── document_loader.py  # PDF 解析
│       ├── document_cleaner.py # 文本清洗
│       ├── chunker.py          # 文本切块
│       ├── embedding_client.py # Embedding 调用
│       ├── vector_store.py     # Chroma 封装（新增 get_all 供 BM25 取语料）
│       ├── retriever.py        # 纯向量检索
│       ├── bm25_retriever.py   # BM25 关键词检索（2.0 新增）
│       ├── rrf.py              # RRF 融合（2.0 新增）
│       ├── hybrid_retriever.py # 向量 + BM25 混合检索（2.0 新增）
│       ├── query_rewriter.py   # Query Rewrite（2.0 新增）
│       ├── reranker.py         # qwen3-rerank 重排（2.0 新增）
│       └── rag_service.py      # 索引编排与问答流水线编排
├── data/{raw,processed,chroma}/
├── evaluation/                 # 评测问题、期望结果、报告
├── tests/                      # 单元测试与接口测试
├── scripts/ingest.py           # 离线入库脚本
├── .env.example
├── requirements.txt
└── README.md
```

## 快速开始

```bash
cd manufacturing-RAG-assistant-2.0
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# 编辑 .env，填入 DASHSCOPE_API_KEY 与 LLM_API_KEY
```

启动服务：

```bash
uvicorn app.main:app --reload --port 8000
```

打开 `http://127.0.0.1:8000/docs` 查看交互式文档。

## 接口

提供四个业务接口：文档上传、索引构建、问答（生成答案）、仅检索（`/rag/retrieve`，只返回证据片段，不生成答案）。所有接口均在 `http://127.0.0.1:8000/docs` 自动生成 OpenAPI 文档。

### 1. 上传 PDF

```bash
curl -X POST http://127.0.0.1:8000/documents/upload \
  -F "files=@data/raw/manuals/OP-001_数控立式加工中心_VMC-01_操作手册.pdf"
```

### 2. 解析、切块并入库

```bash
# 索引 data/raw 下全部 PDF
curl -X POST http://127.0.0.1:8000/documents/index \
  -H "Content-Type: application/json" -d '{}'

# 只索引指定文档，强制重建
curl -X POST http://127.0.0.1:8000/documents/index \
  -H "Content-Type: application/json" \
  -d '{"document_ids": ["OP-001_数控立式加工中心_VMC-01_操作手册"], "force": true}'

# 清空向量库后全量重建
curl -X POST http://127.0.0.1:8000/documents/index \
  -H "Content-Type: application/json" -d '{"reset": true}'
```

### 3. 提问（2.0 流水线）

```bash
curl -X POST http://127.0.0.1:8000/rag/query \
  -H "Content-Type: application/json" \
  -d '{"question": "VMC-01 加工中心主轴报警如何处理？", "top_k": 5, "model": "flash"}'
```

可用 `use_rewrite` / `use_rerank` 在单次请求里临时开关改写与重排：

```bash
curl -X POST http://127.0.0.1:8000/rag/query \
  -H "Content-Type: application/json" \
  -d '{"question": "...", "use_rewrite": false, "use_rerank": true}'
```

响应在 1.0 基础上新增改写与检索链路信息：

```json
{
  "answer": "根据资料 [1][2]，先……",
  "sources": [
    {
      "id": 1,
      "chunk_id": "OP-001_..._p3_c0",
      "document_id": "OP-001_...",
      "source": "OP-001_...pdf",
      "page": 3,
      "score": 0.0274,
      "snippet": "……",
      "retrieval": "hybrid+rerank",
      "vector_score": 0.8231,
      "bm25_score": 6.42,
      "rrf_score": 0.0274,
      "rerank_score": 0.9812
    }
  ],
  "model_alias": "flash",
  "model": "qwen3.8-flash",
  "top_k": 5,
  "latency_ms": 3120,
  "usage": {"prompt_tokens": 3521, "completion_tokens": 286, "total_tokens": 3807},
  "rewritten_query": "数控加工中心 VMC-01 主轴报警 处理步骤",
  "query_rewrite": {"original_query": "...", "rewritten_query": "...", "keywords": ["主轴报警", "VMC-01"], "applied": true, "error": ""},
  "retrieval_mode": "hybrid",
  "rerank": {"applied": true, "model": "qwen3-rerank", "error": ""}
}
```

`score` 在混合检索下为 RRF 融合分数（越大越靠前）；各来源同时保留 `vector_score / bm25_score / rrf_score / rerank_score`，便于排查检索链路。

### 4. 仅检索（不生成答案）

只做 Query Rewrite → 混合召回 → RRF 融合 → qwen3-rerank 重排，返回完整证据片段，不调用生成模型。适合前端自行组织答案、调试检索链路或做下游二次处理。

```bash
curl -X POST http://127.0.0.1:8000/rag/retrieve \
  -H "Content-Type: application/json" \
  -d '{"query": "VMC-01 主轴报警", "top_k": 5}'
```

与 `/rag/query` 的区别：
- 参数字段为 `query`（不是 `question`），无 `model` 字段（不生成答案）
- 响应里 `content` 是**完整片段**，不做 160 字截断；`snippet` 字段不返回
- 不调用文本模型生成答案；若 `use_rewrite` 为 true，仅会调用改写模型

响应示例：

```json
{
  "results": [
    {
      "id": 1,
      "chunk_id": "OP-001_..._p3_c0",
      "doc_id": "OP-001",
      "document_id": "OP-001_数控立式加工中心_VMC-01_操作手册",
      "source": "OP-001_数控立式加工中心_VMC-01_操作手册.pdf",
      "page": 3,
      "score": 0.0274,
      "content": "数控立式加工中心 VMC-01 主轴报警处理步骤：1. 检查主轴电机……",
      "retrieval": "hybrid+rerank",
      "vector_score": 0.8231,
      "bm25_score": 6.42,
      "rrf_score": 0.0274,
      "rerank_score": 0.9812
    }
  ],
  "top_k": 5,
  "latency_ms": 180,
  "rewritten_query": "数控加工中心 VMC-01 主轴报警 处理步骤",
  "query_rewrite": {"original_query": "...", "rewritten_query": "...", "keywords": ["主轴报警", "VMC-01"], "applied": true, "error": ""},
  "retrieval_mode": "hybrid",
  "rerank": {"applied": true, "model": "qwen3-rerank", "error": ""}
}
```

### 健康检查

```bash
curl http://127.0.0.1:8000/health
```

## 配置项

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `LLM_API_KEY` | 空 | 文本模型 / 改写模型 API Key |
| `LLM_BASE_URL` | DashScope 兼容地址 | 文本模型 Base URL |
| `LLM_MODELS` | `flash:qwen3.8-flash,strong:qwen3.8-max` | 别名:模型 ID |
| `LLM_DEFAULT_MODEL` | `flash` | 默认模型别名 |
| `DASHSCOPE_API_KEY` | 空 | Embedding / Rerank API Key |
| `EMBEDDING_MODEL` | `qwen3.7-text-embedding` | 向量模型 |
| `CHUNK_SIZE` | `600` | 切块字符数 |
| `CHUNK_OVERLAP` | `100` | 块间重叠字符数 |
| `TOP_K` | `5` | 最终返回片段数 |
| `MAX_TOP_K` | `20` | 单次请求上限 |
| `ENABLE_QUERY_REWRITE` | `true` | 是否启用 Query Rewrite |
| `QUERY_REWRITE_MODEL` | 空 | 改写模型别名，空则用默认模型 |
| `QUERY_REWRITE_FAIL_OPEN` | `true` | 改写失败是否回退原问题 |
| `ENABLE_HYBRID` | `true` | 是否启用向量 + BM25 混合检索 |
| `VECTOR_CANDIDATE_K` | `20` | 向量召回候选数 |
| `BM25_CANDIDATE_K` | `20` | BM25 召回候选数 |
| `RRF_K` | `60` | RRF 平滑常数 |
| `ENABLE_RERANK` | `true` | 是否启用 qwen3-rerank 重排 |
| `RERANK_API_KEY` | 空 | 重排 API Key，空则回退 `DASHSCOPE_API_KEY` |
| `RERANK_BASE_URL` | DashScope text-rerank 地址 | 重排接口地址 |
| `RERANK_MODEL` | `qwen3-rerank` | 重排模型 |
| `RERANK_FAIL_OPEN` | `true` | 重排失败是否保留融合顺序 |
| `COLLECTION_NAME` | `maintenance_knowledge` | Chroma 集合名 |
| `MAX_UPLOAD_MB` | `50` | 上传文件大小上限 |

## 离线入库

```bash
python scripts/ingest.py --dry-run   # 只解析切块
python scripts/ingest.py             # 全量入库
python scripts/ingest.py --reset     # 清空重建
```

BM25 索引在检索时按向量库语料惰性构建，入库后无需额外操作。

## 测试

```bash
pytest -q
```

全部使用离线假实现（临时 Chroma、假 Embedding/LLM/改写/重排），不消耗 API 额度：

- `test_document_loader.py`：PDF 解析、清洗、页眉页脚剔除
- `test_chunker.py`：切块长度、重叠、ID 唯一性
- `test_retriever.py`：向量 Top-K、分数换算、空库
- `test_query_rewriter.py`：改写解析、JSON 容错、失败回退
- `test_hybrid_retriever.py`：RRF 融合、向量 + BM25 合并、查询透传
- `test_reranker.py`：原生/兼容响应解析、HTTP 失败 fail-open、缺 Key 跳过
- `test_rag_api.py`：上传/索引/问答接口，以及「改写 → 混合检索 → 重排」全链路
- `test_rag_retrieve.py`：仅检索端点 `/rag/retrieve`，返回完整片段、不生成答案、空查询校验

## 设计说明

1. **来源可追溯**：每个 chunk 带 `document_id / source / page / chunk_index`；来源同时保留 `vector_score / bm25_score / rrf_score / rerank_score`，可还原每一级检索贡献。
2. **防幻觉**：提示词要求只依据参考资料；检索为空时不调用模型，直接返回兜底话术。
3. **逐级可降级（fail-open）**：改写失败回退原问题、重排失败保留 RRF 顺序、BM25 无命中时退化为纯向量，保证链路健壮。
4. **幂等入库**：chunk ID 为 `文档ID_p页码_c序号`，重复索引 upsert 覆盖；`force` 控制重新解析。
5. **成本控制**：粗排候选数（`VECTOR_CANDIDATE_K` / `BM25_CANDIDATE_K`）与最终 `TOP_K` 分离，重排只处理少量候选，兼顾精度与成本。

## 已知限制

- 只处理可抽取文本的 PDF，扫描件需要先 OCR。
- BM25 语料在进程内存中构建；文档量极大时需评估内存与重建成本。
- Chroma 为本地持久化，单机部署；多实例需改用 Chroma Server 或外部向量库。
- 切换 Embedding 模型后必须 `reset` 全量重建向量。
