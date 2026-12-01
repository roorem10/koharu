'use client'

import { useTranslation } from 'react-i18next'

import { send } from '@/lib/queries'
import { useKoharuStore } from '@/lib/store'
import { commands } from '@koharu/ipc/protocol'
import { Button } from '@koharu/ui/components/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@koharu/ui/components/dialog'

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
            <Button variant='outline' onClick={() => send(commands.openLogs)}>
              {t('errors.openLogs')}
            </Button>
            <Button
              onClick={() =>
                // The message alone when the log can't be read: it is still worth pasting.
                void commands
                  .getReport()
                  .then(
                    (report) => `${failure.message}\n\n${report}`,
                    () => failure.message,
                  )
                  .then((text) => navigator.clipboard.writeText(text))
                  .catch(() => undefined)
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
