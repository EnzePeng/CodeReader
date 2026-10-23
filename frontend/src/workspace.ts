import { readStored, removeStored, writeStored } from './storage'
import type { KeyValueStorage } from './storage'

export type EditorViewState = {
  scrollTop: number
  scrollLeft: number
  selection: {
    startLineNumber: number
    startColumn: number
    positionLineNumber: number
    positionColumn: number
  }
}

export type WorkspaceTab = { path: string; view?: EditorViewState }

export type SavedWorkspace = {
  version: 1
  root: string
  tabs: WorkspaceTab[]
  activePath: string | null
  homeVisible: boolean
  mobileView: 'code' | 'explain'
}

export type RecentProject = { path: string; openedAt?: number }

const WORKSPACE_KEY = 'cr_workspace_v1'
const RECENTS_KEY = 'cr_recent_projects'
const MAX_TABS = 24
const MAX_RECENTS = 10
const MAX_PATH_LENGTH = 4096
const MAX_SNAPSHOT_LENGTH = 256_000
const MAX_POSITION = 10_000_000

function record(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function windowsPath(path: string): boolean {
  return /^[a-z]:[\\/]/i.test(path) || /^[\\/]{2}[^\\/]/.test(path)
}

/** Stable project identity without changing the path shown to the user. */
export function projectKey(root: string): string {
  let key = root.trim().replace(/\\/g, '/')
  key = key.replace(/\/+$/, '') || '/'
  return windowsPath(root.trim()) ? key.toLocaleLowerCase('en-US') : key
}

function absoluteRoot(value: unknown): string | null {
  if (typeof value !== 'string') return null
  const root = value.trim()
  if (!root || root.length > MAX_PATH_LENGTH || /[\u0000-\u001f\u007f]/.test(root)) return null
  if (!root.startsWith('/') && !windowsPath(root)) return null
  const normal = root.replace(/\\/g, '/')
  if (!normal.startsWith('/') && !/^[a-z]:\//i.test(normal)) return null
  if (normal.startsWith('//') && !/^\/\/[^/]+\/[^/]+(?:\/|$)/.test(normal)) return null
  if (normal.split('/').some(part => part === '.' || part === '..')) return null
  return root
}

function relativePath(value: unknown): string | null {
  if (typeof value !== 'string' || !value || value.length > MAX_PATH_LENGTH) return null
  const path = value.replace(/\\/g, '/')
  if (path.startsWith('/') || /[:\u0000-\u001f\u007f]/.test(path)) return null
  if (path.split('/').some(part => !part || part === '.' || part === '..')) return null
  return path
}

function boundedNumber(value: unknown, fallback: number, min: number, integer = false): number {
  if (typeof value !== 'number' || !Number.isFinite(value)) return fallback
  const result = Math.min(MAX_POSITION, Math.max(min, value))
  return integer ? Math.floor(result) : result
}

function cleanView(value: unknown): EditorViewState | undefined {
  if (!record(value)) return undefined
  const selection = record(value.selection) ? value.selection : {}
  return {
    scrollTop: boundedNumber(value.scrollTop, 0, 0),
    scrollLeft: boundedNumber(value.scrollLeft, 0, 0),
    selection: {
      startLineNumber: boundedNumber(selection.startLineNumber, 1, 1, true),
      startColumn: boundedNumber(selection.startColumn, 1, 1, true),
      positionLineNumber: boundedNumber(selection.positionLineNumber, 1, 1, true),
      positionColumn: boundedNumber(selection.positionColumn, 1, 1, true),
    },
  }
}

function cleanWorkspace(value: unknown): SavedWorkspace | null {
  if (!record(value) || value.version !== 1 || !Array.isArray(value.tabs)) return null
  const root = absoluteRoot(value.root)
  if (!root) return null
  const tabKey = (path: string) => windowsPath(root) ? path.toLocaleLowerCase('en-US') : path
  const seen = new Set<string>()
  const tabs: WorkspaceTab[] = []
  for (const item of value.tabs) {
    if (!record(item)) continue
    const path = relativePath(item.path)
    if (!path || seen.has(tabKey(path))) continue
    seen.add(tabKey(path))
    const view = cleanView(item.view)
    tabs.push(view ? { path, view } : { path })
    if (tabs.length === MAX_TABS) break
  }
  const requestedActive = relativePath(value.activePath)
  const activePath = (requestedActive && tabs.find(tab => tabKey(tab.path) === tabKey(requestedActive))?.path)
    || tabs[0]?.path || null
  return {
    version: 1,
    root,
    tabs,
    activePath,
    homeVisible: value.homeVisible === true,
    mobileView: value.mobileView === 'explain' ? 'explain' : 'code',
  }
}

function parseStored(key: string, storage?: KeyValueStorage | null): unknown {
  const raw = readStored(key, storage)
  if (!raw || raw.length > MAX_SNAPSHOT_LENGTH) return null
  try {
    return JSON.parse(raw) as unknown
  } catch {
    return null
  }
}

export function readWorkspace(storage?: KeyValueStorage | null): SavedWorkspace | null {
  return cleanWorkspace(parseStored(WORKSPACE_KEY, storage))
}

/** Persist only navigation and editor position, never source code or model output. */
export function saveWorkspace(value: SavedWorkspace, storage?: KeyValueStorage | null): boolean {
  const workspace = cleanWorkspace(value)
  return workspace !== null && writeStored(WORKSPACE_KEY, JSON.stringify(workspace), storage)
}

export function clearWorkspace(storage?: KeyValueStorage | null): void {
  removeStored(WORKSPACE_KEY, storage)
}

export function readRecentProjects(storage?: KeyValueStorage | null): RecentProject[] {
  const value = parseStored(RECENTS_KEY, storage)
  if (!Array.isArray(value)) return []
  const seen = new Set<string>()
  const recent: RecentProject[] = []
  for (const item of value) {
    if (!record(item)) continue
    const path = absoluteRoot(item.path)
    if (!path || seen.has(projectKey(path))) continue
    seen.add(projectKey(path))
    const openedAt = typeof item.openedAt === 'number' && Number.isFinite(item.openedAt) && item.openedAt >= 0
      ? item.openedAt : undefined
    recent.push(openedAt === undefined ? { path } : { path, openedAt })
    if (recent.length === MAX_RECENTS) break
  }
  return recent
}

export function rememberProject(root: string, storage?: KeyValueStorage | null): RecentProject[] {
  const recent = readRecentProjects(storage)
  const path = absoluteRoot(root)
  if (!path) return recent
  const next = [
    { path, openedAt: Date.now() },
    ...recent.filter(item => projectKey(item.path) !== projectKey(path)),
  ].slice(0, MAX_RECENTS)
  writeStored(RECENTS_KEY, JSON.stringify(next), storage)
  return next
}
