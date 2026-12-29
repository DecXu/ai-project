import { NavLink, Outlet } from 'react-router-dom'
import { MessageSquareText, FileText, Settings, Factory } from 'lucide-react'
import { cn } from '@/lib/utils'

const navItems = [
  { to: '/chat', label: '知识问答', icon: MessageSquareText },
  { to: '/documents', label: '文档管理', icon: FileText },
  { to: '/settings', label: '系统设置', icon: Settings },
]

export function Layout() {
  return (
    <div className="flex h-screen overflow-hidden bg-slate-50">
      <aside className="hidden md:flex md:w-60 flex-col border-r border-slate-200 bg-white">
        <div className="flex items-center gap-2 h-16 px-5 border-b border-slate-100">
          <span className="w-9 h-9 rounded-lg bg-brand-600 flex items-center justify-center text-white">
            <Factory className="h-5 w-5" />
          </span>
          <div className="leading-tight">
            <p className="text-sm font-bold text-slate-900">制造维修 RAG</p>
            <p className="text-[11px] text-slate-400">Assistant 2.0</p>
          </div>
        </div>

        <nav className="flex-1 px-3 py-4 space-y-1">
          {navItems.map((item) => {
            const Icon = item.icon
            return (
              <NavLink
                key={item.to}
                to={item.to}
                className={({ isActive }) =>
                  cn(
                    'flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-colors',
                    isActive
                      ? 'bg-brand-50 text-brand-700'
                      : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                  )
                }
              >
                <Icon className="h-4 w-4" />
                {item.label}
              </NavLink>
            )
          })}
        </nav>

        <div className="px-5 py-4 border-t border-slate-100 text-[11px] text-slate-400">
          <p>进阶检索版</p>
          <p>Rewrite → 混合 → Rerank</p>
        </div>
      </aside>

      <div className="flex-1 flex flex-col min-w-0 h-full">
        {/* 移动端顶部导航 */}
        <header className="md:hidden flex items-center gap-1 h-14 px-3 border-b border-slate-200 bg-white">
          {navItems.map((item) => {
            const Icon = item.icon
            return (
              <NavLink
                key={item.to}
                to={item.to}
                className={({ isActive }) =>
                  cn(
                    'flex items-center gap-1.5 rounded-lg px-3 py-2 text-xs font-medium transition-colors',
                    isActive ? 'bg-brand-50 text-brand-700' : 'text-slate-500'
                  )
                }
              >
                <Icon className="h-4 w-4" />
                {item.label}
              </NavLink>
            )
          })}
        </header>

        <div className="flex-1 min-h-0 overflow-hidden">
          <Outlet />
        </div>
      </div>
    </div>
  )
}
