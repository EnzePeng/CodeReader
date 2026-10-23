import { useRef, useState } from 'react'
import { ProjectSession } from '../types'
import RecentProjects from './RecentProjects'
import './WelcomeStudio.css'

interface Props {
  project: ProjectSession | null
  loading: boolean
  recentProjects: { path: string; openedAt?: number }[]
  onOpenRecent: (path: string) => void
  onOpenProject: () => void
  onOpenFile: () => void
  onBriefing: () => void
  onDiagnose: () => void
}

interface DemoSegment {
  title: string
  description: string
  start: number
  lines: string[]
  tag: string
}

const DEMO_FILES: { name: string; segments: DemoSegment[] }[] = [
  {
    name: 'pipeline.py',
    segments: [
      { title: '从源文件开始', description: '读取文件内容，保留完整的源码，作为后续结构解析与解读的共同输入。', start: 1, lines: ['def explain_file(path):', '    source = read_source(path)', ''], tag: 'SOURCE' },
      { title: '连接结构与上下文', description: '解析语法树，收集符号与引用关系。让局部代码始终放在完整的上下文里。', start: 4, lines: ['    tree = parse_source(source)', '    context = collect_context(tree)', ''], tag: 'CONTEXT' },
      { title: '让解释回到代码', description: '将源码与上下文一起交给解读流程。阅读解释时，可以随时定位对应代码。', start: 7, lines: ['    return explain(', '        source, context=context', '    )'], tag: 'INSIGHT' },
    ],
  },
  {
    name: 'context.py',
    segments: [
      { title: '识别代码中的符号', description: '从语法树中取出函数、类与变量，建立当前文件的结构索引。', start: 1, lines: ['def collect_context(tree):', '    symbols = tree.symbols()', ''], tag: 'SYMBOLS' },
      { title: '沿着引用找到关联', description: '遍历每个符号的引用关系，把分散的代码连接起来，补充阅读所需的上下文。', start: 4, lines: ['    links = [', '        node.references', '        for node in symbols', '    ]', ''], tag: 'RELATIONS' },
      { title: '组织可追溯的上下文', description: '将符号与关联关系封装为一个上下文对象，为后续的解释与导航提供依据。', start: 9, lines: ['    return Context(symbols, links)'], tag: 'CONTEXT' },
    ],
  },
]

function ArrowIcon({ diagonal = false }: { diagonal?: boolean }) {
  return <svg viewBox="0 0 20 20" fill="none" aria-hidden="true">
    {diagonal ? <path d="M5 15 15 5M5 5h10v10" /> : <path d="M4 10h12m-5-5 5 5-5 5" />}
  </svg>
}

function FolderIcon() {
  return <svg viewBox="0 0 20 20" fill="none" aria-hidden="true">
    <path d="M2.5 6V4.8c0-.7.6-1.3 1.3-1.3h4l2 2h6.4c.7 0 1.3.6 1.3 1.3v8.4c0 .7-.6 1.3-1.3 1.3H3.8c-.7 0-1.3-.6-1.3-1.3V6Z" />
    <path d="M2.5 7.5h15" />
  </svg>
}

function CodeLine({ text }: { text: string }) {
  const tokens = text.split(/(\b(?:def|return|for|in)\b|\b(?:explain_file|read_source|parse_source|collect_context|explain|Context)\b|\b(?:source|context|tree|symbols|links)\b)/g)
  return <>{tokens.map((token, index) => {
    const kind = /^(def|return|for|in)$/.test(token) ? 'keyword'
      : /^(explain_file|read_source|parse_source|collect_context|explain|Context)$/.test(token) ? 'function'
        : /^(source|context|tree|symbols|links)$/.test(token) ? 'variable' : 'plain'
    return <span className={`ws-token-${kind}`} key={index}>{token}</span>
  })}</>
}

