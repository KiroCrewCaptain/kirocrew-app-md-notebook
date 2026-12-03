/**
 * The committed bundle in a page with no `process` global, which is what the
 * dashboard is. Vite's library mode leaves a bundled dependency's
 * `process.env.NODE_ENV` in place unless `vite.config.ts` defines it, and
 * framer-motion reads it while rendering the sync button's loading dots (#10).
 *
 * These tests import `dist/index.mjs`, not the sources: the sources resolve
 * framer-motion from node_modules, where Node always has a `process`.
 */

import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import type { ComponentType } from 'react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, act } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

const BUNDLE = join(__dirname, '..', 'dist', 'index.mjs')

const VAULT = {
  id: 'v1',
  name: 'Notebook',
  repo: '',
  branch: 'main',
  localPath: '/home/u/notes',
  readOnly: false,
  localOnly: true,
}

/** Backend replies by path; `/commit` and `/sync` never settle, so the loading state holds. */
function reply(path: string): Promise<Response> {
  const json = (body: unknown) => Promise.resolve(new Response(JSON.stringify(body), { status: 200 }))
  if (path.startsWith('/health')) return json({ ok: true, features: ['localOnly'] })
  if (path.startsWith('/vaults')) return json({ vaults: [VAULT], hasPat: false, hasGhAuth: false })
  if (path.startsWith('/notes')) return json({ notes: [] })
  if (path.startsWith('/settings')) return json({ settings: { autoSync: false, autoSyncMins: 15 } })
  if (path.startsWith('/changes')) return json({ rev: 0, changed: [], watching: false })
  if (path.startsWith('/attachments')) return json({ folder: '', files: [] })
  if (path.startsWith('/commit') || path.startsWith('/sync')) return new Promise<Response>(() => undefined)
  return json({})
}

const PROCESS = Object.getOwnPropertyDescriptor(globalThis, 'process')

/** Run `fn` with `process` gone from the global scope, as in a browser. */
function withoutProcess(fn: () => void): void {
  if (!PROCESS) throw new Error('expected Node to define process')
  delete (globalThis as { process?: unknown }).process
  try {
    fn()
  } finally {
    Object.defineProperty(globalThis, 'process', PROCESS)
  }
}

/**
 * The dashboard serves a production react-query, which reads no `process`; the
 * development build installed here reads it on every `useQuery`. So the host's
 * hook gets `process` back for its own call, and only the bundle runs without it.
 */
function lendProcess<T>(fn: () => T): T {
  if ('process' in globalThis || !PROCESS) return fn()
  Object.defineProperty(globalThis, 'process', PROCESS)
  try {
    return fn()
  } finally {
    delete (globalThis as { process?: unknown }).process
  }
}

vi.mock('@tanstack/react-query', async importOriginal => {
  const actual = await importOriginal<typeof import('@tanstack/react-query')>()
  const useQuery = ((...args: Parameters<typeof actual.useQuery>) =>
    lendProcess(() => actual.useQuery(...args))) as typeof actual.useQuery
  return { ...actual, useQuery }
})

describe('the committed bundle without a process global', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', vi.fn((url: string) => reply(String(url).replace('/apps/md-notebook/api', ''))))
  })

  it('reads no process property', () => {
    // A free `process` (not `step.process`), read with `.` or `?.`.
    expect(readFileSync(BUNDLE, 'utf8').match(/(?<![.\w$])process\??\.[A-Za-z_$]/g)).toBeNull()
  })

  it('renders the Save locally loading dots without a ReferenceError', async () => {
    // The bundle ships no type declarations; its default export is the page.
    const { default: MdNotebookApp } = (await import('../dist/index.mjs' as string)) as {
      default: ComponentType
    }
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const errors: unknown[] = []
    const onError = (e: ErrorEvent) => errors.push(e.error)
    window.addEventListener('error', onError)
    try {
      await act(async () => {
        render(
          <QueryClientProvider client={client}>
            <MdNotebookApp />
          </QueryClientProvider>,
        )
      })
      const button = await screen.findByRole('button', { name: /Save locally/ })

      // The click commits `syncing` synchronously inside act, so the dots render
      // before `process` comes back.
      withoutProcess(() => fireEvent.click(button))

      expect(errors).toEqual([])
      expect(button).toHaveAttribute('aria-busy', 'true')
      expect(button.querySelectorAll('span[aria-hidden] > span')).toHaveLength(3)
    } finally {
      window.removeEventListener('error', onError)
    }
  })
})
