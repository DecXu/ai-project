import { useState, useEffect } from 'react'
import { Clock, CheckCircle2, X, List } from 'lucide-react'
import { api } from '../api'
import { Card, Button, Badge, EmptyState, Spinner, statusTone, statusLabel } from './ui'
import { formatTime } from '../lib/utils'

export function ApprovalList() {
  const [approvals, setApprovals] = useState([])
  const [loading, setLoading] = useState(true)
  const [statusFilter, setStatusFilter] = useState('pending')

  useEffect(() => {
    loadApprovals()
  }, [statusFilter])

  async function loadApprovals() {
    setLoading(true)
    try {
      const res = await api.listApprovals({ status: statusFilter, limit: 50 })
      setApprovals(res.approvals || [])
    } catch (_) {
      setApprovals([])
    } finally {
      setLoading(false)
    }
  }

  if (loading) return <div className="flex items-center justify-center py-10"><Spinner /></div>

  return (
    <Card className="p-4">
      <div className="flex items-center justify-between mb-4">
        <div className="flex items-center gap-2">
          <List size={18} className="text-slate-500" />
          <span className="text-sm font-semibold text-slate-700">审批待办列表</span>
        </div>
        <div className="flex gap-1">
          {['pending', 'approved', 'rejected'].map((s) => (
            <Button
              key={s}
              variant="ghost"
              size="sm"
              onClick={() => setStatusFilter(s)}
              className={statusFilter === s ? 'bg-blue-600 text-white' : ''}
            >
              {statusLabel(s)}
            </Button>
          ))}
        </div>
      </div>

      {approvals.length === 0 ? (
        <EmptyState
          icon={<Clock size={32} className="text-slate-300" />}
          title="暂无待办审批"
          description="所有工单审批均已处理"
        />
      ) : (
        <div className="divide-y divide-slate-100">
          {approvals.map((a) => (
            <div key={a.id} className="p-3 hover:bg-slate-50 rounded-lg cursor-pointer transition-colors group">
              <div className="flex items-center justify-between gap-2 mb-1">
                <span className="text-sm font-medium text-slate-800">{a.ticket_id ? `工单 #${a.ticket_id}` : '审批单'}</span>
                <Badge tone={statusTone(a.status)} size="sm">{statusLabel(a.status)}</Badge>
              </div>
              <div className="text-xs text-slate-500 mb-1">{a.requested_by || '智能体'} 发起审批</div>
              <div className="flex items-center gap-2 text-xs text-slate-400">
                <span>{formatTime(a.created_at)}</span>
                {a.decided_at && (
                  <>
                    <span className="mx-1">|</span>
                    <span>决于 {formatTime(a.decided_at)}</span>
                  </>
                )}
              </div>
              {a.reason && (
                <div className="mt-1 text-[11px] text-slate-600 line-clamp-1">{a.reason}</div>
              )}
            </div>
          ))}
        </div>
      )}
    </Card>
  )
}

export function ApprovalDetail({ approvalId, onBack }) {
  const [approval, setApproval] = useState(null)
  const [loading, setLoading] = useState(true)
  const [deciding, setDeciding] = useState(false)

  useEffect(() => {
    loadDetail()
  }, [approvalId])

  async function loadDetail() {
    try {
      const res = await api.getApproval(approvalId)
      setApproval(res)
    } catch (_) {
      setApproval(null)
    } finally {
      setLoading(false)
    }
  }

  async function handleDecide(approved) {
    const reason = window.prompt('请输入审批意见（可选）：', '')
    if (reason === null) return
    setDeciding(true)
    try {
      await api.decideApproval(approvalId, {
        approved,
        reason: reason || '',
        approver: 'frontend-user',
        role: 'maintenance_approver',
      })
      loadDetail()
    } catch (err) {
      alert(err.message || '决策失败')
    } finally {
      setDeciding(false)
    }
  }

  if (loading) return <div className="flex items-center justify-center py-10"><Spinner /></div>
  if (!approval) return <div className="flex items-center justify-center py-10 text-slate-500">加载失败</div>

  return (
    <Card className="p-6">
      <div className="flex items-center justify-between mb-6">
        <div>
          <h2 className="text-lg font-semibold text-slate-800">审批详情</h2>
          <p className="text-sm text-slate-500">审批单 #{approval.id}</p>
        </div>
        <Button variant="ghost" size="sm" onClick={onBack}>
          <List size={16} className="mr-1" /> 返回列表
        </Button>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-6 mb-6">
        <div className="bg-slate-50 rounded-lg p-4 border border-slate-100">
          <div className="text-[10px] uppercase tracking-wider text-slate-400 mb-2">状态</div>
          <Badge tone={statusTone(approval.status)}>{statusLabel(approval.status)}</Badge>
        </div>
        <div className="bg-slate-50 rounded-lg p-4 border border-slate-100">
          <div className="text-[10px] uppercase tracking-wider text-slate-400 mb-2">请求方</div>
          <div className="text-sm font-medium">{approval.requested_by}</div>
        </div>
        <div className="bg-slate-50 rounded-lg p-4 border border-slate-100">
          <div className="text-[10px] uppercase tracking-wider text-slate-400 mb-2">创建时间</div>
          <div className="text-sm">{formatTime(approval.created_at)}</div>
        </div>
        <div className="bg-slate-50 rounded-lg p-4 border border-slate-100">
          <div className="text-[10px] uppercase tracking-wider text-slate-400 mb-2">决策人</div>
          <div className="text-sm">{approval.decided_by || '未决策'}</div>
        </div>
      </div>

      {approval.payload && Object.keys(approval.payload).length > 0 && (
        <div className="mb-6">
          <div className="text-[10px] uppercase tracking-wider text-slate-400 mb-2">工单详情</div>
          <div className="bg-white rounded-lg border border-slate-200 p-4">
            <pre className="text-xs text-slate-600 overflow-x-auto">{JSON.stringify(approval.payload, null, 2)}</pre>
          </div>
        </div>
      )}

      {approval.status === 'pending' && (
        <div className="pt-4 border-t border-slate-100">
          <div className="text-[10px] uppercase tracking-wider text-slate-400 mb-3">提交决策</div>
          <div className="flex gap-2">
            <Button
              variant="success"
              onClick={() => handleDecide(true)}
              disabled={deciding}
              className="flex-1"
            >
              {deciding ? <Spinner className="mr-2 h-4 w-4" /> : <CheckCircle2 size={16} />} 批准
            </Button>
            <Button
              variant="danger"
              onClick={() => handleDecide(false)}
              disabled={deciding}
              className="flex-1"
            >
              {deciding ? <Spinner className="mr-2 h-4 w-4" /> : <X size={16} />} 拒绝
            </Button>
          </div>
        </div>
      )}
    </Card>
  )
}
