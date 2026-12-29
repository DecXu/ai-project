import { useState, useCallback, useRef } from 'react'
import { uid } from '@/lib/utils'
import { ragQuery } from '@/api/client'
import type { QueryRequest, QueryResponse, ChatMessage, SourceItem, TokenUsage } from '@/types/index'

export function useChat() {
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const abortController = useRef<AbortController | null>(null)

  const clear = useCallback(() => {
    setMessages([])
    setError(null)
  }, [])

  const send = useCallback(
    async (question: string, opts: Partial<QueryRequest> = {}) => {
      if (!question.trim()) return

      const userMsg: ChatMessage = {
        id: uid('msg'),
        role: 'user',
        content: question,
        createdAt: Date.now(),
      }

      setError(null)
      setMessages((prev) => [...prev, userMsg])

      const payload: QueryRequest = {
        question,
        top_k: opts.top_k,
        model: opts.model ?? null,
        use_rewrite: opts.use_rewrite,
        use_rerank: opts.use_rerank,
      }

      setLoading(true)
      abortController.current?.abort()
      const ctrl = new AbortController()
      abortController.current = ctrl

      try {
        const res: QueryResponse = await ragQuery(payload, { signal: ctrl.signal })

        const assistantMsg: ChatMessage = {
          id: uid('msg'),
          role: 'assistant',
          content: res.answer,
          createdAt: Date.now(),
          sources: res.sources,
          meta: {
            model: res.model,
            latency_ms: res.latency_ms,
            rewritten_query: res.rewritten_query,
            usage: res.usage,
          },
        }

        setMessages((prev) => [...prev, assistantMsg])
      } catch (err: any) {
        if (err?.name === 'CanceledError' || err?.message === 'canceled') return
        const msg = err?.message ?? '问答失败，请检查后端服务是否已启动'
        setError(msg)
        setMessages((prev) => [...prev, { id: uid('msg'), role: 'assistant', content: msg, createdAt: Date.now() }])
      } finally {
        if (!ctrl.signal.aborted) setLoading(false)
      }
    },
    []
  )

  return { messages, loading, error, send, clear }
}

export type { ChatMessage, SourceItem, TokenUsage, QueryRequest }
