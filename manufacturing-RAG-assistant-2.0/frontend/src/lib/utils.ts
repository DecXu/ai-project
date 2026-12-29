import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'

/** 合并 Tailwind 类名，自动处理冲突 */
export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

/** 格式化毫秒耗时为可读文本 */
export function formatLatency(ms?: number): string {
  if (ms == null) return '—'
  if (ms < 1000) return `${Math.round(ms)} ms`
  return `${(ms / 1000).toFixed(2)} s`
}

/** 格式化 token 用量 */
export function formatTokens(tokens?: number): string {
  if (tokens == null) return '—'
  return tokens.toLocaleString('en-US')
}

/** 生成唯一 ID */
export function uid(prefix = 'id'): string {
  return `${prefix}_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`
}

/** 截断字符串 */
export function truncate(text: string, max = 120): string {
  if (text.length <= max) return text
  return `${text.slice(0, max)}…`
}

/** 把 [1][2] 这类引用标记拆分成可渲染片段，用于高亮出处 */
export type CitationPart = { type: 'text'; value: string } | { type: 'cite'; index: number }

export function splitCitations(text: string): CitationPart[] {
  const parts: CitationPart[] = []
  const regex = /\[(\d+)\]/g
  let lastIndex = 0
  let match: RegExpExecArray | null
  while ((match = regex.exec(text)) !== null) {
    if (match.index > lastIndex) {
      parts.push({ type: 'text', value: text.slice(lastIndex, match.index) })
    }
    parts.push({ type: 'cite', index: Number(match[1]) })
    lastIndex = regex.lastIndex
  }
  if (lastIndex < text.length) {
    parts.push({ type: 'text', value: text.slice(lastIndex) })
  }
  return parts
}
