'use client'

import { useMutation } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'

import { useGallery } from '@/lib/gallery'
import { projectKey, projectsKey, refresh } from '@/lib/queries'
import { commands } from '@koharu/ipc/protocol'
import { Button } from '@koharu/ui/components/button'
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@koharu/ui/components/dialog'
import { Input } from '@koharu/ui/components/input'

/** Renames `project`, open or not, while it isn't null: the field starts as its name, selected,
 * as in Finder's and Explorer's Rename. */
export function RenameProjectDialog({
  project,
  onClose,
}: {
  project: string | null
  onClose: () => void
}) {
  const { t } = useTranslation()
  // Null until the name is edited; the field, which mounts as the dialog opens, starts as it.
  const [typed, setTyped] = useState<string | null>(null)
  const to = typed?.trim() ?? ''
  const close = () => {
    setTyped(null)
    onClose()
  }
  const renaming = useMutation({
    mutationFn: ({ name, to }: { name: string; to: string }) => commands.renameProject(name, to),
    onSuccess: async (_, { name, to }) => {
      useGallery.getState().rename(name, to)
      close()
      await refresh(projectKey, projectsKey)
    },
  })
  const renamable = project !== null && to !== '' && to !== project && !renaming.isPending

  const rename = (event: FormEvent) => {
    event.preventDefault()
    if (renamable) renaming.mutate({ name: project, to })
  }

  return (
    <Dialog
      open={project !== null}
      onOpenChange={(open) => !open && !renaming.isPending && close()}
    >
      <DialogContent className='sm:max-w-xs'>
        <form className='grid gap-4' onSubmit={rename}>
          <DialogHeader>
            <DialogTitle>{t('start.renameTitle')}</DialogTitle>
          </DialogHeader>
          <Input
            defaultValue={project ?? ''}
            onChange={(event) => setTyped(event.target.value)}
            onFocus={(event) => event.currentTarget.select()}
            aria-label={t('start.projectName')}
            autoComplete='off'
            disabled={renaming.isPending}
            className='h-9 text-[11px]'
          />
          <DialogFooter>
            <Button type='button' variant='outline' disabled={renaming.isPending} onClick={close}>
              {t('common.cancel')}
            </Button>
            <Button type='submit' disabled={!renamable}>
              {t('start.renameAction')}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
