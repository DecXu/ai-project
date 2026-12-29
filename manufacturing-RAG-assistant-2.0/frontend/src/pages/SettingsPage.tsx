import { useEffect, useState, useCallback } from 'react'
import { Server, RefreshCw, CheckCircle2, AlertCircle, Loader2, Info, Cpu, Database } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { health } from '@/api/client'
import type { HealthResponse } from '@/types/index'

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? '/api'

export function SettingsPage() {
  const [info, setInfo] = useState<HealthResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const fetchHealth = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const res = await health()
      setInfo(res)
    } catch (err: any) {
      setError(err?.message ?? '无法连接后端服务')
      setInfo(null)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    fetchHealth()
  }, [fetchHealth])

  return (
    <div className="h-full overflow-y-auto p-4 md:p-6">
      <div className="max-w-4xl mx-auto space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">系统设置</h1>
        <p className="text-sm text-slate-500 mt-1">查看后端服务状态与运行配置。</p>
      </div>

      {/* 服务状态 */}
      <Card>
        <CardHeader className="flex flex-row items-center justify-between space-y-0">
          <CardTitle className="text-base flex items-center gap-2">
            <Server className="h-4 w-4 text-brand-600" /> 后端服务状态
          </CardTitle>
          <Button variant="outline" size="sm" onClick={fetchHealth} disabled={loading}>
            {loading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
            刷新
          </Button>
        </CardHeader>
        <CardContent>
          {loading && !info && (
            <div className="flex items-center gap-2 text-sm text-slate-500">
              <Loader2 className="h-4 w-4 animate-spin" /> 正在检测…
            </div>
          )}

          {error && (
            <div className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
              <AlertCircle className="h-4 w-4 mt-0.5 flex-shrink-0" />
              <div>
                <p className="font-medium">连接失败</p>
                <p className="text-xs mt-0.5">{error}</p>
                <p className="text-xs mt-2 text-rose-600">
                  请确认后端已启动：<code className="font-mono">uvicorn app.main:app --reload --port 8000</code>
                </p>
              </div>
            </div>
          )}

          {info && (
            <div className="space-y-4">
              <div className="flex items-center gap-2 text-sm">
                <CheckCircle2 className="h-4 w-4 text-emerald-500" />
                <span className="font-medium text-slate-800">服务运行正常</span>
                <Badge variant="success" size="sm">{info.status}</Badge>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-sm">
                <InfoRow icon={<Info className="h-4 w-4" />} label="应用" value={info.app} />
                <InfoRow icon={<Info className="h-4 w-4" />} label="版本" value={info.version} />
                <InfoRow icon={<Database className="h-4 w-4" />} label="向量库集合数" value={String(info.collection_count)} />
                <InfoRow icon={<Cpu className="h-4 w-4" />} label="Embedding 模型" value={info.embedding_model} />
                <InfoRow icon={<Cpu className="h-4 w-4" />} label="默认生成模型" value={info.default_model} />
              </div>
            </div>
          )}
        </CardContent>
      </Card>

      {/* 前端配置 */}
      <Card>
        <CardHeader>
          <CardTitle className="text-base flex items-center gap-2">
            <Info className="h-4 w-4 text-brand-600" /> 前端连接配置
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-3 text-sm">
          <InfoRow label="API 基础路径" value={API_BASE} mono />
          <p className="text-xs text-slate-500 leading-relaxed">
            开发环境下 <code className="font-mono text-slate-700">/api</code> 会被 Vite 代理到
            <code className="font-mono text-slate-700"> http://127.0.0.1:8000</code>。
            如需修改，请编辑 <code className="font-mono text-slate-700">frontend/.env</code> 中的
            <code className="font-mono text-slate-700"> VITE_API_BASE_URL</code>。
          </p>
        </CardContent>
      </Card>

      {/* 检索链路说明 */}
      <Card>
        <CardHeader>
          <CardTitle className="text-base flex items-center gap-2">
            <Database className="h-4 w-4 text-brand-600" /> 检索链路说明
          </CardTitle>
        </CardHeader>
        <CardContent>
          <ol className="space-y-2 text-sm text-slate-600">
            <li className="flex gap-2"><span className="text-brand-600 font-semibold">①</span> Query Rewrite：调用文本模型改写口语化问题并抽取关键词</li>
            <li className="flex gap-2"><span className="text-brand-600 font-semibold">②</span> 混合召回：向量语义召回 + BM25 关键词召回</li>
            <li className="flex gap-2"><span className="text-brand-600 font-semibold">③</span> RRF 融合：按名次融合两路候选</li>
            <li className="flex gap-2"><span className="text-brand-600 font-semibold">④</span> qwen3-rerank 精排：逐对打分截取 Top-K</li>
            <li className="flex gap-2"><span className="text-brand-600 font-semibold">⑤</span> 生成：拼接带编号上下文，返回答案与来源引用</li>
          </ol>
        </CardContent>
      </Card>
      </div>
    </div>
  )
}

function InfoRow({
  icon,
  label,
  value,
  mono,
}: {
  icon?: React.ReactNode
  label: string
  value: string
  mono?: boolean
}) {
  return (
    <div className="flex items-center justify-between gap-3 rounded-lg border border-slate-200 bg-white px-3 py-2">
      <span className="flex items-center gap-1.5 text-slate-500 text-xs">
        {icon} {label}
      </span>
      <span className={`text-slate-800 text-sm truncate ${mono ? 'font-mono' : ''}`}>{value}</span>
    </div>
  )
}
