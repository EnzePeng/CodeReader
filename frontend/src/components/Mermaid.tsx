import { useEffect, useRef, useState } from 'react'

/**
 * Mermaid 本地渲染（零 CDN）：依赖经 npm 打包、动态 import 惰性加载，
 * 渲染失败时降级为源码文本，保证图表内容永远可见。
 */
let mermaidLoader: Promise<{ render: (id: string, code: string) => Promise<{ svg: string }> }> | null = null

function loadMermaid() {
  if (!mermaidLoader) {
    mermaidLoader = import('mermaid').then(mod => {
      const mermaid = mod.default
      mermaid.initialize({
        startOnLoad: false,
        securityLevel: 'strict',
        theme: 'dark',
        fontFamily: 'inherit',
      })
      return mermaid
    })
  }
  return mermaidLoader
}

let renderCounter = 0

export default function Mermaid({ code, ariaLabel }: { code: string; ariaLabel?: string }) {
  const [svg, setSvg] = useState('')
  const [failed, setFailed] = useState(false)
  const idRef = useRef('')

  useEffect(() => {
    if (!code.trim()) {
      setSvg('')
      setFailed(false)
      return
    }
    let cancelled = false
    const renderId = `cr-mmd-${++renderCounter}`
    loadMermaid()
      .then(mermaid => mermaid.render(renderId, code))
      .then(({ svg: rendered }) => {
        if (!cancelled) {
          setSvg(rendered)
          setFailed(false)
        }
      })
      .catch(() => {
        if (!cancelled) setFailed(true)
      })
    return () => { cancelled = true }
  }, [code])

  if (failed) {
    return <pre className="mermaid-fallback">{code}</pre>
  }
  if (!svg) {
    return <div className="mermaid-status" role="status">正在渲染图表…</div>
  }
  return (
    <div
      className="mermaid-figure"
      role="img"
      aria-label={ariaLabel ?? '图表'}
      dangerouslySetInnerHTML={{ __html: svg }}
    />
  )
}
