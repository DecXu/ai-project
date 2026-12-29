import * as React from 'react'
import { cn } from '@/lib/utils'

export interface LinkProps
  extends React.AnchorHTMLAttributes<HTMLAnchorElement> {
  children?: React.ReactNode
}

const Link = React.forwardRef<HTMLAnchorElement, LinkProps>(({ className, ...props }, ref) => (
  <a ref={ref} className={cn('text-brand-600 hover:underline focus:outline-none focus:ring-2 focus:ring-brand-500 focus:ring-offset-2 rounded-md', className)} {...props} />
))
Link.displayName = 'Link'

export { Link }
