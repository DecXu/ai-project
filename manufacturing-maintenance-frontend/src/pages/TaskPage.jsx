import { useState } from 'react'
import { TaskList, TaskDetail } from '../components/TaskList'

export default function TaskPage() {
  const [view, setView] = useState('list')
  const [task, setTask] = useState(null)

  if (view === 'detail' && task) {
    return (
      <div className="flex h-full flex-col">
        <TaskDetail
          threadId={task.thread_id}
          kind={task.kind}
          onBack={() => {
            setView('list')
            setTask(null)
          }}
        />
      </div>
    )
  }

  return (
    <div className="flex h-full flex-col">
      <TaskList onSelect={(t) => {
        setTask(t)
        setView('detail')
      }} />
    </div>
  )
}
