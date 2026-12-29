import { useCallback, useEffect } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { useChat } from '@/hooks/useChat'
import { MessageList } from '@/components/chat/MessageList'
import { ChatInput } from '@/components/chat/ChatInput'
import type { QueryRequest } from '@/types/index'

export function ChatPage() {
  const navigate = useNavigate()
  const location = useLocation()

  const { messages, loading, send } = useChat()

  const handleSend = useCallback(
    (question: string, opts: QueryRequest) => {
      send(question, opts)
    },
    [send]
  )

  useEffect(() => {
    const onSuggest = (e: Event) => {
      send((e as CustomEvent).detail as string, {})
    }
    window.addEventListener('chat-suggest', onSuggest)
    return () => window.removeEventListener('chat-suggest', onSuggest)
  }, [send])

  useEffect(() => {
    const params = new URLSearchParams(location.search)
    const q = params.get('q')
    if (q) {
      send(q, {})
      navigate(location.pathname, { replace: true })
    }
  }, [location, navigate, send])

  return (
    <div className="flex flex-col h-full">
      <MessageList messages={messages} loading={loading} />
      <ChatInput
        loading={loading}
        defaults={{ top_k: 5, model: 'flash', use_rewrite: true, use_rerank: true }}
        onSend={handleSend}
      />
    </div>
  )
}
