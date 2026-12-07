import { QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ActivityCenter, QuitDialog } from '@/components/editor/ActivityCenter'
import { queryClient } from '@/lib/queries'
import { receiveDownload, useKoharuStore } from '@/lib/store'
import translations from '@/public/locales/en-US/translation.json'

const nativeWindow = vi.hoisted(() => ({
  destroy: vi.fn(async () => undefined),
  onCloseRequested: vi.fn(
    async (_handler: (event: { preventDefault: () => void }) => void) => () => undefined,
  ),
}))

vi.mock('@tauri-apps/api/window', () => ({ getCurrentWindow: () => nativeWindow }))

const model = { id: 1, name: 'model.gguf', total: 6.8e9, state: 'Running' as const }
const waiting = translations.activity.waitingForConnection

function show() {
  render(
    <QueryClientProvider client={queryClient}>
      <ActivityCenter />
    </QueryClientProvider>,
  )
}

/** A second passes, in which each of `downloads` is told. */
function second(...downloads: Parameters<typeof receiveDownload>[0][]) {
  act(() => downloads.forEach(receiveDownload))
  act(() => void vi.advanceTimersByTime(1000))
}

describe('a download under way', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it('waits once nothing arrives, until bytes come again', () => {
    receiveDownload({ ...model, completed: 1.4e9 })
    show()
    let completed = 1.4e9

    second({ ...model, completed: (completed += 3.2e6) })
    expect(screen.queryByText(waiting)).not.toBeInTheDocument()

    for (let idle = 0; idle < 3; idle++) second()
    expect(screen.getByText(waiting)).toBeInTheDocument()

    second({ ...model, completed: (completed += 3.2e6) })
    expect(screen.queryByText(waiting)).not.toBeInTheDocument()
  })

  it('counts the last bytes of a file that finishes beside another', () => {
    const other = { id: 2, name: 'other.gguf', total: 1e9, state: 'Running' as const }
    receiveDownload({ ...model, completed: 0 })
    receiveDownload({ ...other, completed: 1e9 - 2e6 })
    show()
    second({ ...model, completed: 1e6 }, { ...other, completed: 1e9, state: 'Finished' })
    expect(screen.getByText('3.0 MB/s')).toBeInTheDocument()
  })
})

describe('closing the window', () => {
  it('asks while a run goes on, and Quit closes it', () => {
    render(
      <QueryClientProvider client={queryClient}>
        <QuitDialog />
      </QueryClientProvider>,
    )
    // With nothing going on, the window closes as it always did.
    expect(nativeWindow.onCloseRequested).not.toHaveBeenCalled()

    act(() =>
      useKoharuStore.setState({
        jobs: {
          '1': {
            id: 1,
            state: 'running',
            completed: 1,
            total: 4,
            stage: null,
            page: null,
            error: null,
            failed: [],
          },
        },
      }),
    )
    const [[close]] = nativeWindow.onCloseRequested.mock.calls
    const preventDefault = vi.fn()
    act(() => close({ preventDefault }))
    expect(preventDefault).toHaveBeenCalled()
    expect(screen.getByRole('alertdialog')).toHaveTextContent(translations.activity.processing)

    fireEvent.click(screen.getByRole('button', { name: translations.quit.quit }))
    expect(nativeWindow.destroy).toHaveBeenCalled()
  })
})
