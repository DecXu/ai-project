import { useState, useEffect } from 'react'
import { ClipboardList, RefreshCw } from 'lucide-react'
import { api } from '../api'
import { Card, Button, Badge, EmptyState, Spinner, statusTone, statusLabel } from './ui'
import { formatTime } from '../lib/utils'

export function TaskList({ onSelect }) {
  const [tasks, setTasks] = useState([])
  const [loading, setLoading] = useState(true)
  const [statusFilter, setStatusFilter] = useState('')

  useEffect(() => {
    loadTasks()
  }, [statusFilter])

  async function loadTasks() {
    setLoading(true)
    try {
      const res = await api.listTasks({ status: statusFilter || undefined, limit: 50 })
      setTasks(res.tasks || [])
    } catch (_) {
      setTasks([])
    } finally {
      setLoading(false)
    }
  }

  return (
    <Card className="p-4">
      <div className="flex items-center justify-between mb-4">
        <div className="flex items-center gap-2">
          <ClipboardList size={18} className="text-slate-500" />
          <span className="text-sm font-semibold text-slate-700">任务历史</span>
        </div>
        <div className="flex items-center gap-1">
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="text-xs rounded-lg border border-slate-200 px-2 py-1 bg-white text-slate-600"
          >
            <option value="">全部状态</option>
            <option value="completed">已完成</option>
            <option value="paused">已暂停</option>
            <option value="rejected">已拒绝</option>
          </select>
          <Button variant="ghost" size="sm" onClick={loadTasks}>
            <RefreshCw size={14} />
          </Button>
        </div>
      </div>

      {loading ? (
        <div className="flex items-center justify-center py-10"><Spinner /></div>
      ) : tasks.length === 0 ? (
        <EmptyState
          icon={<ClipboardList size={32} className="text-slate-300" />}
          title="暂无任务记录"
          description="发起咨询或工单审批后，任务会显示在这里"
        />
      ) : (
        <div className="divide-y divide-slate-100">
          {tasks.map((t) => (
            <div
              key={t.thread_id}
              onClick={() => onSelect?.(t)}
              className="p-3 hover:bg-slate-50 rounded-lg cursor-pointer transition-colors"
            >
              <div className="flex items-center justify-between gap-2 mb-1">
                <span className="text-sm font-medium text-slate-800 truncate max-w-[70%]">
                  {t.title || t.question || t.thread_id}
                </span>
                <Badge tone={statusTone(t.status)}>{statusLabel(t.status)}</Badge>
              </div>
              <div className="flex items-center gap-2 text-xs text-slate-400">
                <span className="font-mono">{t.thread_id?.slice(0, 8)}</span>
                <span className="mx-1">|</span>
                <span>{t.kind || 'ticket_approval'}</span>
                <span className="mx-1">|</span>
                <span>{formatTime(t.created_at)}</span>
              </div>
            </div>
          ))}
        </div>
      )}
    </Card>
  )
}

export function TaskDetail({ threadId, kind, onBack }) {
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  useEffect(() => {
    loadDetail()
  }, [threadId])

  async function loadDetail() {
    setLoading(true)
    setError(null)
    try {
      const res = await api.getTask(threadId, kind)
      setData(res)
    } catch (err) {
      setError(err.message || '加载失败')
    } finally {
      setLoading(false)
    }
  }

  if (loading) return <div className="flex items-center justify-center py-10"><Spinner /></div>
  if (error) return <div className="flex items-center justify-center py-10 text-red-600">{error}</div>
  if (!data) return null

  return (
    <Card className="p-6">
      <div className="flex items-center justify-between mb-6">
        <div>
          <h2 className="text-lg font-semibold text-slate-800">任务详情</h2>
          <p className="text-sm text-slate-500 font-mono">{threadId}</p>
        </div>
        <Button variant="ghost" size="sm" onClick={onBack}>
          <ClipboardList size={16} className="mr-1" /> 返回列表
        </Button>
      </div>

      {data.task && (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mb-6">
          <div className="bg-slate-50 rounded-lg p-4 border border-slate-100">
            <div className="text-[10px] uppercase tracking-wider text-slate-400 mb-2">状态</div>
            <Badge tone={statusTone(data.task.status)}>{statusLabel(data.task.status)}</Badge>
          </div>
          <div className="bg-slate-50 rounded-lg p-4 border border-slate-100">
            <div className="text-[10px] uppercase tracking-wider text-slate-400 mb-2">类型</div>
            <div className="text-sm font-medium">{data.task.kind || kind}</div>
          </div>
          <div className="bg-slate-50 rounded-lg p-4 border border-slate-100">
            <div className="text-[10px] uppercase tracking-wider text-slate-400 mb-2">创建时间</div>
            <div className="text-sm">{formatTime(data.task.created_at)}</div>
          </div>
        </div>
      )}

      {data.snapshot && (
        <div>
          <div className="text-[10px] uppercase tracking-wider text-slate-400 mb-2">执行现场快照</div>
          <div className="bg-slate-900 rounded-lg p-4 overflow-x-auto">
            <pre className="text-xs text-slate-100 whitespace-pre-wrap">
              {JSON.stringify(data.snapshot, null, 2)}
            </pre>
          </div>
        </div>
      )}
    </Card>
  )
}
