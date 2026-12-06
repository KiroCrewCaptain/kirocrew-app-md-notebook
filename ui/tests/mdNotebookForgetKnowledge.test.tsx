/**
 * Removing a vault from Settings forgets the connection. A vault that was
 * indexed into the Knowledge library must leave it too: its source was
 * registered when Knowledge was switched on, and nothing else removes it, so
 * agents would keep finding notes of a vault the person removed.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { Vault } from '../src/types'

const api = {
  health: vi.fn(),
  listVaults: vi.fn(),
  forgetVault: vi.fn(),
  listNotes: vi.fn(),
  changes: vi.fn(),
  settings: vi.fn(),
}

vi.mock('../src/api', async () => {
  const actual = await vi.importActual<typeof import('../src/api')>('../src/api')
  return { ...actual, notesApi: api }
})

const FEATURES = ['createdAt', 'attach', 'changes', 'saveGuard', 'forget', 'pat', 'newNote',
  'move', 'duplicate', 'localOnly', 'autoCommit', 'trash', 'trashOpen', 'knowledge', 'pickFolder']
const SOURCE = 'src-9'

let store: Vault[]
let deletes: string[]
let deleteStatus: number
let calls: string[]

function vault(id: string, knowledge: boolean): Vault {
  return {
    id, name: `Notebook ${id}`, repo: 'you/notes', branch: 'main', localPath: `/srv/u/${id}`,
    readOnly: false, knowledge, knowledgeSourceId: knowledge ? SOURCE : null,
  }
}

beforeEach(() => {
  vi.clearAllMocks()
  localStorage.clear()
  deletes = []
  deleteStatus = 200
  calls = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: { method?: string }) => {
    if ((init?.method ?? 'GET') === 'DELETE') {
      deletes.push(url)
      calls.push('delete')
      return new Response(deleteStatus === 503 ? JSON.stringify({ error: 'knowledge is off' }) : '{}', { status: deleteStatus })
    }
    return new Response('{}', { status: 200 })
  }))
  api.health.mockResolvedValue({ ok: true, features: FEATURES })
  api.listVaults.mockImplementation(async () => ({ vaults: structuredClone(store), hasPat: false, hasGhAuth: false }))
  api.listNotes.mockResolvedValue({ notes: [] })
  api.changes.mockResolvedValue({ rev: 0, changed: [], watching: true })
  api.settings.mockResolvedValue({ settings: { autoSync: false, autoSyncMins: 10, lastSync: {} } })
  api.forgetVault.mockImplementation(async (id: string) => {
    calls.push('forget')
    store = store.filter(v => v.id !== id)
    return { ok: true }
  })
})

afterEach(() => {
  vi.unstubAllGlobals()
})

async function removeVaultOne() {
  const { default: MdNotebookPage } = await import('../src/MdNotebookPage')
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, refetchInterval: false } } })
  render(<QueryClientProvider client={qc}><MdNotebookPage /></QueryClientProvider>)
  await userEvent.click((await screen.findAllByRole('button', { name: 'Settings' }, { timeout: 5000 }))[0])
  await screen.findByText('Vaults, GitHub access and sync')
  await userEvent.click(screen.getAllByRole('button', { name: 'Remove' })[0])
  await userEvent.click(await screen.findByRole('button', { name: 'Remove it' }))
}

describe('removing a vault that is indexed into Knowledge', () => {
  it('removes its Knowledge source as well', async () => {
    store = [vault('v1', true), vault('v2', false)]
    await removeVaultOne()
    await waitFor(() => expect(api.forgetVault).toHaveBeenCalledWith('v1'))
    expect(deletes.some(u => u.endsWith(`/api/knowledge/sources/${SOURCE}`))).toBe(true)
    // The source goes first: a refused delete must leave the vault in place.
    expect(calls).toEqual(['delete', 'forget'])
  })

  it('still removes the vault when its Knowledge source is already gone', async () => {
    store = [vault('v1', true)]
    deleteStatus = 404
    await removeVaultOne()
    await waitFor(() => expect(api.forgetVault).toHaveBeenCalledWith('v1'))
    expect(calls).toEqual(['delete', 'forget'])
    expect(store).toEqual([])
  })

  it('removes no Knowledge source for a vault that was not indexed', async () => {
    store = [vault('v1', false), vault('v2', true)]
    await removeVaultOne()
    await waitFor(() => expect(api.forgetVault).toHaveBeenCalledWith('v1'))
    expect(deletes).toEqual([])
  })

  it('keeps the vault and says why when the Knowledge source cannot be removed', async () => {
    store = [vault('v1', true)]
    deleteStatus = 503
    await removeVaultOne()
    expect(await screen.findByText(/knowledge is off/)).toBeTruthy()
    expect(api.forgetVault).not.toHaveBeenCalled()
    expect(store.map(v => v.id)).toEqual(['v1'])
    expect(screen.getAllByText('Notebook v1').length).toBeGreaterThan(0)
  })
})
