import { useState, useCallback } from 'react'
import {
  indexDocuments,
  uploadDocuments,
} from '@/api/client'
import type { IndexRequest, IndexResponse, UploadResponse } from '@/types/index'

export function useDocuments() {
  const [uploading, setUploading] = useState(false)
  const [indexing, setIndexing] = useState(false)
  const [uploadResult, setUploadResult] = useState<UploadResponse | null>(null)
  const [indexResult, setIndexResult] = useState<IndexResponse | null>(null)
  const [error, setError] = useState<string | null>(null)

  const upload = useCallback(async (files: FileList | File[]) => {
    setUploading(true)
    setError(null)
    try {
      const res = await uploadDocuments(files)
      setUploadResult(res)
      return res
    } catch (err: any) {
      setError(err?.message ?? '上传失败')
      return null
    } finally {
      setUploading(false)
    }
  }, [])

  const index = useCallback(async (payload: IndexRequest = {}) => {
    setIndexing(true)
    setError(null)
    try {
      const res = await indexDocuments(payload)
      setIndexResult(res)
      return res
    } catch (err: any) {
      setError(err?.message ?? '索引失败')
      return null
    } finally {
      setIndexing(false)
    }
  }, [])

  const clearError = useCallback(() => setError(null), [])

  return {
    uploading,
    indexing,
    uploadResult,
    indexResult,
    error,
    upload,
    index,
    clearError,
  }
}