function Constellation() {
  return (
    <div className="ws-constellation" aria-hidden="true">
      <svg className="ws-orbits" viewBox="0 0 420 290" fill="none">
        <defs>
          <radialGradient id="ws-orbit-glow">
            <stop stopColor="#c4f58a" stopOpacity=".10" />
            <stop offset="1" stopColor="#c4f58a" stopOpacity="0" />
          </radialGradient>
          <linearGradient id="ws-orbit-line" x1="60" y1="250" x2="370" y2="40" gradientUnits="userSpaceOnUse">
            <stop stopColor="#c4f58a" stopOpacity=".05" />
            <stop offset=".55" stopColor="#c4f58a" stopOpacity=".42" />
            <stop offset="1" stopColor="#c4f58a" stopOpacity=".08" />
          </linearGradient>
        </defs>
        <circle cx="215" cy="142" r="132" fill="url(#ws-orbit-glow)" />
        <ellipse cx="215" cy="142" rx="172" ry="72" transform="rotate(-25 215 142)" stroke="url(#ws-orbit-line)" />
        <ellipse cx="215" cy="142" rx="135" ry="112" transform="rotate(35 215 142)" stroke="#c4f58a" strokeOpacity=".09" strokeDasharray="3 5" />
        <circle cx="215" cy="142" r="72" stroke="#c4f58a" strokeOpacity=".09" />
        <path d="m107 86 108 56 110-54M215 142l70 81M215 142l-111 66" stroke="#b5c2aa" strokeOpacity=".21" strokeDasharray="3 5" />
        <path d="m101 204 114-62 109-51" stroke="#c4f58a" strokeOpacity=".25" />
        <circle className="ws-orbit-point" cx="164" cy="42" r="3" fill="#c4f58a" />
        <circle cx="353" cy="189" r="2.5" fill="#c4f58a" fillOpacity=".55" />
        <circle cx="75" cy="164" r="2" fill="#aab7a1" fillOpacity=".4" />
        <path d="M364 61v8m-4-4h8M54 235v6m-3-3h6" stroke="#94a389" strokeOpacity=".5" />
      </svg>
      <div className="ws-core-node">
        <svg viewBox="0 0 40 40" fill="none"><path d="m13 12-8 8 8 8m14-16 8 8-8 8M23 8l-6 24" /></svg>
      </div>
      <div className="ws-orbit-node ws-node-source"><span className="ws-node-symbol">{`{ }`}</span><span>source<span>原始代码</span></span><i /></div>
      <div className="ws-orbit-node ws-node-ast"><span className="ws-node-symbol">⌘</span><span>AST<span>结构索引</span></span><i /></div>
      <div className="ws-orbit-node ws-node-context"><span className="ws-node-symbol">↗</span><span>context<span>关联上下文</span></span><i /></div>
      <div className="ws-constellation-caption"><span /> EVERY INSIGHT, CONNECTED.</div>
    </div>
  )
}

