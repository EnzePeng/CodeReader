import { readStored, removeStored, writeStored } from '../src/storage'

function assert(condition: unknown, message: string): asserts condition {
  if (!condition) throw new Error(message)
}

const values = new Map<string, string>()
const memory = {
  getItem: (key: string) => values.get(key) ?? null,
  setItem: (key: string, value: string) => { values.set(key, value) },
  removeItem: (key: string) => { values.delete(key) },
}
assert(writeStored('mode', 'detailed', memory), 'writable storage should succeed')
assert(readStored('mode', memory) === 'detailed', 'stored value should round-trip')
assert(removeStored('mode', memory), 'removal should succeed')
assert(readStored('mode', memory) === null, 'removed value should be absent')

const blocked = {
  getItem: (_key: string): string | null => { throw new Error('blocked') },
  setItem: (_key: string, _value: string): void => { throw new Error('blocked') },
  removeItem: (_key: string): void => { throw new Error('blocked') },
}
assert(readStored('mode', blocked) === null, 'blocked reads should degrade to null')
assert(!writeStored('mode', 'simple', blocked), 'blocked writes should be ignored')
assert(!removeStored('mode', blocked), 'blocked removal should be ignored')

globalThis.console.log('storage tests passed')
