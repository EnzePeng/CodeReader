import { useCallback, useEffect, useRef, useState } from 'react'
import {
  getJSON, projectBriefingExportUrl, projectBriefingUrl, streamJobSSE,
} from '../api'
import type {
  Briefing, BriefingCoreFile, Evidence, SummaryRecord,
} from '../types'
import Mermaid from './Mermaid'

interface Progress {
  done: number
  total: number
  message: string
}

const SOURCE_LABEL: Record<string, string> = {
  model: '模型摘要',
  deterministic: '索引摘要',
  cache: '缓存',
}

function sourceLabel(source: string | undefined): string {
  return SOURCE_LABEL[source ?? ''] ?? ''
}

function summaryText(record: SummaryRecord | undefined): string {
  return record?.summary ?? ''
}

function jumpEvidence(path: string, line: number): Evidence {
  return { id: 'BRIEF', path, start_line: line, end_line: line, relation: 'file' }
}

export interface BriefingPanelProps {
  projectId: string
  projectName: string
  onOpenEvidence: (evidence: Evidence) => void
}

export default function BriefingPanel({
  projectId,
  projectName,
  onOpenEvidence,
}: BriefingPanelProps) {
  const [briefing, setBriefing] = useState<Briefing | null>(null)
  const [loading, setLoading] = useState(false)
  const [loadError, setLoadError] = useState('')
  const [generating, setGenerating] = useState(false)
  const [progress, setProgress] = useState<Progress | null>(null)
  const [notice, setNotice] = useState('')
  const abortRef = useRef<AbortController | null>(null)
  const requestSeq = useRef(0)

  const loadBriefing = useCallback(async (id: string) => {
    const seq = ++requestSeq.current
    setLoading(true)
    setLoadError('')
    try {
      const value = await getJSON<Briefing>(projectBriefingUrl(id))
      if (seq === requestSeq.current) setBriefing(value)
    } catch (error) {
      if (seq === requestSeq.current) {
        setLoadError(String((error as Error)?.message || error || '简报加载失败'))
      }
    } finally {
      if (seq === requestSeq.current) setLoading(false)
    }
  }, [])

  useEffect(() => {
    ++requestSeq.current
    abortRef.current?.abort()
    abortRef.current = null
    setBriefing(null)
    setProgress(null)
    setNotice('')
    setGenerating(false)
    setLoadError('')
    if (projectId) void loadBriefing(projectId)
    return () => {
      ++requestSeq.current
      abortRef.current?.abort()
    }
  }, [projectId, loadBriefing])

  useEffect(() => {
    if (!notice) return
    const timer = window.setTimeout(() => setNotice(''), 3200)
    return () => window.clearTimeout(timer)
  }, [notice])

  const startGenerate = useCallback((force: boolean) => {
    if (!projectId || generating) return
    abortRef.current?.abort()
    const controller = new AbortController()
    const seq = ++requestSeq.current
    abortRef.current = controller
    setGenerating(true)
    setProgress({ done: 0, total: 0, message: '正在准备生成…' })
    setNotice('')
    setLoadError('')

    streamJobSSE(`${projectBriefingUrl(projectId)}/generate`, { force }, envelope => {
      if (seq !== requestSeq.current) return
      const payload = envelope.payload as Record<string, any>
      if (envelope.type === 'status') {
        if (payload.state === 'file_summary' && typeof payload.path === 'string') {
          setProgress({ done: Number(payload.index) || 0, total: Number(payload.total) || 0, message: '' })
          setBriefing(previous => previous
            ? {
              ...previous,
              files: {
                ...previous.files,
                [payload.path]: {
                  summary: String(payload.summary ?? ''),
                  source: String(payload.source ?? 'model'),
                },
              },
            }
            : previous)
        } else if (payload.state === 'module_summary' && typeof payload.dir === 'string') {
          setBriefing(previous => previous
            ? {
              ...previous,
              modules: {
                ...previous.modules,
                [payload.dir]: {
                  summary: String(payload.summary ?? ''),
                  source: String(payload.source ?? 'model'),
                },
              },
            }
            : previous)
        } else if (payload.message) {
          setProgress(previous => ({
            ...(previous ?? { done: 0, total: 0 }),
            message: String(payload.message),
          }))
        }
      } else if (envelope.type === 'complete') {
        const result = payload.result
        if (result && typeof result === 'object') setBriefing(result as Briefing)
        setProgress(null)
        setGenerating(false)
        abortRef.current = null
        setNotice('导读已就绪')
      } else if (envelope.type === 'cancelled') {
        setGenerating(false)
        setProgress(null)
        abortRef.current = null
        setNotice('已停止，当前进度已保存')
        void loadBriefing(projectId)
      } else if (envelope.type === 'error') {
        setGenerating(false)
        setProgress(null)
        abortRef.current = null
        setLoadError(String(payload.message ?? '简报生成失败'))
      }
    }, controller.signal)
      .catch(error => {
        if (seq !== requestSeq.current) return
        if ((error as Error).name === 'AbortError') return
        abortRef.current = null
        setGenerating(false)
        setProgress(null)
        setLoadError(String((error as Error)?.message || error || '简报生成失败'))
      })
  }, [generating, loadBriefing, projectId])

  const stopGenerate = useCallback(() => {
    ++requestSeq.current
    abortRef.current?.abort()
    abortRef.current = null
    setGenerating(false)
    setProgress(null)
  }, [])

  const skeleton = briefing?.skeleton
  const state = briefing?.summary_state?.status ?? 'missing'
  const canExport = !!briefing && !loading
  const hasSummaries = !!briefing && Object.keys(briefing.files).length > 0

  const generateLabel = state === 'missing' || state === 'empty'
    ? '生成导读'
    : hasSummaries ? '重新生成导读' : '生成导读'

  const renderCoreFile = (item: BriefingCoreFile) => {
    const record = briefing?.files?.[item.path]
    const firstLine = item.symbols[0]?.start_line ?? 1
    return (
      <li key={item.path} className="briefing-core-item">
        <button type="button" className="briefing-link briefing-core-head"
          onClick={() => onOpenEvidence(jumpEvidence(item.path, firstLine))}
          title={`${item.path}:${firstLine}`}>
          <strong>{item.path}</strong>
          <span className="briefing-core-stats">
            被 {item.resolved_inbound} 处调用 · {item.import_refs} 个文件导入
          </span>
        </button>
        {summaryText(record) && (
          <p className="briefing-summary">
            {summaryText(record)}
            {sourceLabel(record?.source) && (
              <em className="briefing-source">{sourceLabel(record?.source)}</em>
            )}
          </p>
        )}
        <div className="briefing-symbol-list">
          {item.symbols.slice(0, 5).map(symbol => (
            <button type="button" key={`${symbol.kind}-${symbol.name}-${symbol.start_line}`}
              className="briefing-link briefing-symbol"
              onClick={() => onOpenEvidence(jumpEvidence(item.path, symbol.start_line))}
              title={`${item.path}:${symbol.start_line}`}>
              <code>{symbol.signature || `${symbol.kind} ${symbol.name}`}</code>
            </button>
          ))}
        </div>
      </li>
    )
  }

  return (
    <div className="briefing">
      <header className="briefing-header">
        <div className="briefing-title">
          <span className="briefing-kicker">PROJECT BRIEFING</span>
          <h1>{projectName} · 项目简报</h1>
        </div>
        <div className="briefing-actions">
          {generating ? (
            <button type="button" className="btn-sm" onClick={stopGenerate}>停止</button>
          ) : (
            <button type="button" className="btn-sm briefing-generate"
              disabled={!projectId || loading}
              onClick={() => startGenerate(state !== 'missing' && state !== 'empty')}>
              {generateLabel}
            </button>
          )}
          <button type="button" className="btn-sm"
            disabled={!canExport}
            onClick={() => {
              const link = document.createElement('a')
              link.href = projectBriefingExportUrl(projectId)
              link.download = ''
              link.click()
            }}>
            导出 Markdown
          </button>
        </div>
      </header>

      {notice && <p className="briefing-notice" role="status">{notice}</p>}
      {loadError && (
        <p className="briefing-error" role="alert">
          {loadError}
          <button type="button" className="btn-sm" onClick={() => void loadBriefing(projectId)}>
            重试
          </button>
        </p>
      )}
      {progress && (
        <div className="briefing-progress" role="status">
          <div className="briefing-progress-bar">
            <i style={progress.total
              ? { width: `${Math.min(100, Math.round(progress.done / progress.total * 100))}%` }
              : { width: '12%' }} />
          </div>
          <span>
            {progress.message
              || (progress.total ? `正在生成第 ${progress.done}/${progress.total} 个文件摘要` : '')}
          </span>
        </div>
      )}

      {loading && !briefing && <p className="briefing-status" role="status">正在生成确定性骨架…</p>}

      {skeleton && (
        <div className="briefing-body">
          {briefing?.positioning && (
            <section className="briefing-card briefing-positioning">
              <p className="briefing-positioning-line">{briefing.positioning.positioning}</p>
              <p className="briefing-overview">{briefing.positioning.overview}</p>
              {!!briefing.positioning.mechanisms.length && (
                <ul className="briefing-mechanisms">
                  {briefing.positioning.mechanisms.map((item, index) => (
                    <li key={index}>{item}</li>
                  ))}
                </ul>
              )}
            </section>
          )}

          <section className="briefing-card">
            <h2>概览</h2>
            <ul className="briefing-meta">
              <li>文件总数：{skeleton.project.total_files}</li>
              <li>语言分布：{Object.entries(skeleton.project.languages)
                .map(([name, count]) => `${name} ×${count}`).join('、') || '（无）'}</li>
            </ul>
          </section>

          {!!skeleton.entry_points.length && (
            <section className="briefing-card">
              <h2>入口点</h2>
              <ul className="briefing-list">
                {skeleton.entry_points.map(entry => (
                  <li key={`${entry.path}-${entry.line}-${entry.kind}`}>
                    <button type="button" className="briefing-link"
                      onClick={() => onOpenEvidence(jumpEvidence(entry.path, entry.line))}>
                      <code>{entry.path}:{entry.line}</code>
                    </button>
                    <span> — {entry.label}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}

          <section className="briefing-card">
            <h2>目录导览</h2>
            <ul className="briefing-list briefing-dirs">
              {skeleton.directories.map(bucket => (
                <li key={bucket.path}>
                  <strong>{bucket.label}</strong>
                  <span className="briefing-dir-meta">（{bucket.file_count} 个文件）</span>
                  {summaryText(briefing?.modules?.[bucket.path]) && (
                    <p className="briefing-summary">
                      {summaryText(briefing?.modules?.[bucket.path])}
                      <em className="briefing-source">
                        {sourceLabel(briefing?.modules?.[bucket.path]?.source)}
                      </em>
                    </p>
                  )}
                </li>
              ))}
            </ul>
          </section>

          <section className="briefing-card">
            <h2>模块依赖</h2>
            {skeleton.module_graph_mermaid ? (
              <Mermaid code={skeleton.module_graph_mermaid} ariaLabel="模块依赖图" />
            ) : (
              <p className="briefing-empty">索引未发现跨目录导入关系。</p>
            )}
          </section>

          {!!skeleton.core_files.length && (
            <section className="briefing-card">
              <h2>核心抽象</h2>
              <p className="briefing-hint">按已解析调用边的入度与被导入次数排名（确定性计算）。</p>
              <ul className="briefing-core">{skeleton.core_files.map(renderCoreFile)}</ul>
            </section>
          )}

          {!!skeleton.reading_order.length && (
            <section className="briefing-card">
              <h2>建议阅读顺序</h2>
              <ol className="briefing-reading">
                {skeleton.reading_order.map(item => (
                  <li key={`${item.path}-${item.line}`}>
                    <button type="button" className="briefing-link"
                      onClick={() => onOpenEvidence(jumpEvidence(item.path, item.line))}>
                      <code>{item.path}:{item.line}</code>
                    </button>
                    <span> — {item.reason}</span>
                  </li>
                ))}
              </ol>
            </section>
          )}

          <footer className="briefing-footnote">
            简报由 CodeReader 生成：架构、排名与阅读顺序来自确定性索引，
            摘要基于索引事实并在模型不可用时降级为确定性文本。
          </footer>
        </div>
      )}
    </div>
  )
}
