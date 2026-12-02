# Manufacturing RAG Assistant

制造企业设备维修知识库 RAG 问答服务：上传 PDF → 解析清洗 → 切块 → Embedding → 写入 Chroma → 提问检索 Top-K → 大模型基于资料回答并返回来源。

## 功能

- PDF 解析：PyMuPDF 逐页抽取文本，保留文件、页码、文档 ID 元数据
- 数据清洗：去控制字符、页眉页脚、页码，规整空白与段落
- 文本切块：`RecursiveCharacterTextSplitter`，按中文标点递归切分，块间保留重叠
- Embedding：OpenAI 兼容接口（默认 `qwen3.7-text-embedding`），批量向量化
- 向量库：Chroma 持久化，余弦距离
- 检索：问题向量化后 Top-K 相似度检索，输出相关度分数
- 问答：带来源编号的 Prompt，严格限制模型只依据参考资料回答
- 接口：上传、索引、问答三个 FastAPI 端点，自带 OpenAPI 文档

## 目录结构

```
.
├── app/
│   ├── main.py                 # FastAPI 入口与三个接口
│   ├── config.py               # 环境变量配置
│   ├── schemas.py              # 请求 / 响应模型
│   ├── prompts.py              # RAG 提示词
│   └── services/
│       ├── document_loader.py  # PDF 解析
│       ├── document_cleaner.py # 文本清洗
│       ├── chunker.py          # 文本切块
│       ├── embedding_client.py # Embedding 调用
│       ├── vector_store.py     # Chroma 封装
│       ├── retriever.py        # Top-K 检索
│       └── rag_service.py      # 索引编排与问答编排
├── data/
│   ├── raw/                    # 原始 PDF（含 uploads/ 上传文件）
│   ├── processed/              # 清洗后的页面与切块 JSON
│   └── chroma/                 # Chroma 持久化目录
├── evaluation/                 # 评测问题、期望结果、报告
├── tests/                      # 单元测试与接口测试
├── scripts/ingest.py           # 离线入库脚本
├── .env.example
├── requirements.txt
└── README.md
```

## 快速开始

```bash
# 在项目根目录（manufacturing_RAG_assistant_1.0/）执行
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

### 1. 上传 PDF

```bash
curl -X POST http://127.0.0.1:8000/documents/upload \
  -F "files=@data/raw/manuals/OP-001_数控立式加工中心_VMC-01_操作手册.pdf"
```

响应：

```json
{
  "message": "上传成功",
  "documents": [
    {
      "document_id": "OP-001_数控立式加工中心_VMC-01_操作手册",
      "filename": "OP-001_数控立式加工中心_VMC-01_操作手册.pdf",
      "size_bytes": 175997,
      "stored_path": "data/raw/uploads/OP-001_数控立式加工中心_VMC-01_操作手册.pdf"
    }
  ]
}
```

文件保存在 `data/raw/uploads/`，同名文件会自动追加时间戳。仅接受 `.pdf`，大小上限由 `MAX_UPLOAD_MB` 控制。

### 2. 解析、切块并入库

```bash
# 索引 data/raw 下全部 PDF
curl -X POST http://127.0.0.1:8000/documents/index \
  -H "Content-Type: application/json" \
  -d '{}'

# 只索引指定文档，强制重建
curl -X POST http://127.0.0.1:8000/documents/index \
  -H "Content-Type: application/json" \
  -d '{"document_ids": ["OP-001_数控立式加工中心_VMC-01_操作手册"], "force": true}'

# 清空向量库后全量重建
curl -X POST http://127.0.0.1:8000/documents/index \
  -H "Content-Type: application/json" \
  -d '{"reset": true}'
```

响应包含文档数、页面数、切块数、实际写入数、耗时与集合总量：

```json
{
  "documents": [
    {"document_id": "OP-001_...", "pages": 12, "chunks": 34, "indexed_chunks": 34, "skipped": false}
  ],
  "document_count": 1,
  "page_count": 12,
  "chunk_count": 34,
  "indexed_chunk_count": 34,
  "skipped_documents": [],
  "errors": [],
  "reset": false,
  "duration_ms": 5321,
  "collection_count": 34
}
```

已入库的文档默认跳过；`force=true` 会重新解析并覆盖同 ID 的向量。

### 3. 提问

```bash
curl -X POST http://127.0.0.1:8000/rag/query \
  -H "Content-Type: application/json" \
  -d '{"question": "VMC-01 加工中心主轴报警如何处理？", "top_k": 5, "model": "flash"}'
