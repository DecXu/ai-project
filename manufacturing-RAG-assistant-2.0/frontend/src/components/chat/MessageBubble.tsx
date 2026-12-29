import { Bot, User } from 'lucide-react'
import { cn } from '@/lib/utils'
import { AssistantMeta, CitationAnswer } from './SourceCard'
import type { ChatMessage } from '@/types/index'

export interface MessageBubbleProps {
  message: ChatMessage
}

export function MessageBubble({ message }: MessageBubbleProps) {
  const isUser = message.role === 'user'
  const isAssistant = message.role === 'assistant'

  return (
    <div className={cn('flex gap-3 animate-slide-up', isUser && 'flex-row-reverse')}>
      <div
        className={cn(
          'flex-shrink-0 h-8 w-8 rounded-full flex items-center justify-center',
          isUser ? 'bg-brand-600 text-white' : 'bg-slate-200 text-slate-600'
        )}
      >
        {isUser ? <User className="h-4 w-4" /> : <Bot className="h-4 w-4" />}
      </div>

      <div className={cn('flex-1 min-w-0 max-w-[85%]', isUser && 'flex flex-col items-end')}>
        <div
          className={cn(
            'rounded-2xl px-4 py-3 text-sm shadow-sm',
            isUser
              ? 'bg-brand-600 text-white rounded-tr-sm'
              : 'bg-white text-slate-800 rounded-tl-sm border border-slate-100'
          )}
        >
          {isUser ? (
            <p className="whitespace-pre-wrap leading-relaxed">{message.content}</p>
          ) : message.sources && message.sources.length > 0 ? (
            <CitationAnswer answer={message.content} sources={message.sources} />
          ) : (
            <p className="whitespace-pre-wrap leading-relaxed">{message.content}</p>
          )}
        </div>

        {isAssistant && message.meta && (
          <div className="mt-1.5">
            <AssistantMeta {...message.meta} />
          </div>
        )}
      </div>
    </div>
  )
}
