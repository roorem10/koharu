'use client'

import { useMutation, useQuery } from '@tanstack/react-query'
import { CircleAlert, CircleCheck, RotateCw } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'

import {
  PreferencePage,
  PreferenceRow,
  PreferenceSection,
} from '@/components/preferences/PreferenceFields'
import { refresh } from '@/lib/queries'
import { commands } from '@koharu/ipc/protocol'
import { Button } from '@koharu/ui/components/button'

const mcpKey = ['mcp'] as const

/** The MCP server agents in other programs connect to, as Figma's desktop app shows its own:
 * whether it runs, with its address to copy, or why it doesn't, with Retry. */
export function AgentPreferences() {
  const { t } = useTranslation()
  const status = useQuery({ queryKey: mcpKey, queryFn: () => commands.getMcpStatus() }).data
  const retry = useMutation({
    mutationFn: () => commands.serveMcp(),
    onSettled: () => refresh(mcpKey),
  })
  const [copied, setCopied] = useState(false)
  return (
    <PreferencePage title={t('settings.agent.title')} description={t('settings.agent.description')}>
      <PreferenceSection title={t('settings.agent.mcp')}>
        {status && (
          <PreferenceRow title={t('settings.agent.status')}>
            {status.type === 'serving' ? (
              <span className='flex items-center justify-end gap-1.5 text-[11px] text-muted-foreground'>
                <CircleCheck className='size-3.5 shrink-0 text-primary' />
                {t('settings.agent.running')}
              </span>
            ) : (
              <div className='flex min-w-0 items-start justify-end gap-3'>
                <div className='flex min-w-0 gap-1.5 text-[11px]'>
                  <CircleAlert className='mt-0.5 size-3.5 shrink-0 text-destructive' />
                  <div className='min-w-0'>
                    <p className='text-destructive'>{t('settings.agent.notRunning')}</p>
                    <p className='mt-0.5 text-[10px] wrap-anywhere text-muted-foreground'>
                      {status.type === 'port_taken'
                        ? t('settings.agent.portTaken', { port: status.port })
                        : status.error}
                    </p>
                  </div>
                </div>
                <Button
                  size='sm'
                  variant='outline'
                  className='h-8 shrink-0 gap-1.5 text-[11px]'
                  disabled={retry.isPending}
                  aria-busy={retry.isPending}
                  onClick={() => retry.mutate()}
                >
                  <RotateCw className='size-3.5' />
                  {t('settings.agent.retry')}
                </Button>
              </div>
            )}
          </PreferenceRow>
        )}
        {status?.type === 'serving' && (
          <PreferenceRow
            title={t('settings.agent.address')}
            description={t('settings.agent.addressDescription')}
          >
            <div className='flex min-w-0 items-center justify-end gap-3'>
              <code className='truncate text-[11px] select-text' title={status.url}>
                {status.url}
              </code>
              <Button
                size='sm'
                variant='outline'
                className='h-8 shrink-0 text-[11px]'
                onClick={() =>
                  void navigator.clipboard.writeText(status.url).then(() => setCopied(true))
                }
              >
                {t(copied ? 'common.copied' : 'common.copy')}
              </Button>
            </div>
          </PreferenceRow>
        )}
      </PreferenceSection>
    </PreferencePage>
  )
}