```

响应：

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
      "score": 0.8231,
      "snippet": "……"
    }
  ],
  "model_alias": "flash",
  "model": "qwen3.8-flash",
  "top_k": 5,
  "latency_ms": 2890,
  "usage": {"prompt_tokens": 3521, "completion_tokens": 286, "total_tokens": 3807}
}
```

`score = 1 - cosine_distance`，范围 0~1，越大越相关。知识库为空或全部低于 `MIN_SCORE` 时直接返回“知识库中没有找到相关资料”，不会调用大模型。

### 健康检查

```bash
curl http://127.0.0.1:8000/health
```

## 配置项

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `LLM_API_KEY` | 空 | 文本模型 API Key |
| `LLM_BASE_URL` | DashScope 兼容地址 | 文本模型 Base URL |
| `LLM_MODELS` | `flash:qwen3.8-flash,strong:qwen3.8-max` | 别名:模型 ID |
| `LLM_DEFAULT_MODEL` | `flash` | 默认模型别名 |
| `LLM_TEMPERATURE` | `0.3` | 生成温度 |
| `LLM_MAX_TOKENS` | `1500` | 回答长度上限 |
| `DASHSCOPE_API_KEY` | 空 | Embedding API Key |
| `EMBEDDING_MODEL` | `qwen3.7-text-embedding` | 向量模型 |
| `EMBEDDING_BATCH_SIZE` | `10` | 单次向量化条数 |
| `CHUNK_SIZE` | `600` | 切块字符数 |
| `CHUNK_OVERLAP` | `100` | 块间重叠字符数 |
| `TOP_K` | `5` | 默认检索数量 |
| `MAX_TOP_K` | `20` | 单次请求上限 |
| `MIN_SCORE` | `0.0` | 低于该分数的片段丢弃 |
| `COLLECTION_NAME` | `maintenance_knowledge` | Chroma 集合名 |
| `MAX_UPLOAD_MB` | `50` | 上传文件大小上限 |

## 离线入库

```bash
# 预览解析与切块结果，不调用向量模型
python scripts/ingest.py --dry-run

# 全量入库（跳过已存在文档）
python scripts/ingest.py

# 指定目录并强制重建
python scripts/ingest.py --path data/raw/manuals --force
```

清洗后的页面与切块会写入 `data/processed/<document_id>.json`，方便检查解析质量。

## 测试

```bash
pytest -q
```

测试全部使用离线假实现（临时 Chroma、假 Embedding、假 LLM），不会消耗 API 额度。

- `test_document_loader.py`：PDF 解析、空页跳过、文本清洗、页眉页脚剔除
- `test_chunker.py`：切块长度、重叠、ID 唯一性、元数据保留
- `test_retriever.py`：Top-K 排序、分数换算、空库处理
- `test_rag_api.py`：上传、索引、问答接口及无资料兜底

## 评测

`evaluation/` 下提供问题集、期望结果与报告模板：

```bash
# 启动服务并完成入库后，用 questions.jsonl 逐条请求 /rag/query
# 按 report.md 中的指标填写 Recall@K、来源命中率、答案要点命中率与平均延迟
```

## 设计说明

1. **来源可追溯**：每个 chunk 都带 `document_id / source / page / chunk_index`，回答中的 `[1]` 可直接对应 `sources`。
2. **防幻觉**：提示词要求只依据参考资料；检索为空时不调用模型，直接返回兜底话术。
3. **幂等入库**：chunk ID 为 `文档ID_p页码_c序号`，重复索引使用 upsert 覆盖；`force` 控制是否重新解析。
4. **解析质量可查**：清洗后的页面和切块落盘到 `data/processed/`，便于定位 PDF 抽取问题。
5. **成本控制**：切块 600 字符、Top-K 5，单次问答通常约 3k~5k prompt tokens；可用 `TOP_K`、`CHUNK_SIZE` 调整。

## 已知限制

- 只处理可抽取文本的 PDF，扫描件需要先走 OCR。
- 检索是纯向量相似度，未做关键词混合检索与重排（可后续扩展 BM25 + RRF / rerank）。
- Chroma 为本地持久化，单机部署；多实例部署需要改用 Chroma Server 或外部向量库。
- 嵌入维度由向量模型决定，切换模型后必须 `reset` 全量重建。
