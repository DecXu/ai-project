import { useState, useCallback } from 'react'
import { Send, Paperclip, MoreHorizontal } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Switch } from '@/components/ui/switch'
import { cn } from '@/lib/utils'
import type { QueryRequest } from '@/types/index'

export interface ChatInputProps {
  loading: boolean
  defaults: {
    model?: string | null
    top_k?: number | null
    use_rewrite?: boolean | null
    use_rerank?: boolean | null
  }
  onSend: (question: string, opts: QueryRequest) => void
}

export function ChatInput({ loading, defaults, onSend }: ChatInputProps) {
  const [text, setText] = useState('')
  const [showOptions, setShowOptions] = useState(false)
  const [top_k, setTop_k] = useState<number | undefined>(defaults.top_k ?? undefined)
  const [model, setModel] = useState<string | null>(defaults.model ?? null)
  const [use_rewrite, setUseRewrite] = useState<boolean>(defaults.use_rewrite ?? false)
  const [use_rerank, setUseRerank] = useState<boolean>(defaults.use_rerank ?? false)

  const handleSend = useCallback(() => {
    if (!text.trim() || loading) return
    onSend(text, {
      question: text,
      top_k: top_k ?? undefined,
      model: model ?? undefined,
      use_rewrite,
      use_rerank,
    })
    setText('')
  }, [text, loading, onSend, top_k, model, use_rewrite, use_rerank])

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      handleSend()
    }
  }

  return (
    <div className="flex flex-col gap-3 border-t border-slate-200 bg-white pt-4 pb-6 shadow-sm">
      <div className="flex items-end gap-2">
        <div className="flex-1 relative">
          <textarea
            className="w-full resize-none min-h-[48px] max-h-[120px] rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm shadow-sm focus:outline-none focus:ring-2 focus:ring-brand-500 disabled:opacity-50 disabled:cursor-not-allowed placeholder:text-slate-400"
            placeholder="输入关于设备维修的问题（回车发送，Shift+回车换行）…"
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={handleKeyDown}
            disabled={loading}
          />
          <div className="absolute bottom-1.5 right-2.5 text-[10px] text-slate-400 pointer-events-none">
            {text.length}
          </div>
        </div>

        <Button
          onClick={handleSend}
          disabled={loading || !text.trim()}
          size="lg"
          className="flex-shrink-0"
        >
          {loading ? (
            <span className="flex items-center gap-1">
              发送中 <span className="animate-pulse">·</span>
            </span>
          ) : (
            <Send className="h-4 w-4" />
          )}
        </Button>

        <Button
          variant="outline"
          size="icon"
          onClick={() => setShowOptions(!showOptions)}
          aria-label="高级选项"
          className={cn(!loading && 'hover:bg-brand-50')}
        >
          {showOptions ? <MoreHorizontal className="h-4 w-4 rotate-90" /> : <MoreHorizontal className="h-4 w-4" />}
        </Button>

        <Button variant="outline" size="icon" aria-label="上传附件">
          <Paperclip className="h-4 w-4" />
        </Button>
      </div>

      {showOptions && (
        <div className="border border-slate-100 rounded-xl bg-slate-50/50 p-3 gap-3 text-xs">
          <div className="flex items-center justify-between gap-3">
            <span className="text-slate-600">模型别名</span>
            <Input
              value={model ?? ''}
              onChange={(e) => setModel(e.target.value || null)}
              placeholder="如 flash"
              disabled={loading}
            />
          </div>
          <div className="flex items-center justify-between gap-3">
            <span className="text-slate-600">返回片数 (top_k)</span>
            <Input
              type="number"
              min={1}
              max={20}
              value={top_k == null ? '' : String(top_k)}
              onChange={(e) => setTop_k(e.target.value ? Number(e.target.value) : undefined)}
              className="w-20"
              disabled={loading}
            />
          </div>
          <div className="flex items-center gap-2 border-t border-slate-200 pt-2">
            <Switch checked={use_rewrite} onCheckedChange={setUseRewrite} disabled={loading} id="use-rewrite" label="开启 Query Rewrite" />
            <Badge variant="outline" size="sm" title="口语化问题自动改写，提升检索命中率">改写</Badge>
          </div>
          <div className="flex items-center gap-2">
            <Switch checked={use_rerank} onCheckedChange={setUseRerank} disabled={loading} id="use-rerank" label="开启 Reranker 重排" />
            <Badge variant="outline" size="sm" title="qwen3-rerank 云端精排，更准确但略慢">重排</Badge>
          </div>
        </div>
      )}

      <div className="flex items-center gap-1 px-1 text-[10px] text-slate-400">
        <span>链路：Query Rewrite → 混合召回 → RRF → Reranker → 生成</span>
      </div>
    </div>
  )
}
