'use client'

import { openUrl } from '@tauri-apps/plugin-opener'
import { useTranslation } from 'react-i18next'

import { useKoharuStore } from '@/lib/store'
import { Button } from '@koharu/ui/components/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@koharu/ui/components/dialog'

const troubleshooting = 'https://koharu.rs/reference/troubleshooting'

/** A failure in full: what a toast or a row said of it, over the desktop's own message, which a
 * report needs whole. */
export function FailureDialog() {
  const { t } = useTranslation()
  const failure = useKoharuStore((state) => state.failure)

  return (
    <Dialog
      open={failure !== null}
      onOpenChange={(open) => {
        if (!open) useKoharuStore.setState({ failure: null })
      }}
    >
      {failure && (
        <DialogContent className='max-w-md gap-4'>
          <DialogHeader>
            <DialogTitle>{failure.title}</DialogTitle>
            {failure.fix && <DialogDescription>{failure.fix}</DialogDescription>}
          </DialogHeader>
          <pre className='max-h-60 overflow-auto rounded-md bg-muted p-2 font-mono text-[11px] leading-4 break-words whitespace-pre-wrap text-muted-foreground select-text'>
            {failure.message}
          </pre>
          <DialogFooter>
            <Button
              variant='outline'
              onClick={() => void openUrl(troubleshooting).catch(() => undefined)}
            >
              {t('errors.troubleshooting')}
            </Button>
            <Button
              onClick={() =>
                void navigator.clipboard.writeText(failure.message).catch(() => undefined)
              }
            >
              {t('errors.copy')}
            </Button>
          </DialogFooter>
        </DialogContent>
      )}
    </Dialog>
  )
}
