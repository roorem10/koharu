'use client'

import { useState } from 'react'
import { useTranslation } from 'react-i18next'

import { copyReport } from '@/lib/queries'
import { Button } from '@koharu/ui/components/button'
import { cn } from '@koharu/ui/lib/utils'

/** A failure's row's way to its report, as an error's toast has one. */
export function CopyReport({ message, className }: { message: string; className?: string }) {
  const { t } = useTranslation()
  const [copied, setCopied] = useState(false)
  return (
    <Button
      size='xs'
      variant='link'
      className={cn('h-auto p-0', className)}
      onClick={() => copyReport(message, () => setCopied(true))}
    >
      {t(copied ? 'common.copied' : 'common.copy')}
    </Button>
  )
}
