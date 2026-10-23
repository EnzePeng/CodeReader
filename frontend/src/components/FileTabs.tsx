import { useLayoutEffect, useMemo, useRef, type KeyboardEvent } from 'react'
import StudioIcon from './StudioIcon'
import './FileTabs.css'

type FileTabsProps = {
  tabs: { path: string }[]
  activePath: string | null
  onSelect: (path: string) => void
  onClose: (path: string) => void
  loadingPath?: string | null
}

function tabLabels(tabs: FileTabsProps['tabs']) {
  const paths = tabs.map(({ path }) => ({ path, parts: path.replace(/\\/g, '/').split('/').filter(Boolean) }))
  return new Map(paths.map(({ path, parts }) => {
    const name = parts[parts.length - 1] || path
    const siblings = paths.filter((item) => item.parts[item.parts.length - 1] === name && item.path !== path)
    let parent = ''
    if (siblings.length) {
      let depth = 1
      while (depth < parts.length - 1 && siblings.some((item) =>
        item.parts.slice(-depth - 1, -1).join('/') === parts.slice(-depth - 1, -1).join('/'))) depth++
      parent = parts.slice(-depth - 1, -1).join('/') || '/'
    }
    return [path, { name, parent }] as const
  }))
}

export default function FileTabs({ tabs, activePath, onSelect, onClose, loadingPath }: FileTabsProps) {
  const stripRef = useRef<HTMLDivElement>(null)
  const tabRefs = useRef(new Map<string, HTMLButtonElement>())
  const pendingFocus = useRef<string | null>(null)
  const labels = useMemo(() => tabLabels(tabs), [tabs])
  const focusablePath = tabs.some((tab) => tab.path === activePath) ? activePath : tabs[0]?.path

  useLayoutEffect(() => {
    if (pendingFocus.current) {
      const target = tabRefs.current.get(pendingFocus.current)
      if (target) target.focus({ preventScroll: true })
      pendingFocus.current = null
    }
    const strip = stripRef.current
    const active = activePath ? tabRefs.current.get(activePath)?.parentElement : null
    if (!strip || !active) return
    const stripBounds = strip.getBoundingClientRect()
    const tabBounds = active.getBoundingClientRect()
    // Change only the tab strip's horizontal offset; scrollIntoView also moves the page.
    if (tabBounds.left < stripBounds.left) strip.scrollLeft += tabBounds.left - stripBounds.left
    else if (tabBounds.right > stripBounds.right) strip.scrollLeft += tabBounds.right - stripBounds.right
  }, [activePath, tabs])

  function closeTab(path: string) {
    const index = tabs.findIndex((tab) => tab.path === path)
    const neighbor = tabs[index + 1] || tabs[index - 1]
    // Closing a background file keeps the current reader selected and reachable.
    pendingFocus.current = path !== activePath && activePath ? activePath : neighbor?.path || null
    onClose(path)
  }

  function handleKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    let targetIndex: number
    switch (event.key) {
      case 'ArrowLeft': targetIndex = (index - 1 + tabs.length) % tabs.length; break
      case 'ArrowRight': targetIndex = (index + 1) % tabs.length; break
      case 'Home': targetIndex = 0; break
      case 'End': targetIndex = tabs.length - 1; break
      case 'Delete':
        event.preventDefault()
        closeTab(tabs[index].path)
        return
      default: return
    }
    event.preventDefault()
    const path = tabs[targetIndex].path
    tabRefs.current.get(path)?.focus({ preventScroll: true })
    onSelect(path)
  }

  if (!tabs.length) return null

  return <div className="file-tabs" role="tablist" aria-label="已打开的文件" aria-orientation="horizontal" ref={stripRef}>
    {tabs.map(({ path }, index) => {
      const label = labels.get(path)!
      const active = path === activePath
      const loading = path === loadingPath
      return <div className={`file-tab${active ? ' is-active' : ''}`} role="presentation" key={path}>
        <button
          type="button"
          role="tab"
          className="file-tab-select"
          aria-selected={active}
          aria-label={label.parent ? `${label.name}，${label.parent}` : label.name}
          aria-busy={loading || undefined}
          tabIndex={path === focusablePath ? 0 : -1}
          title={path}
          ref={(node) => { if (node) tabRefs.current.set(path, node); else tabRefs.current.delete(path) }}
          onClick={() => onSelect(path)}
          onKeyDown={(event) => handleKeyDown(event, index)}
        >
          <span className={`file-tab-icon${path.endsWith('.py') ? ' is-python' : ''}`}><StudioIcon name="code" /></span>
          <span className="file-tab-name">{label.name}</span>
          {label.parent && <span className="file-tab-parent">{label.parent}</span>}
          {loading && <span className="file-tab-loading" aria-hidden="true"><span />读取中</span>}
        </button>
        <button type="button" className="file-tab-close" aria-label={`关闭 ${path}`} title="关闭文件（Delete）"
          tabIndex={path === focusablePath ? 0 : -1} onClick={() => closeTab(path)}>
          <svg width="12" height="12" viewBox="0 0 12 12" fill="none" aria-hidden="true"><path d="m3 3 6 6m0-6-6 6" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" /></svg>
        </button>
      </div>
    })}
  </div>
}
