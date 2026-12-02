import type { TFunction } from 'i18next'

import type { Failure } from '@koharu/ipc/protocol'

/** A failure as the interface says it: what happened, what to do about it when its kind tells,
 * and the desktop's own message, which is the detail. */
export interface Explained {
  title: string
  fix: string | null
  message: string
}

/** `failure` in the interface's language, titled `fallback` when its kind says nothing more. */
export function explain(failure: Failure, fallback: string, t: TFunction): Explained {
  const { kind, message } = failure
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
