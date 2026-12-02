import type { TFunction } from 'i18next'

import type { Failure } from '@koharu/ipc/protocol'

import { general, notes } from './notes'

/** A failure as the interface says it: what happened, what to do about it when Koharu knows,
 * and the desktop's own message, which is the detail. */
export interface Explained {
  title: string
  fix: string | null
  message: string
}

/** `failure` in the interface's language: by the note for its message, else by its kind, else by
 * a general note, else titled `fallback` over the message itself. */
export function explain(failure: Failure, fallback: string, t: TFunction): Explained {
  const { kind, message } = failure
  // A message runs from what failed to why, so the note that matches last is the cause's.
  const known = (among: typeof notes) =>
    among.reduce<[number, (typeof notes)[number]?]>(
      (last, note) => {
        const index = message.search(note[0])
        return index > last[0] ? [index, note] : last
      },
      [-1],
    )[1]
  const [, note, fix] = known(notes) ?? (kind === 'other' ? known(general) : undefined) ?? []
  if (note) {
    return { title: t(`errors.note.${note}`), fix: fix ? t(`errors.fix.${fix}`) : '', message }
  }
  return kind === 'other'
    ? { title: fallback, fix: null, message }
    : { title: t(`errors.kind.${kind}.title`), fix: t(`errors.kind.${kind}.fix`), message }
}

/** What a command rejected with: the desktop's failure, or one of the interface's own errors. */
export function failureOf(error: unknown, t: TFunction): Failure {
  if (typeof error === 'object' && error !== null && 'kind' in error && 'message' in error) {
    return error as Failure
  }
  const message =
    error instanceof Error ? error.message : typeof error === 'string' ? error : t('errors.unknown')
  return { kind: 'other', message }
}
