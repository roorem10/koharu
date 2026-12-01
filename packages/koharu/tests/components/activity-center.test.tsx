import { QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ActivityCenter } from '@/components/editor/ActivityCenter'
import { queryClient } from '@/lib/queries'
import { receiveDownload } from '@/lib/store'

const model = { id: 1, name: 'model.gguf', total: 6.8e9, state: 'Running' as const }

function second(completed: number) {
  act(() => receiveDownload({ ...model, completed }))
  act(() => void vi.advanceTimersByTime(1000))
}

describe('a download under way', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it('says how fast it goes, and that it waits once nothing arrives', () => {
    receiveDownload({ ...model, completed: 1.4e9 })
    render(
      <QueryClientProvider client={queryClient}>
        <ActivityCenter />
      </QueryClientProvider>,
    )
    expect(screen.getByText('1.4 GB of 6.8 GB')).toBeInTheDocument()

    second(1.4e9 + 3.2e6)
    second(1.4e9 + 6.4e6)
    expect(screen.getByText('3.2 MB/s')).toBeInTheDocument()
    expect(screen.getByText('about 28 min left')).toBeInTheDocument()

    for (let idle = 0; idle < 3; idle++) second(1.4e9 + 6.4e6)
    expect(screen.getByText('Waiting for the connection…')).toBeInTheDocument()
    expect(screen.queryByText('3.2 MB/s')).not.toBeInTheDocument()

    second(1.4e9 + 9.6e6)
    expect(screen.queryByText('Waiting for the connection…')).not.toBeInTheDocument()
  })

  it('says a runtime package is one, whatever its progress', () => {
    receiveDownload({
      id: 3,
      name: 'x86_64-pc-windows-msvc-cuda.tar.gz',
      completed: 0,
      total: 2e9,
      state: 'Running',
    })
    render(
      <QueryClientProvider client={queryClient}>
        <ActivityCenter />
      </QueryClientProvider>,
    )
    act(() => void vi.advanceTimersByTime(5000))
    expect(screen.getByText('Downloading runtime packages')).toBeInTheDocument()
    expect(screen.queryByText('Waiting for the connection…')).not.toBeInTheDocument()
  })

  it('shows a small file, such as a font, with its percentage alone', () => {
    receiveDownload({ id: 2, name: 'font.ttf', completed: 4e6, total: 16e6, state: 'Running' })
    render(
      <QueryClientProvider client={queryClient}>
        <ActivityCenter />
      </QueryClientProvider>,
    )
    act(() => void vi.advanceTimersByTime(5000))
    expect(screen.getByText('25%')).toBeInTheDocument()
    expect(screen.queryByText(/MB/)).not.toBeInTheDocument()
  })
})
