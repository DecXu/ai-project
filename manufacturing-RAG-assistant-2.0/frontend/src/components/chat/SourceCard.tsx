import { Badge } from '@/components/ui/badge'
import { formatLatency, formatTokens, splitCitations } from '@/lib/utils'
import { BookOpen, FileText, Timer } from 'lucide-react'
import type { SourceItem, TokenUsage } from '@/types/index'

export interface SourceCardProps {
  source: SourceItem
}

export function SourceCard({ source }: SourceCardProps) {
  const pageLabel = source.page == null ? '未知页码' : `第 ${source.page} 页`

  return (
    <div className="flex gap-3 p-3 rounded-lg border border-slate-100 bg-slate-50/50">
      <div className="flex-shrink-0 h-8 w-8 rounded-full bg-brand-100 flex items-center justify-center text-brand-700 text-sm font-medium">
        {source.id}
      </div>
      <div className="flex-1 min-w-0">
        <div className="flex flex-wrap items-center gap-1.5 mb-1">
          <FileText className="h-3 w-3 text-slate-400" />
          <span className="text-xs text-slate-500 truncate max-w-[14rem]">{source.source}</span>
          <Badge variant="secondary">{pageLabel}</Badge>
          <Badge variant={source.retrieval === 'hybrid+rerank' ? 'success' : 'outline'} size="sm">
            {source.retrieval}
          </Badge>
          <Badge variant="ghost">相似度 {source.score.toFixed(4)}</Badge>
        </div>
        <p className="text-xs text-slate-600 leading-relaxed">{source.snippet}</p>
        {source.vector_score != null || source.bm25_score != null || source.rrf_score != null || source.rerank_score != null ? (
          <div className="mt-2 flex flex-wrap items-center gap-3 text-[10px] text-slate-500">
            {source.vector_score != null && (
              <span className="flex items-center gap-1">
                <span className="text-blue-500">v:{source.vector_score.toFixed(3)}</span>
              </span>
            )}
            {source.bm25_score != null && (
              <span className="flex items-center gap-1">
                <span className="text-amber-500">bm25:{source.bm25_score.toFixed(2)}</span>
              </span>
            )}
            {source.rrf_score != null && (
              <span className="flex items-center gap-1">
                <span className="text-emerald-500">rrf:{source.rrf_score.toFixed(4)}</span>
              </span>
            )}
            {source.rerank_score != null && (
              <span className="flex items-center gap-1">
                <span className="text-purple-500">rerank:{source.rerank_score.toFixed(3)}</span>
              </span>
            )}
          </div>
        ) : null}
      </div>
    </div>
  )
}

export interface CitationAnswerProps {
  answer: string
  sources: SourceItem[]
}

/** 将 answer 里的 [1][2] 引用渲染为可点击高亮，并把来源列表展开 */
export function CitationAnswer({ answer, sources }: CitationAnswerProps) {
  return (
    <div className="space-y-2">
      <div className="prose prose-sm max-w-none text-slate-800">
        {splitCitations(answer).map((part, i) => {
          if (part.type === 'cite') {
            const src = sources.find((s) => s.id === part.index)
            return (
              <button
                key={`cite-${i}`}
                onClick={() => {
                  if (src) {
                    // 滚动到对应来源：由外部通过 ref 控制，这里仅提供视觉标记
                    window.dispatchEvent(new CustomEvent('jump-to-source', { detail: { id: src.id } }))
                  }
                }}
                className="inline-block rounded px-1.5 py-0.5 bg-brand-100 text-brand-700 font-medium cursor-pointer hover:bg-brand-200 transition-colors"
              >
                [{part.index}]
              </button>
            )
          }
          return <span key={part.value}>{part.value}</span>
        })}
      </div>
      <div className="border-t border-slate-200 pt-3">
        <div className="flex items-center gap-2 mb-2 text-xs font-semibold text-slate-500 uppercase tracking-wider">
          <BookOpen className="h-3.5 w-3.5" /> 来源文献
        </div>
        <div className="grid gap-2">
          {sources.map((src) => (
            <SourceCard key={src.id} source={src} />
          ))}
        </div>
      </div>
    </div>
  )
}

export interface AssistantMetaProps {
  model?: string | null
  latency_ms?: number | null
  rewritten_query?: string | null
  usage?: TokenUsage | null
}

export function AssistantMeta({ model, latency_ms, rewritten_query, usage }: AssistantMetaProps) {
  const chips = [
    model && <Badge key="model" variant="outline" size="sm">{model}</Badge>,
    latency_ms != null && <Badge key="latency" variant="ghost" size="sm">{formatLatency(latency_ms)}</Badge>,
    usage && (
      <Badge key="tokens" variant="ghost" size="sm">{formatTokens(usage.total_tokens)} tokens</Badge>
    ),
    rewritten_query && (
      <Badge key="rewrite" variant="secondary" size="sm" title={rewritten_query}>
        改写：{rewritten_query.length > 20 ? rewritten_query.slice(0, 20) + '…' : rewritten_query}
      </Badge>
    ),
  ].filter(Boolean)

  return (
    <div className="flex flex-wrap items-center gap-2 text-[10px] text-slate-400">
      <Timer className="h-3 w-3 mr-0.5" />
      {chips}
    </div>
  )
}