export default function WelcomeStudio({ project, loading, recentProjects, onOpenRecent, onOpenProject, onOpenFile, onBriefing, onDiagnose }: Props) {
  const [fileIndex, setFileIndex] = useState(0)
  const [activeSegment, setActiveSegment] = useState(1)
  const previewRef = useRef<HTMLElement>(null)
  const firstTabRef = useRef<HTMLButtonElement>(null)
  const currentFile = DEMO_FILES[fileIndex]
  const indexedFiles = project?.index_status?.files_indexed

  const explore = () => {
    setFileIndex(0)
    setActiveSegment(1)
    previewRef.current?.scrollIntoView({ behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'nearest' })
    firstTabRef.current?.focus({ preventScroll: true })
  }

  return (
    <div className="ws-home">
      <div className="ws-home-inner">
        <div className="ws-location-row">
          <div className="ws-eyebrow"><span className="ws-live-dot" /> WORKSPACE <span className="ws-eyebrow-divider">/</span> <span>LOCAL-FIRST</span></div>
          <span className="ws-private-label"><svg viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M8 1.8 13 4v3.7c0 2.6-2.3 4.7-5 6.5-2.7-1.8-5-3.9-5-6.5V4l5-2.2Z" /><path d="m5.8 7.8 1.5 1.5 3-3" /></svg> 你的代码，留在本机</span>
        </div>

        <section className="ws-hero" aria-labelledby="ws-welcome-title">
          <div className="ws-hero-copy">
            <p className="ws-hero-pretitle">{project ? 'WORKSPACE READY' : 'READ BEYOND THE LINES'}</p>
            <h1 id="ws-welcome-title">{project ? <><span className="ws-project-name" title={project.name}>{project.name}</span><span className="ws-title-accent">准备好，深入阅读。</span></> : <>让复杂代码，<br /><span className="ws-title-accent">清晰可读。</span></>}</h1>
            <p className="ws-hero-description">{project ? '从一个文件出发，连接结构、调用与上下文。让每一个理解，都有源码可循。' : '连接源码、结构与中文解读。跟随每一条线索，\n从看见代码，到真正理解代码。'}</p>
            <div className="ws-hero-actions">
              <button className="ws-button ws-button-primary" onClick={project ? onOpenFile : onOpenProject} disabled={loading}>
                <FolderIcon /><span>{loading ? '正在打开…' : project ? '开始阅读' : '打开项目'}</span><ArrowIcon />
              </button>
              <button className="ws-button ws-button-text" onClick={project ? onBriefing : explore}>
                {project ? '查看项目简报' : '体验交互示例'}<ArrowIcon diagonal />
              </button>
            </div>
            <div className="ws-hero-footnote">{project ? <><span className="ws-live-dot" />{project.index_status?.state === 'ready' ? `索引就绪${typeof indexedFiles === 'number' ? ` · ${indexedFiles} 个文件` : ''}` : project.index_status?.state === 'building' ? '正在建立项目索引' : '项目已打开'}<span className="ws-footnote-separator">/</span><span className="ws-project-path" title={project.root}>{project.root}</span></> : <><span className="ws-live-dot" /> 本地优先<span className="ws-footnote-separator">/</span>逐段阅读<span className="ws-footnote-separator">/</span>证据可追溯</>}</div>
          </div>
          <Constellation />
        </section>

        <RecentProjects recentProjects={recentProjects} loading={loading} onOpenRecent={onOpenRecent} />

        <div className="ws-content-grid">
          <section className="ws-preview" ref={previewRef} aria-labelledby="ws-preview-title">
            <header className="ws-section-header"><div><span className="ws-section-overline">A DIFFERENT WAY TO READ</span><h2 id="ws-preview-title">代码与理解，同步发生。</h2></div><span className="ws-demo-badge"><i />交互示例</span></header>
            <div className="ws-reader">
              <div className="ws-reader-toolbar">
                <div className="ws-file-tabs" role="tablist" aria-label="示例文件">
                  {DEMO_FILES.map((file, index) => <button key={file.name} id={`ws-file-tab-${index}`} ref={index === 0 ? firstTabRef : undefined} role="tab" aria-selected={index === fileIndex} aria-controls="ws-demo-panel" tabIndex={index === fileIndex ? 0 : -1} className={index === fileIndex ? 'active' : ''} onClick={() => { setFileIndex(index); setActiveSegment(1) }} onKeyDown={event => {
                    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
                    event.preventDefault()
                    const next = event.key === 'Home' ? 0 : event.key === 'End' ? DEMO_FILES.length - 1 : (fileIndex + 1) % DEMO_FILES.length
                    setFileIndex(next); setActiveSegment(1)
                    document.getElementById(`ws-file-tab-${next}`)?.focus()
                  }}><span className="ws-python-mark">py</span>{file.name}</button>)}
                </div>
                <span className="ws-reader-language">PYTHON</span>
              </div>
              <div className="ws-reader-body" role="tabpanel" id="ws-demo-panel" aria-labelledby={`ws-file-tab-${fileIndex}`}>
                <div className="ws-code-sample" aria-label={`${currentFile.name} 示例代码，点击代码块查看对应说明`}>
                  <div className="ws-code-caption"><span>源代码</span><span>READ ONLY</span></div>
                  {currentFile.segments.map((segment, index) => <button key={`${fileIndex}-${index}`} className={`ws-code-segment${activeSegment === index ? ' active' : ''}`} onClick={() => setActiveSegment(index)} aria-pressed={activeSegment === index} aria-label={`查看第 ${segment.start} 至 ${segment.start + segment.lines.length - 1} 行的说明`}>
                    {segment.lines.map((line, lineIndex) => <span className="ws-code-line" key={lineIndex}><span className="ws-line-number" aria-hidden="true">{segment.start + lineIndex}</span><code><CodeLine text={line || ' '} /></code></span>)}
                  </button>)}
                  <div className="ws-code-bottom"><span className="ws-code-branch"><svg viewBox="0 0 16 16" fill="none" aria-hidden="true"><circle cx="4" cy="3" r="1.5" /><circle cx="4" cy="13" r="1.5" /><circle cx="12" cy="4" r="1.5" /><path d="M4 4.5v7m8-6V7c0 2-2 3-4 3H4" /></svg> example</span><span>UTF-8</span></div>
                </div>
                <div className="ws-explanation-sample" aria-label="示例代码说明">
                  <div className="ws-code-caption"><span><svg viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="m8 1 1.7 5.3L15 8l-5.3 1.7L8 15l-1.7-5.3L1 8l5.3-1.7L8 1Z" /></svg>清晰标注</span><span>03 SEGMENTS</span></div>
                  {currentFile.segments.map((segment, index) => <button key={`${fileIndex}-${index}`} className={`ws-explanation${activeSegment === index ? ' active' : ''}`} onClick={() => setActiveSegment(index)} aria-pressed={activeSegment === index}>
                    <span className="ws-explanation-top"><span className="ws-explanation-index">0{index + 1}</span><strong>{segment.title}</strong><span className="ws-line-badge">L{segment.start}{segment.lines.length > 1 ? `–${segment.start + segment.lines.length - 1}` : ''}</span></span>
                    <span className="ws-explanation-detail">{segment.description}</span>
                    {activeSegment === index && <span className="ws-explanation-tag"><i />{segment.tag}<span>已关联源码 ↗</span></span>}
                  </button>)}
                </div>
              </div>
              <footer className="ws-reader-footer"><span><span className="ws-linked-dots" aria-hidden="true">↔</span> 点击代码块或说明，体验双向定位</span><span>本地静态示例 · 无需模型</span></footer>
            </div>
          </section>

          <aside className="ws-quickstart" aria-labelledby="ws-quickstart-title">
            <header className="ws-section-header"><div><span className="ws-section-overline">YOUR NEXT STEP</span><h2 id="ws-quickstart-title">从这里开始</h2></div><span className="ws-step-count">01 — 03</span></header>
            <div className="ws-next-steps">
              <button className="ws-next-step" onClick={project ? onOpenFile : onOpenProject} disabled={loading}><span className="ws-step-icon"><FolderIcon /></span><span className="ws-step-copy"><strong>{project ? '打开一个文件' : '连接你的项目'}</strong><span>{project ? '从熟悉的入口，走向完整上下文' : '选择本地目录，建立代码工作区'}</span></span><ArrowIcon /></button>
              <button className="ws-next-step" onClick={project ? onBriefing : explore}><span className="ws-step-icon"><svg viewBox="0 0 20 20" fill="none" aria-hidden="true"><rect x="3" y="3" width="14" height="14" rx="2" /><path d="M7 3v14m3-10h4m-4 3h4m-4 3h2" /></svg></span><span className="ws-step-copy"><strong>{project ? '建立全局视角' : '找到阅读节奏'}</strong><span>{project ? '用项目简报梳理入口与模块' : '体验源码与中文说明的双向关联'}</span></span><ArrowIcon /></button>
              <button className="ws-next-step" onClick={project ? onDiagnose : onOpenProject} disabled={loading}><span className="ws-step-icon"><svg viewBox="0 0 20 20" fill="none" aria-hidden="true"><path d="M17 9.4c0 3.5-3.1 6.2-7 6.2H6l-3 2v-5a5.8 5.8 0 0 1-1-3.2c0-3.5 3.4-6.4 7.5-6.4S17 5.9 17 9.4Z" /><path d="M6 8h7m-7 3h4" /></svg></span><span className="ws-step-copy"><strong>带着问题深入</strong><span>{project ? '围绕项目追问，回到具体证据' : '打开项目后，开始你的代码探索'}</span></span><ArrowIcon /></button>
            </div>
            <div className="ws-shortcuts"><div className="ws-shortcuts-title"><span>保持专注，交给快捷键</span><svg viewBox="0 0 20 20" fill="none" aria-hidden="true"><rect x="2" y="5" width="16" height="11" rx="2" /><path d="M5 8h1m3 0h1m3 0h1M5 11h1m3 0h1m3 0h1m-8 2h8" /></svg></div><div><span>快速打开文件</span><kbd>Ctrl <b>P</b></kbd></div><div><span>切换项目导航</span><kbd>Ctrl <b>B</b></kbd></div><div><span>定位代码符号</span><kbd>Ctrl <b>⇧ O</b></kbd></div></div>
            <p className="ws-local-note"><span className="ws-live-dot" />用理解连接代码。所有阅读，从本地开始。</p>
          </aside>
        </div>
        <footer className="ws-home-footer"><span>CRAFTED FOR DEEP UNDERSTANDING</span><span>源码有据 · 理解有迹</span></footer>
      </div>
    </div>
  )
}
