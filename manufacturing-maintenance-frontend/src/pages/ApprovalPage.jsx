import { useState } from 'react'
import { ApprovalList, ApprovalDetail } from '../components/ApprovalList'

export default function ApprovalPage() {
  const [view, setView] = useState('list')
  const [approvalId, setApprovalId] = useState(null)

  if (view === 'detail' && approvalId) {
    return (
      <div className="flex h-full flex-col">
        <ApprovalDetail
          approvalId={approvalId}
          onBack={() => {
            setView('list')
            setApprovalId(null)
          }}
        />
      </div>
    )
  }

  return (
    <div className="flex h-full flex-col">
      <ApprovalList />
    </div>
  )
}
