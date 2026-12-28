import { Send, MessageSquareText, Info } from 'lucide-react'
import { Badge } from './ui'
import { formatTime } from '../lib/utils'

export function ChatMessage({ message }) {
  const isUser = message.role === 'user'

  if (isUser) {
    return (
      <div className="flex justify-end gap-2 animate-fade-up">
        <div className="max-w-[80%] rounded-xl bg-blue-600 px-4 py-3 text-white shadow-sm">
          <div className="text-xs text-blue-100 mb-1">{formatTime(message.createdAt)}</div>
          <div className="leading-relaxed">{message.content}</div>
        </div>
      </div>
    )
  }

  return (
    <div className="flex gap-3 animate-fade-up">
      <div className="shrink-0 w-8 h-8 rounded-full bg-slate-100 flex items-center justify-center text-slate-600">
        <MessageSquareText size={18} />
      </div>
      <div className="max-w-[85%] rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
        <div className="flex items-center justify-between gap-2 mb-1">
          <span className="text-xs font-medium text-slate-500">智能体助手</span>
          {message.model && (
            <Badge tone="blue">{'模型：' + message.model}</Badge>
          )}
        </div>
        <div className="leading-relaxed text-slate-800 whitespace-pre-line">{message.content}</div>
        {message.citations?.length > 0 && (
          <div className="mt-3 pt-2 border-t border-slate-100">
            <div className="text-[10px] uppercase tracking-wider text-slate-400 mb-1">引用来源</div>
            <div className="flex flex-wrap gap-1.5">
              {message.citations.map((c, i) => (
                <span key={i} className="text-[11px] bg-amber-50 px-2 py-0.5 rounded text-amber-800 border border-amber-100">
                  {c.doc_id}
                </span>
              ))}
            </div>
          </div>
        )}
        {message.summary?.conclusion && (
          <div className="mt-3 pt-2 border-t border-slate-50 bg-amber-50 rounded-lg p-2">
            <div className="flex items-center gap-1 text-[11px] text-amber-700 mb-1">
              <Info size={12} />
              <span>摘要：{message.summary.conclusion}</span>
            </div>
          </div>
        )}
        <div className="mt-3 flex items-center gap-2 text-[10px] text-slate-400">
          <span>{formatTime(message.createdAt)}</span>
          {message.stepsUsed !== undefined && (
            <>
              <span className="mx-1">|</span>
              <span>{String(message.stepsUsed) + ' 步'}</span>
            </>
          )}
          {message.verified !== undefined && (
            <>
              <span className="mx-1">|</span>
              <span className={message.verified ? 'text-emerald-600' : 'text-slate-400'}>
                {message.verified ? '已验证' : '未验证'}
              </span>
            </>
          )}
        </div>
      </div>
    </div>
  )
}

export function PendingApproval({ approval, ticket, onDecide }) {
  return (
    <div className="rounded-xl border-2 border-amber-200 bg-amber-50 p-4 animate-fade-up">
      <div className="flex items-start gap-3 mb-3">
        <div className="w-8 h-8 rounded-full bg-amber-600 flex items-center justify-center text-white flex-shrink-0">
          <Send size={18} />
        </div>
        <div className="flex-1">
          <div className="font-semibold text-slate-800">待审批工单</div>
          <div className="text-sm text-amber-700">
            智能体已暂停，需要人工审批后才能继续执行。
          </div>
        </div>
      </div>

      {ticket && (
        <div className="space-y-2 mb-4">
          <div className="text-[10px] uppercase tracking-wider text-slate-400">工单信息</div>
          <div className="grid grid-cols-2 gap-2 text-sm">
            <div className="bg-white/50 rounded p-1.5 border border-slate-200">
              <div className="text-[10px] text-slate-400">设备 ID</div>
              <div className="font-medium">{ticket.equipment_id || '-'}</div>
            </div>
            <div className="bg-white/50 rounded p-1.5 border border-slate-200">
              <div className="text-[10px] text-slate-400">故障码</div>
              <div className="font-medium">{ticket.fault_code || '-'}</div>
            </div>
            <div className="bg-white/50 rounded p-1.5 border border-slate-200">
              <div className="text-[10px] text-slate-400">标题</div>
              <div className="font-medium line-clamp-1">{ticket.title || '-'}</div>
            </div>
            <div className="bg-white/50 rounded p-1.5 border border-slate-200">
              <div className="text-[10px] text-slate-400">优先级</div>
              <div className="font-medium">{ticket.priority || '-'}</div>
            </div>
          </div>
          {ticket.description && (
            <div className="mt-2 p-1.5 bg-white rounded border border-slate-200">
              <div className="text-[10px] text-slate-400 mb-1">描述</div>
              <div className="text-sm text-slate-700 line-clamp-2">{ticket.description}</div>
            </div>
          )}
        </div>
      )}

      <div className="text-[10px] uppercase tracking-wider text-slate-400 mb-2">审批决策</div>
      <div className="flex gap-2">
        <button
          onClick={() => onDecide(true, '同意执行')}
          className="flex-1 bg-emerald-600 text-white px-3 py-2 rounded-lg text-sm font-medium hover:bg-emerald-700 disabled:opacity-50 disabled:cursor-not-allowed"
        >
          批准
        </button>
        <button
          onClick={() => onDecide(false, '拒绝执行')}
          className="flex-1 bg-red-600 text-white px-3 py-2 rounded-lg text-sm font-medium hover:bg-red-700 disabled:opacity-50 disabled:cursor-not-allowed"
        >
          拒绝
        </button>
      </div>
    </div>
  )
}
