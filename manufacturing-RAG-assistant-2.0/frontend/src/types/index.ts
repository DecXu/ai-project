export interface UploadedDocument {
  document_id: string
  filename: string
  size_bytes: number
  stored_path: string
}

export interface UploadResponse {
  message: string
  documents: UploadedDocument[]
}

export interface IndexRequest {
  document_ids?: string[]
  force?: boolean
  reset?: boolean
}

export interface DocumentIndexResult {
  document_id: string
  pages: number
  chunks: number
  indexed_chunks: number
  skipped: boolean
}

export interface IndexResponse {
  documents: DocumentIndexResult[]
  document_count: number
  page_count: number
  chunk_count: number
  indexed_chunk_count: number
  skipped_documents: string[]
  errors: string[]
  reset: boolean
  duration_ms: number
  collection_count: number
}

export interface TokenUsage {
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
}

export interface SourceItem {
  id: number
  chunk_id: string
  document_id: string
  source: string
  page: number | null
  score: number
  snippet: string
  retrieval: string
  vector_score?: number | null
  bm25_score?: number | null
  rrf_score?: number | null
  rerank_score?: number | null
}

export interface QueryRewriteInfo {
  original_query: string
  rewritten_query: string
  keywords: string[]
  applied: boolean
  error: string
}

export interface RerankInfo {
  applied: boolean
  model: string
  error: string
}

export interface QueryRequest {
  question: string
  top_k?: number
  model?: string | null
  use_rewrite?: boolean | null
  use_rerank?: boolean | null
}

export interface QueryResponse {
  answer: string
  sources: SourceItem[]
  model_alias: string
  model: string
  top_k: number
  latency_ms: number
  usage: TokenUsage
  rewritten_query: string
  query_rewrite: QueryRewriteInfo
  retrieval_mode: string
  rerank: RerankInfo
}

export interface RetrieveItem {
  id: number
  chunk_id: string
  doc_id: string
  document_id: string
  source: string
  page: number | null
  score: number
  content: string
  retrieval: string
  vector_score?: number | null
  bm25_score?: number | null
  rrf_score?: number | null
  rerank_score?: number | null
}

export interface RetrieveRequest {
  query: string
  top_k?: number
  use_rewrite?: boolean | null
  use_rerank?: boolean | null
}

export interface RetrieveResponse {
  results: RetrieveItem[]
  top_k: number
  latency_ms: number
  rewritten_query: string
  query_rewrite: QueryRewriteInfo
  retrieval_mode: string
  rerank: RerankInfo
}

export interface HealthResponse {
  status: string
  app: string
  version: string
  collection_count: number
  embedding_model: string
  default_model: string
}

/** 聊天消息（前端本地表现，不直接对应后端类型） */
export interface ChatMessage {
  id: string
  role: 'user' | 'assistant' | 'system'
  content: string
  createdAt: number
  /** 仅助手消息携带检索来源 */
  sources?: SourceItem[]
  meta?: {
    model?: string
    latency_ms?: number
    rewritten_query?: string
    usage?: TokenUsage
  }
}

/** 文件上传状态 */
export interface FileItem {
  file: File
  status: 'pending' | 'uploading' | 'done' | 'error'
  progress: number
  error?: string
}
