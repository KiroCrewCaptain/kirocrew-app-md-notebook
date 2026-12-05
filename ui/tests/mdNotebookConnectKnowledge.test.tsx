/**
 * A vault connected with "Sync to Kiro Crew knowledge" ticked must reach the
 * page as the record the backend keeps: with its Knowledge source id when
 * registration worked, and with Knowledge off when it did not. The attach and
 * clone replies carry the bare vault (no Knowledge fields), and the page keeps
 * whatever the connect form hands it, so a stale copy shows Knowledge off for
 * an indexed vault and leaves Settings no source id to remove.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { Vault } from '../src/types'

const api = {
  health: vi.fn(),
  listVaults: vi.fn(),
  cloneVault: vi.fn(),
  attachVault: vi.fn(),
  forgetVault: vi.fn(),
  setVaultKnowledge: vi.fn(),
  setPat: vi.fn(),
  pickFolder: vi.fn(),
  listNotes: vi.fn(),
  readNote: vi.fn(),
  saveNote: vi.fn(),
  sync: vi.fn(),
  commit: vi.fn(),
  openTrash: vi.fn(),
  search: vi.fn(),
  changes: vi.fn(),
  settings: vi.fn(),
  saveSettings: vi.fn(),
}

vi.mock('../src/api', async () => {
  const actual = await vi.importActual<typeof import('../src/api')>('../src/api')
  return { ...actual, notesApi: api }
})

const FEATURES = ['createdAt', 'attach', 'changes', 'saveGuard', 'forget', 'pat', 'newNote',
  'move', 'duplicate', 'localOnly', 'autoCommit', 'trash', 'trashOpen', 'knowledge', 'pickFolder']
const KNOW = 'Sync to Kiro Crew knowledge'
const SOURCE = 'src-9'

/** The backend's vault list, as `vaults.json` would hold it. */
let store: Vault[]
let registerStatus: number
/** Which `setVaultKnowledge` writes the backend refuses: the enable, the clear. */
let refuse: { on: boolean; off: boolean }
let deletes: string[]

function first(): Vault {
  return { id: 'v1', name: 'Notebook', repo: 'you/notes', branch: 'main', localPath: '/srv/u/notes', readOnly: false }
}

beforeEach(() => {
  vi.clearAllMocks()
  localStorage.clear()
  store = [first()]
  registerStatus = 200
  refuse = { on: false, off: false }
  deletes = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: { method?: string }) => {
    const method = init?.method ?? 'GET'
    if (method === 'DELETE') {
      deletes.push(url)
      return new Response('{}', { status: 200 })
    }
    if (url.endsWith('/api/knowledge/sources') && method === 'POST') {
      return registerStatus === 200
        ? new Response(JSON.stringify({ id: SOURCE, file_count: 2 }), { status: 200 })
        : new Response(JSON.stringify({ error: 'knowledge is off' }), { status: 503 })
    }
    return new Response('{}', { status: 200 }) // the confirm call
  }))
  api.health.mockResolvedValue({ ok: true, features: FEATURES })
  api.listVaults.mockImplementation(async () => ({ vaults: structuredClone(store), hasPat: false, hasGhAuth: false }))
  api.listNotes.mockResolvedValue({ notes: [] })
  api.changes.mockResolvedValue({ rev: 0, changed: [], watching: true })
  api.settings.mockResolvedValue({ settings: { autoSync: false, autoSyncMins: 10, lastSync: {} } })
  api.saveSettings.mockResolvedValue({ settings: { autoSync: false, autoSyncMins: 10, lastSync: {} } })
  // Backend behaviour (api_vault_attach, backend/server.py:694-700; clone is the
  // same at :635-641): it stores the vault with the flag the form sent and no
  // source id, and replies with the bare vault.
  api.attachVault.mockImplementation(async (p: { knowledge?: boolean }) => {
    const v: Vault = { id: 'v3', name: 'Third', repo: '', branch: 'main', localPath: '/srv/u/third', readOnly: false }
    store.push({ ...v, knowledge: !!p.knowledge, knowledgeSourceId: null })
    return { vault: structuredClone(v) }
  })
  // Backend behaviour (api_vault_knowledge): it replies with the stored record.
  api.setVaultKnowledge.mockImplementation(async (id: string, on: boolean, sourceId?: string) => {
    if (on ? refuse.on : refuse.off) throw new Error('backend refused')
    const v = store.find(x => x.id === id)!
    v.knowledge = on
    v.knowledgeSourceId = on ? (sourceId ?? v.knowledgeSourceId ?? null) : null
    return { vault: structuredClone(v) }
  })
})

