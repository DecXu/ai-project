/**
 * 对接 manufacturing-maintenance-agent-langgraph FastAPI 后端
 * 默认走 Vite 代理 /api -> http://127.0.0.1:8012
 * 也可通过 VITE_API_BASE 环境变量指向直连地址
 */

const BASE_URL = import.meta.env.VITE_API_BASE || '/api'

class ApiError extends Error {
  constructor(status, message) {
    super(message)
    this.status = status
    this.name = 'ApiError'
  }
}

async function request(path, options = {}) {
  const headers = {
    'Content-Type': 'application/json',
    ...options.headers,
  }

  const res = await fetch(`${BASE_URL}${path}`, {
    ...options,
    headers,
  })

  if (!res.ok) {
    let detail = `HTTP ${res.status}`
    try {
      const body = await res.json()
      detail = body.detail || body.message || detail
    } catch (_) {
      // 忽略非 JSON 错误体
    }
    throw new ApiError(res.status, detail)
  }

  if (res.status === 204) return null
  return res.json()
}

export const api = {
  // 健康检查
  health() {
    return request('/health')
  },

  // 提交问题给 Agent（同步 HTTP，可能返回 paused 需要审批）
  runAgent({ sessionId, question, userId = 'anonymous', model, maxSteps }) {
    const body = {
      session_id: sessionId,
      question,
      user_id: userId,
    }
    if (model) body.model = model
    if (maxSteps) body.max_steps = maxSteps
    return request('/agent/run', { method: 'POST', body: JSON.stringify(body) })
  },

  // 清除会话
  clearSession(sessionId) {
    return request(`/agent/sessions/${sessionId}`, { method: 'DELETE' })
  },

  // 审批列表
  listApprovals({ status = 'pending', limit = 50 } = {}) {
    return request(`/approvals?status=${encodeURIComponent(status)}&limit=${limit}`)
  },

  // 审批详情
  getApproval(approvalId) {
    return request(`/approvals/${approvalId}`)
  },

  // 提交审批决策
  decideApproval(approvalId, { approved, reason, approver, role = 'maintenance_approver' }) {
    return request(`/approvals/${approvalId}/decision`, {
      method: 'POST',
      body: JSON.stringify({ approved, reason, approver, role }),
    })
  },

  // 任务列表
  listTasks({ status, kind, limit = 50 } = {}) {
    const params = new URLSearchParams()
    if (status) params.set('status', status)
    if (kind) params.set('kind', kind)
    params.set('limit', limit)
    return request(`/tasks?${params.toString()}`)
  },

  // 任务详情
  getTask(threadId, kind) {
    const params = kind ? `?kind=${encodeURIComponent(kind)}` : ''
    return request(`/tasks/${threadId}${params}`)
  },

  // 删除任务
  deleteTask(threadId) {
    return request(`/tasks/${threadId}`, { method: 'DELETE' })
  },
}

export { ApiError }
