import { useEffect, useRef } from 'react'
import { Sparkles } from 'lucide-react'
import { MessageBubble } from './MessageBubble'
import { Spinner } from '@/components/ui/spinner'
import type { ChatMessage } from '@/types/index'

export interface MessageListProps {
  messages: ChatMessage[]
  loading: boolean
}

const SUGGESTIONS = [
  'VMC-01 加工中心主轴报警如何处理？',
  '数控机床日常点检项目有哪些？',
  'OP-001 操作手册中的安全注意事项',
]

export function MessageList({ messages, loading }: MessageListProps) {
  const bottomRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, loading])

  if (messages.length === 0) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center px-6 py-16">
        <div className="w-14 h-14 rounded-2xl bg-brand-600/10 flex items-center justify-center mb-4">
          <Sparkles className="h-7 w-7 text-brand-600" />
        </div>
        <h2 className="text-xl font-semibold text-slate-900 mb-1">设备维修知识库 · 智能问答</h2>
        <p className="text-sm text-slate-500 mb-8 text-balance text-center max-w-md">
          基于 Query Rewrite → 混合召回 → RRF 融合 → Reranker 重排 → 大模型生成的进阶 RAG 链路
        </p>
        <div className="w-full max-w-xl grid gap-2">
          {SUGGESTIONS.map((q) => (
            <button
              key={q}
              onClick={() => window.dispatchEvent(new CustomEvent('chat-suggest', { detail: q }))}
              className="text-left text-sm text-slate-600 bg-white border border-slate-200 rounded-xl px-4 py-3 hover:border-brand-300 hover:bg-brand-50/40 transition-colors"
            >
              {q}
            </button>
          ))}
        </div>
      </div>
    )
  }

  return (
    <div className="flex-1 overflow-y-auto px-4 md:px-6 py-6 space-y-6 scrollbar-hide">
      {messages.map((m) => (
        <MessageBubble key={m.id} message={m} />
      ))}
      {loading && (
        <div className="flex gap-3">
          <div className="flex-shrink-0 h-8 w-8 rounded-full bg-slate-200 text-slate-600 flex items-center justify-center">
            <Spinner className="h-4 w-4" />
          </div>
          <div className="flex items-center gap-2 text-sm text-slate-400 px-4 py-3">
            <span className="animate-pulse">正在检索并生成答案…</span>
          </div>
        </div>
      )}
      <div ref={bottomRef} />
    </div>
  )
}
