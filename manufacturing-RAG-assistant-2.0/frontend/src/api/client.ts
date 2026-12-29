import axios, { type AxiosError, type AxiosInstance } from 'axios'
import type {
  HealthResponse,
  IndexRequest,
  IndexResponse,
  QueryRequest,
  QueryResponse,
  RetrieveRequest,
  RetrieveResponse,
  UploadResponse,
} from '@/types/index'

/** 后端服务地址（Vite dev 会代理到 http://127.0.0.1:8000） */
const API_BASE = import.meta.env.VITE_API_BASE_URL ?? '/api'

export const api: AxiosInstance = axios.create({
  baseURL: API_BASE,
  headers: {
    'Content-Type': 'application/json',
    Accept: 'application/json',
  },
  timeout: 120_000,
})

// 请求拦截：可在此统一注入 Auth token
api.interceptors.request.use((config) => config)

// 响应拦截：统一处理错误并抛出带语义信息的 Error
api.interceptors.response.use(
  (res) => res,
  (error: AxiosError) => {
    const { response } = error
    let message = error.message
    if (response) {
      const data: any = response.data
      message = data?.detail ?? data?.message ?? `HTTP ${response.status}`
    }
    const err: Error & { status?: number; data?: any } = new Error(message)
    err.status = response?.status
    err.data = response?.data
    return Promise.reject(err)
  }
)

export interface PaginationParams {
  top_k?: number | null
  use_rewrite?: boolean | null
  use_rerank?: boolean | null
}

/** 健康检查 */
export async function health(): Promise<HealthResponse> {
  const { data } = await api.get<HealthResponse>('/health')
  return data
}

/** 上传 PDF 文件 */
export async function uploadDocuments(files: FileList | File[]): Promise<UploadResponse> {
  const fileArray = Array.from(files)
  const formData = new FormData()
  for (const file of fileArray) {
    formData.append('files', file)
  }
  const { data } = await api.post<UploadResponse>('/documents/upload', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
  return data
}

/** 索引 / 重建向量库 */
export async function indexDocuments(payload: IndexRequest = {}): Promise<IndexResponse> {
  const { data } = await api.post<IndexResponse>('/documents/index', payload)
  return data
}

/** 问答（RAG 生成） */
export async function ragQuery(
  payload: QueryRequest,
  config?: { signal?: AbortSignal }
): Promise<QueryResponse> {
  const { data } = await api.post<QueryResponse>('/rag/query', payload, config)
  return data
}

/** 仅检索（不生成答案） */
export async function ragRetrieve(
  payload: RetrieveRequest,
  config?: { signal?: AbortSignal }
): Promise<RetrieveResponse> {
  const { data } = await api.post<RetrieveResponse>('/rag/retrieve', payload, config)
  return data
}
