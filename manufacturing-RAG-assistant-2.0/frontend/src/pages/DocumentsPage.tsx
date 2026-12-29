import { useRef, useState, useCallback } from 'react'
import {
  Upload,
  FileText,
  RefreshCw,
  Trash2,
  CheckCircle2,
  AlertCircle,
  Loader2,
  Database,
  Clock,
  Layers,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { useDocuments } from '@/hooks/useDocuments'
import { formatLatency } from '@/lib/utils'
import type { FileItem } from '@/types/index'

export function DocumentsPage() {
  const inputRef = useRef<HTMLInputElement>(null)
  const [dragOver, setDragOver] = useState(false)
  const [pendingFiles, setPendingFiles] = useState<FileItem[]>([])
  const [docIds, setDocIds] = useState('')
  const [force, setForce] = useState(false)
  const [reset, setReset] = useState(false)

  const { uploading, indexing, uploadResult, indexResult, error, upload, index } = useDocuments()

  const addFiles = useCallback((list: FileList | File[]) => {
    const files = Array.from(list).filter((f) => f.type === 'application/pdf' || f.name.toLowerCase().endsWith('.pdf'))
    setPendingFiles((prev) => [
      ...prev,
      ...files.map<FileItem>((file) => ({ file, status: 'pending', progress: 0 })),
    ])
  }, [])

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault()
    setDragOver(false)
    if (e.dataTransfer.files?.length) addFiles(e.dataTransfer.files)
  }

  const handleUpload = async () => {
    if (pendingFiles.length === 0) return
    setPendingFiles((prev) => prev.map((f) => ({ ...f, status: 'uploading', progress: 50 })))
    const res = await upload(pendingFiles.map((f) => f.file))
    if (res) {
      setPendingFiles((prev) =>
        prev.map((f) => ({ ...f, status: 'done', progress: 100 }))
      )
    } else {
      setPendingFiles((prev) => prev.map((f) => ({ ...f, status: 'error', error: '上传失败' })))
    }
  }

  const handleIndex = async () => {
    const ids = docIds
      .split(/[\n,，]/)
      .map((s) => s.trim())
      .filter(Boolean)
    await index({
      document_ids: ids.length ? ids : undefined,
      force,
      reset,
    })
  }

  return (
    <div className="h-full overflow-y-auto p-4 md:p-6">
      <div className="max-w-5xl mx-auto space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">文档管理</h1>
        <p className="text-sm text-slate-500 mt-1">
          上传设备维修 PDF 手册，解析、切块并写入向量库，供 RAG 检索使用。
        </p>
      </div>

      {error && (
        <div className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
          <AlertCircle className="h-4 w-4 mt-0.5 flex-shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* 上传区 */}
      <Card>
        <CardHeader>
          <CardTitle className="text-base flex items-center gap-2">
            <Upload className="h-4 w-4 text-brand-600" /> 上传 PDF 手册
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <div
            onDragOver={(e) => { e.preventDefault(); setDragOver(true) }}
            onDragLeave={() => setDragOver(false)}
            onDrop={handleDrop}
            onClick={() => inputRef.current?.click()}
            className={`flex flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed px-6 py-10 cursor-pointer transition-colors ${
              dragOver
                ? 'border-brand-500 bg-brand-50/60'
                : 'border-slate-300 bg-slate-50/50 hover:border-brand-400 hover:bg-brand-50/30'
            }`}
          >
            <Upload className="h-8 w-8 text-slate-400" />
            <p className="text-sm text-slate-600">
              拖拽 PDF 到此处，或 <span className="text-brand-600 font-medium">点击选择文件</span>
            </p>
            <p className="text-xs text-slate-400">支持多选，单个文件不超过 50MB</p>
            <input
              ref={inputRef}
              type="file"
              accept="application/pdf,.pdf"
              multiple
              className="hidden"
              onChange={(e) => e.target.files && addFiles(e.target.files)}
            />
          </div>

          {pendingFiles.length > 0 && (
            <div className="space-y-2">
              {pendingFiles.map((item, idx) => (
                <div
                  key={idx}
                  className="flex items-center gap-3 rounded-lg border border-slate-200 px-3 py-2"
                >
                  <FileText className="h-4 w-4 text-slate-400 flex-shrink-0" />
                  <div className="flex-1 min-w-0">
                    <p className="text-sm text-slate-800 truncate">{item.file.name}</p>
                    <p className="text-[11px] text-slate-400">
                      {(item.file.size / 1024 / 1024).toFixed(2)} MB
                    </p>
                  </div>
                  {item.status === 'uploading' && <Loader2 className="h-4 w-4 animate-spin text-brand-500" />}
                  {item.status === 'done' && <CheckCircle2 className="h-4 w-4 text-emerald-500" />}
                  {item.status === 'pending' && (
                    <button
                      onClick={(e) => {
                        e.stopPropagation()
                        setPendingFiles((prev) => prev.filter((_, i) => i !== idx))
                      }}
                      className="text-slate-400 hover:text-rose-500"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  )}
                </div>
              ))}
              <div className="flex justify-end gap-2">
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setPendingFiles([])}
                  disabled={uploading}
                >
                  清空
                </Button>
                <Button size="sm" onClick={handleUpload} disabled={uploading}>
                  {uploading ? (
                    <span className="flex items-center gap-1">
                      <Loader2 className="h-3.5 w-3.5 animate-spin" /> 上传中…
                    </span>
                  ) : (
                    <span className="flex items-center gap-1">
                      <Upload className="h-3.5 w-3.5" /> 开始上传（{pendingFiles.length}）
                    </span>
                  )}
                </Button>
              </div>
            </div>
          )}

          {uploadResult && (
            <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
              <div className="flex items-center gap-2 font-medium mb-1">
                <CheckCircle2 className="h-4 w-4" /> {uploadResult.message}
              </div>
              <ul className="space-y-1 text-xs">
                {uploadResult.documents.map((d) => (
                  <li key={d.document_id} className="flex items-center gap-2">
                    <FileText className="h-3 w-3" />
                    <span className="font-mono">{d.document_id}</span>
                    <span className="text-emerald-600">({(d.size_bytes / 1024 / 1024).toFixed(2)} MB)</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </CardContent>
      </Card>

      {/* 索引区 */}
      <Card>
        <CardHeader>
          <CardTitle className="text-base flex items-center gap-2">
            <Database className="h-4 w-4 text-brand-600" /> 解析并入库
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="space-y-1.5">
            <label className="text-sm font-medium text-slate-700">
              指定文档 ID（可选，留空则索引 data/raw 下全部 PDF）
            </label>
            <textarea
              className="w-full min-h-[72px] rounded-md border border-slate-200 px-3 py-2 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-brand-500"
              placeholder="OP-001_数控立式加工中心_VMC-01_操作手册"
              value={docIds}
              onChange={(e) => setDocIds(e.target.value)}
            />
            <p className="text-xs text-slate-400">多个文档 ID 用逗号或换行分隔。</p>
          </div>

          <div className="flex flex-wrap items-center gap-4 text-sm">
            <label className="flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={force}
                onChange={(e) => setForce(e.target.checked)}
                className="h-4 w-4 rounded border-slate-300 text-brand-600 focus:ring-brand-500"
              />
              强制重建已入库文档
            </label>
            <label className="flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={reset}
                onChange={(e) => setReset(e.target.checked)}
                className="h-4 w-4 rounded border-slate-300 text-brand-600 focus:ring-brand-500"
              />
              索引前清空向量库
            </label>
          </div>

          <div className="flex justify-end">
            <Button onClick={handleIndex} disabled={indexing}>
              {indexing ? (
                <span className="flex items-center gap-1">
                  <Loader2 className="h-4 w-4 animate-spin" /> 索引中…
                </span>
              ) : (
                <span className="flex items-center gap-1">
                  <RefreshCw className="h-4 w-4" /> 开始索引
                </span>
              )}
            </Button>
          </div>

          {indexResult && (
            <div className="space-y-3">
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                <Stat icon={<FileText className="h-4 w-4" />} label="文档" value={indexResult.document_count} />
                <Stat icon={<Layers className="h-4 w-4" />} label="页数" value={indexResult.page_count} />
                <Stat icon={<Database className="h-4 w-4" />} label="切块" value={indexResult.chunk_count} />
                <Stat icon={<Clock className="h-4 w-4" />} label="耗时" value={formatLatency(indexResult.duration_ms)} />
              </div>

              {indexResult.documents.length > 0 && (
                <div className="rounded-lg border border-slate-200 overflow-hidden">
                  <table className="w-full text-xs">
                    <thead className="bg-slate-50 text-slate-500">
                      <tr>
                        <th className="text-left px-3 py-2 font-medium">文档 ID</th>
                        <th className="text-right px-3 py-2 font-medium">页数</th>
                        <th className="text-right px-3 py-2 font-medium">切块</th>
                        <th className="text-right px-3 py-2 font-medium">入库块</th>
                        <th className="text-center px-3 py-2 font-medium">状态</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {indexResult.documents.map((d) => (
                        <tr key={d.document_id}>
                          <td className="px-3 py-2 font-mono text-slate-700 max-w-[16rem] truncate">{d.document_id}</td>
                          <td className="px-3 py-2 text-right">{d.pages}</td>
                          <td className="px-3 py-2 text-right">{d.chunks}</td>
                          <td className="px-3 py-2 text-right">{d.indexed_chunks}</td>
                          <td className="px-3 py-2 text-center">
                            {d.skipped ? (
                              <Badge variant="warning" size="sm">跳过</Badge>
                            ) : (
                              <Badge variant="success" size="sm">已入库</Badge>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              {indexResult.errors.length > 0 && (
                <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800 space-y-1">
                  {indexResult.errors.map((err, i) => (
                    <p key={i}>⚠ {err}</p>
                  ))}
                </div>
              )}
            </div>
          )}
        </CardContent>
      </Card>
      </div>
    </div>
  )
}

function Stat({ icon, label, value }: { icon: React.ReactNode; label: string; value: string | number }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white px-3 py-2">
      <div className="flex items-center gap-1 text-slate-400 text-[11px]">
        {icon} {label}
      </div>
      <p className="text-lg font-semibold text-slate-900">{value}</p>
    </div>
  )
}
