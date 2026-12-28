import { useState, useCallback, useEffect } from 'react'
import { Send, Plus, Trash2, AlertCircle } from 'lucide-react'
import { api } from '../api'
import { Button, Spinner, EmptyState } from './ui'
import { ChatMessage, PendingApproval } from './ChatMessage'

export function Chat() {
  const [sessionId, setSessionId] = useState('default')
  const [question, setQuestion] = useState('')
  const [messages, setMessages] = useState([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const [pendingApproval, setPendingApproval] = useState(null)

  useEffect(() => {
    const saved = localStorage.getItem('mmf_session_id')
    if (saved) setSessionId(saved)
  }, [])

  const handleSend = useCallback(async () => {
    const q = question.trim()
    if (!q || loading) return

    const userMsg = { role: 'user', content: q, createdAt: new Date().toISOString() }
    setMessages((prev) => [...prev, userMsg])
    setQuestion('')
    setLoading(true)
    setError(null)
    setPendingApproval(null)
    localStorage.setItem('mmf_session_id', sessionId)

    try {
      const res = await api.runAgent({ sessionId, question: q })

      const assistantMsg = {
        role: 'assistant',
        content: res.answer || '(无回答)',
        model: res.model,
        intent: res.intent,
        mode: res.mode,
        status: res.status,
        citations: res.citations || [],
        summary: res.summary,
        stepsUsed: res.steps_used,
        verified: res.verified,
        createdAt: new Date().toISOString(),
      }
      setMessages((prev) => [...prev, assistantMsg])

      if (res.paused && res.approval) {
        setPendingApproval({ approval: res.approval, ticket: res.ticket || null })
      } else if (res.final_message) {
        setMessages((prev) => [
          ...prev,
          { role: 'assistant', content: res.final_message, model: res.model, createdAt: new Date().toISOString() },
        ])
      }
    } catch (err) {
      setError(err.message || '请求失败')
    } finally {
      setLoading(false)
    }
  }, [question, sessionId, loading])

  const handleDecideApproval = async (approved, reason) => {
    if (!pendingApproval) return
    setLoading(true)
    try {
      const { approval } = pendingApproval
      await api.decideApproval(approval.id, {
        approved,
        reason,
        approver: 'frontend-user',
        role: 'maintenance_approver',
      })
      setPendingApproval(null)
      setMessages((prev) => [
        ...prev,
        {
          role: 'assistant',
          content: `审批已${approved ? '通过' : '拒绝'}，任务已恢复执行。`,
          createdAt: new Date().toISOString(),
        },
      ])
    } catch (err) {
      setError(err.message || '审批决策失败')
    } finally {
      setLoading(false)
    }
  }

  const handleNewSession = () => {
    const newId = `session_${Date.now()}`
    setSessionId(newId)
    setMessages([])
    setPendingApproval(null)
    setError(null)
    localStorage.setItem('mmf_session_id', newId)
  }

  const handleClear = () => {
    setMessages([])
    setPendingApproval(null)
    setError(null)
  }

  return (
    <div className="flex h-full flex-col rounded-xl border border-slate-200 bg-white shadow-sm overflow-hidden">
      {/* 顶部栏 */}
      <div className="flex items-center gap-3 border-b border-slate-200 bg-white px-4 py-3">
        <div className="flex items-center gap-2 bg-blue-50 p-2 rounded-lg">
          <Send className="w-5 h-5 text-blue-600" />
        </div>
        <span className="text-sm font-semibold text-slate-700">维护智能体对话</span>
        <div className="flex-1" />
        <button
          onClick={handleNewSession}
          className="flex items-center gap-1 text-xs text-slate-500 hover:text-slate-800"
        >
          <Plus size={14} /> 新会话
        </button>
        <button
          onClick={handleClear}
          className="flex items-center gap-1 text-xs text-slate-500 hover:text-red-600"
        >
          <Trash2 size={14} /> 清空
        </button>
      </div>

      {/* 消息区域 */}
      <div className="flex-1 overflow-y-auto p-4 space-y-4 bg-slate-50/50 scrollbar-thin">
        {messages.length === 0 && !pendingApproval ? (
          <EmptyState
            icon={<Send size={32} className="text-slate-300" />}
            title="还没有对话"
            description="输入设备故障描述或维护问题，例如：'设备 A-01 电机过热，请建议检查步骤'"
          />
        ) : (
          messages.map((m, i) => <ChatMessage key={i} message={m} />)
        )}

        {pendingApproval && (
          <PendingApproval
            approval={pendingApproval.approval}
            ticket={pendingApproval.ticket}
            onDecide={handleDecideApproval}
          />
        )}
      </div>

      {/* 错误提示 */}
      {error && (
        <div className="mx-4 mb-2 flex items-center gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
          <AlertCircle size={16} /> {error}
        </div>
      )}

      {/* 输入区域 */}
      <div className="border-t border-slate-200 bg-white px-4 py-3">
        <div className="relative">
          <input
            className="w-full rounded-xl border border-slate-200 bg-slate-50 py-2.5 pl-10 pr-24 text-sm focus:border-transparent focus:outline-none focus:ring-2 focus:ring-blue-500 transition-colors"
            placeholder="描述设备故障或提出维护问题（例如：设备 A-01 温度异常）..."
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && !e.shiftKey && handleSend()}
            disabled={loading}
          />
          <div className="absolute left-3 top-3 text-slate-400">
            <Send size={18} />
          </div>
          <Button
            variant="primary"
            onClick={handleSend}
            disabled={loading || !question.trim()}
            className="absolute right-2 top-2"
          >
            {loading && <Spinner className="mr-1 h-4 w-4" />}
            发送
          </Button>
        </div>
        <p className="mt-1 text-[10px] text-slate-400">
          支持自然语言描述，智能体会自动判断是咨询问答还是需要创建工单并等待审批。
        </p>
      </div>
    </div>
  )
}