afterEach(() => {
  vi.unstubAllGlobals()
})

async function connectThirdWithKnowledge() {
  const { default: MdNotebookPage } = await import('../src/MdNotebookPage')
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, refetchInterval: false } } })
  render(<QueryClientProvider client={qc}><MdNotebookPage /></QueryClientProvider>)
  await userEvent.click(await screen.findByRole('button', { name: 'Switch vault' }, { timeout: 5000 }))
  await userEvent.click(await screen.findByRole('button', { name: 'Connect a vault' }))
  await userEvent.click(await screen.findByRole('button', { name: 'Attach a folder' }))
  await userEvent.type(screen.getByRole('textbox', { name: 'Local folder' }), '/srv/u/third')
  await userEvent.click(screen.getByRole('switch', { name: KNOW }))
  await userEvent.click(screen.getByRole('button', { name: 'Attach folder' }))
  await waitFor(() => expect(api.listNotes).toHaveBeenCalledWith('v3'))
  await userEvent.click(screen.getAllByRole('button', { name: 'Settings' })[0])
  await screen.findByText('Vaults, GitHub access and sync')
}

function switchStates(): string[] {
  return screen.getAllByRole('switch', { name: KNOW }).map(s => s.getAttribute('aria-checked') ?? '')
}

/** What Settings should show: one switch per stored vault, on where the backend says so. */
function storedStates(): string[] {
  return store.map(v => String(Boolean(v.knowledge)))
}

describe('a vault connected with Knowledge sync ticked', () => {
  it('shows Knowledge on and can be removed from Knowledge in the same visit', async () => {
    await connectThirdWithKnowledge()
    expect(store.find(v => v.id === 'v3')?.knowledgeSourceId).toBe(SOURCE)
    expect(switchStates()).toEqual(storedStates())
    const on = screen.getAllByRole('switch', { name: KNOW }).find(s => s.getAttribute('aria-checked') === 'true')!
    await userEvent.click(on)
    expect(await screen.findByText('Removed from Knowledge.')).toBeTruthy()
    expect(deletes.some(u => u.endsWith(`/api/knowledge/sources/${SOURCE}`))).toBe(true)
  })

  it('shows Knowledge off in Settings when registering the source failed', async () => {
    registerStatus = 503
    await connectThirdWithKnowledge()
    expect(store.find(v => v.id === 'v3')?.knowledge).toBe(false)
    expect(switchStates()).toEqual(storedStates())
  })

  it('removes the registered source when recording it fails', async () => {
    refuse.on = true
    await connectThirdWithKnowledge()
    expect(deletes.some(u => u.endsWith(`/api/knowledge/sources/${SOURCE}`))).toBe(true)
    expect(store.find(v => v.id === 'v3')?.knowledge).toBe(false)
    expect(switchStates()).toEqual(storedStates())
  })

  it('still lists the vault when clearing the flag fails too', async () => {
    registerStatus = 503
    refuse.off = true
    await connectThirdWithKnowledge()
    // Nothing could be recorded, so the backend still holds the flag the form
    // sent; the page's copy reads off until it next reads the vault list.
    expect(screen.getAllByText('Third').length).toBeGreaterThan(0)
  })
})
