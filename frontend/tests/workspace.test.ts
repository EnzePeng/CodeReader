import {
  clearWorkspace, projectKey, readRecentProjects, readWorkspace, rememberProject, saveWorkspace,
} from '../src/workspace'
import type { SavedWorkspace } from '../src/workspace'
import type { KeyValueStorage } from '../src/storage'

function assert(condition: unknown, message: string): asserts condition {
  if (!condition) throw new Error(message)
}

const values = new Map<string, string>()
const memory: KeyValueStorage = {
  getItem: key => values.get(key) ?? null,
  setItem: (key, value) => { values.set(key, value) },
  removeItem: key => { values.delete(key) },
}
const workspace: SavedWorkspace = {
  version: 1,
  root: 'C:\\Projects\\Reader',
  tabs: [{ path: 'src/main.ts', view: {
    scrollTop: 320.5,
    scrollLeft: 12,
    selection: { startLineNumber: 14, startColumn: 3, positionLineNumber: 17, positionColumn: 9 },
  } }],
  activePath: 'src/main.ts',
  homeVisible: true,
  mobileView: 'code',
}

assert(saveWorkspace(workspace, memory), 'valid workspace should save')
assert(JSON.stringify(readWorkspace(memory)) === JSON.stringify(workspace), 'workspace should round-trip')
clearWorkspace(memory)
assert(readWorkspace(memory) === null, 'workspace should be removable')

for (const malformed of ['{', 'null', '[]', '{}', JSON.stringify({ ...workspace, version: 2 }),
  JSON.stringify({ ...workspace, root: 'relative/project' }),
  JSON.stringify({ ...workspace, root: 'C:\\project\\..\\outside' }),
  JSON.stringify({ ...workspace, root: '//server' }), ' '.repeat(256_001)]) {
  values.set('cr_workspace_v1', malformed)
  assert(readWorkspace(memory) === null, 'malformed or unsupported snapshots should be ignored')
}

values.set('cr_workspace_v1', JSON.stringify({
  ...workspace,
  tabs: [null, { path: '../secret' }, { path: 'src/../secret' }, { path: '/secret' },
    { path: 'D:\\secret' }, { path: '\\\\server\\secret' }, { path: 'src\\main.ts' },
    { path: 'SRC/MAIN.TS' }, { path: 'src/second.ts' }, { path: 'src//third.ts' }],
  activePath: 'missing.ts',
}))
const recovered = readWorkspace(memory)
assert(recovered?.tabs.length === 2, 'unsafe and duplicate tabs should be dropped')
assert(recovered.tabs[0].path === 'src/main.ts', 'tab separators should normalize')
assert(recovered.activePath === 'src/main.ts', 'missing active tab should fall back to first valid tab')
values.set('cr_workspace_v1', JSON.stringify({ ...workspace, tabs: [{ path: '../unsafe' }] }))
assert(readWorkspace(memory)?.activePath === null, 'empty workspaces should have no active tab')

const oversized = { ...workspace, tabs: Array.from({ length: 80 }, (_, i) => ({ path: `src/${i}.ts` })) }
saveWorkspace(oversized, memory)
assert(readWorkspace(memory)?.tabs.length === 24, 'workspace tab count should be bounded')

saveWorkspace({
  ...workspace,
  source: 'private source marker', explanation: 'private model marker',
  tabs: [{ path: 'src/main.ts', source: 'private tab marker', view: {
    scrollTop: -20, scrollLeft: Infinity, editorModel: 'private editor marker',
    selection: { startLineNumber: -3, startColumn: NaN, positionLineNumber: 1e20, positionColumn: 8.8 },
  } }],
} as unknown as SavedWorkspace, memory)
const sanitized = readWorkspace(memory)!
const view = sanitized.tabs[0].view!
assert(view.scrollTop === 0 && view.scrollLeft === 0, 'invalid scrolling should clamp or reset')
assert(view.selection.startLineNumber === 1 && view.selection.startColumn === 1, 'positions must be positive and finite')
assert(view.selection.positionLineNumber === 10_000_000 && view.selection.positionColumn === 8,
  'positions must be bounded integers')
assert(!values.get('cr_workspace_v1')!.includes('private'), 'source and explanation fields must never be serialized')

assert(projectKey('C:\\Projects\\Reader\\') === projectKey('c:/projects/READER'), 'Windows roots should share an identity')
assert(projectKey('\\\\Server\\Share\\') === projectKey('//server/share'), 'UNC roots should share an identity')
assert(projectKey('/Users/Reader') !== projectKey('/users/reader'), 'POSIX roots remain case sensitive')
values.set('cr_recent_projects', JSON.stringify([
  { path: 'C:\\Projects\\Reader', source: 'private recent marker' },
  { path: 'c:/projects/reader/' }, { path: '/home/project', openedAt: 1234 },
  { path: '../invalid' }, { path: '/home/other', openedAt: 'invalid' },
]))
const migrated = readRecentProjects(memory)
assert(migrated.length === 3 && migrated[0].openedAt === undefined, 'legacy recents should migrate and deduplicate')
assert(migrated[1].openedAt === 1234 && migrated[2].openedAt === undefined, 'only valid timestamps survive')
const remembered = rememberProject('c:/PROJECTS/reader', memory)
assert(remembered.length === 3 && remembered[0].path === 'c:/PROJECTS/reader', 'reopening should move project to front')
assert(typeof remembered[0].openedAt === 'number', 'opening should record its timestamp')
assert(!values.get('cr_recent_projects')!.includes('private'), 'recent projects must contain only allowed fields')
for (let i = 0; i < 15; i++) rememberProject(`/home/project-${i}`, memory)
assert(readRecentProjects(memory).length === 10, 'recents should be bounded')
assert(rememberProject('relative/project', memory).length === 10, 'invalid project should not replace history')

const blocked: KeyValueStorage = {
  getItem: () => { throw new Error('disabled') },
  setItem: () => { throw new Error('quota') },
  removeItem: () => { throw new Error('disabled') },
}
assert(readWorkspace(blocked) === null && readRecentProjects(blocked).length === 0, 'disabled storage reads should be harmless')
assert(!saveWorkspace(workspace, blocked) && !saveWorkspace(workspace, null), 'quota and unavailable storage should report failure')
assert(rememberProject('/home/project', blocked).length === 1, 'recents should remain usable in memory after write failure')
clearWorkspace(blocked)
clearWorkspace(null)

globalThis.console.log('workspace tests passed')
