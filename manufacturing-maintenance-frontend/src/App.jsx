import { useState, useEffect } from 'react'
import { Home, ClipboardList, List } from 'lucide-react'
import { Badge } from './components/ui'
import { api } from './api'
import { AuthProvider, useAuth } from './context/AuthContext'
import ChatPage from './pages/ChatPage'
import ApprovalPage from './pages/ApprovalPage'
import TaskPage from './pages/TaskPage'

const routes = [
  { key: 'chat', label: '对话咨询', icon: <Home size={18} />, component: ChatPage },
  { key: 'approval', label: '审批待办', icon: <List size={18} />, component: ApprovalPage },
  { key: 'task', label: '任务历史', icon: <ClipboardList size={18} />, component: TaskPage },
]

function AppLayout() {
  const [active, setActive] = useState('chat')
  const [health, setHealth] = useState(null)
  const { role } = useAuth()

  useEffect(() => {
    let alive = true
    api
      .health()
      .then((res) => alive && setHealth(res))
      .catch(() => alive && setHealth({ status: 'down' }))
    return () => {
      alive = false
    }
  }, [])

  const ActiveComponent = routes.find((r) => r.key === active)?.component

  return (
    <div className="flex h-screen bg-slate-100">
      {/* 侧边栏 */}
      <aside className="w-64 bg-white border-r border-slate-200 flex flex-col">
        <div className="p-5 border-b border-slate-200">
          <div className="flex items-center gap-2">
            <div className="w-8 h-8 rounded-lg bg-blue-600 flex items-center justify-center text-white">
              <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  strokeWidth={1.5}
                  d="M19.428 15.428a2 2 0 00-1.022-.547l-2.384-.477a6 6 0 00-3.86.517l-.318.158a6 6 0 01-3.86.517L6.05 15.21a2 2 0 00-1.806.547M8 4h8l-1 1v5.172a2 2 0 00.586 1.414l5 5c1.26 1.26.367 3.414-1.415 3.414H4.828c-1.782 0-2.674-2.154-1.414-3.414l5-5A2 2 0 009 10.172V5L8 4z"
                />
              </svg>
            </div>
            <span className="text-sm font-bold text-slate-800 tracking-tight">MMA 智能体</span>
          </div>
          <div className="mt-1 text-[10px] text-slate-400">制造业设备维护前端</div>
        </div>

        <nav className="flex-1 px-3 py-2 space-y-0.5">
          {routes.map((r) => {
            const isActive = active === r.key
            return (
              <button
                key={r.key}
                onClick={() => setActive(r.key)}
                className={`
                  flex items-center gap-2.5 px-3 py-2 rounded-lg text-sm transition-colors w-full
                  ${isActive ? 'bg-blue-600 text-white' : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'}
                `}
              >
                {r.icon}
                <span className={isActive ? 'font-medium' : 'font-normal'}>{r.label}</span>
                {isActive && <span className="ml-auto w-1.5 h-1.5 rounded-full bg-white" />}
              </button>
            )
          })}
        </nav>

        <div className="p-3 border-t border-slate-200 bg-slate-50">
          <div className="flex items-center gap-2 mb-2">
            <span className="w-2 h-2 rounded-full bg-slate-300" />
            <span className="text-[10px] text-slate-500">角色：{role}</span>
          </div>
          <Badge tone={health?.status === 'ok' ? 'green' : 'red'} className="text-[10px]">
            {health?.status === 'ok' ? '后端连接正常' : '后端未连接'}
          </Badge>
        </div>
      </aside>

      {/* 主内容 */}
      <main className="flex-1 overflow-y-auto bg-slate-50">
        <div className="p-6 h-full">{ActiveComponent && <ActiveComponent />}</div>
      </main>
    </div>
  )
}

export default function App() {
  return (
    <AuthProvider>
      <AppLayout />
    </AuthProvider>
  )
}
