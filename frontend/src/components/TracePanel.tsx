import { useCallback, useEffect, useRef, useState } from 'react'
import { streamJobSSE } from '../api'
import type { Evidence, TraceResult } from '../types'
import Mermaid from './Mermaid'

type Direction = 'downstream' | 'upstream'

const DIRECTION_LABEL: Record<Direction, string> = {
  downstream: '下游被调',
  upstream: '上游调用',
}

function jumpEvidence(path: string, line: number): Evidence {
  return { id: 'TRACE', path, start_line: line, end_line: line, relation: 'file' }
}

/** 与后端 tracer.trace_markdown 同构的确定性导出，全部数据来自已追踪结果。 */
function traceMarkdown(result: TraceResult, projectName: string): string {
  const title = result.start.qualified_name || result.start.name
  const lines: string[] = [
    `# ${projectName} · 调用链追踪：\`${title}\``,
    '',
    `- 方向：${DIRECTION_LABEL[result.direction]}`,
    `- 起点：\`${result.start.path}:${result.start.start_line}\``,
    '',
  ]
  if (result.mermaid) lines.push('```mermaid', result.mermaid, '```', '')
  lines.push('## 步骤', '')
  result.steps.forEach((step, index) => {
    const node = step.node
    lines.push(
      `${index + 1}. **\`${node.qualified_name || node.name}\`** — \`${node.path}:${node.start_line}-${node.end_line}\``)
    if (step.edge) {
      lines.push(`   - 调用点：\`${step.edge.call_path}:${step.edge.call_start_line}\``
        + `（表达式 \`${step.edge.callee_expr || '直接调用'}\`）`)
    }
    if (step.note) lines.push(`   - ${step.note}`)
  })
  if (result.possible_branches.length) {
    lines.push('', '## 可能的分支（索引无法唯一确定，未计入主链）', '')
    for (const branch of result.possible_branches) {
      lines.push(`- \`${branch.callee_name}\` 于 \`${branch.call_path}:${branch.call_line}\``
        + `（表达式 \`${branch.callee_expr || '直接调用'}\`）`)
    }
  }
  lines.push('', '---', '',
    '本调用链由 CodeReader 确定性索引遍历生成，每条边都对应真实源码位置。', '')
  return lines.join('\n')
}

export interface TracePanelProps {
  open: boolean
  projectId: string
  projectName: string
  relativePath: string
  anchorLine: number
  onClose: () => void
  onOpenEvidence: (evidence: Evidence) => void
}

export default function TracePanel({
  open,
  projectId,
  projectName,
  relativePath,
  anchorLine,
  onClose,
  onOpenEvidence,
}: TracePanelProps) {
  const [direction, setDirection] = useState<Direction>('downstream')
  const [result, setResult] = useState<TraceResult | null>(null)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState('')
  const [statusText, setStatusText] = useState('')
  const [activeStep, setActiveStep] = useState(0)
  const abortRef = useRef<AbortController | null>(null)
  const requestSeq = useRef(0)
  const wasOpenRef = useRef(false)

  const runTrace = useCallback((dir: Direction, refresh: boolean) => {
    if (!projectId || !relativePath) return
    abortRef.current?.abort()
    const controller = new AbortController()
    const seq = ++requestSeq.current
    abortRef.current = controller
    setRunning(true)
    setResult(null)
    setError('')
    setStatusText('正在解析起点符号…')
    streamJobSSE(
      `/api/projects/${encodeURIComponent(projectId)}/trace`,
      {
        relative_path: relativePath,
        line: anchorLine,
        symbol: null,
        direction: dir,
        refresh,
      },
      envelope => {
        if (seq !== requestSeq.current) return
        const payload = envelope.payload as Record<string, any>
        if (envelope.type === 'status') {
          setStatusText(String(payload.message ?? payload.state ?? ''))
        } else if (envelope.type === 'complete') {
          const value = payload.result
          if (value && typeof value === 'object') {
            setResult(value as TraceResult)
            setActiveStep(0)
          }
          abortRef.current = null
          setRunning(false)
          setStatusText('')
        } else if (envelope.type === 'cancelled') {
          abortRef.current = null
          setRunning(false)
          setStatusText('已停止')
        } else if (envelope.type === 'error') {
          abortRef.current = null
          setRunning(false)
          setStatusText('')
          setError(String(payload.message ?? '链路追踪失败'))
        }
      },
      controller.signal,
    )
      .catch(err => {
        if (seq !== requestSeq.current) return
        if ((err as Error).name === 'AbortError') return
        abortRef.current = null
        setRunning(false)
        setError(String((err as Error)?.message || err || '链路追踪失败'))
      })
  }, [anchorLine, projectId, relativePath])

  useEffect(() => {
    if (!open) return
    const handleKey = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      event.preventDefault()
      onClose()
    }
    window.addEventListener('keydown', handleKey)
    return () => window.removeEventListener('keydown', handleKey)
  }, [open, onClose])

  useEffect(() => {
    if (!open) {
      if (wasOpenRef.current) {
        ++requestSeq.current
        abortRef.current?.abort()
        abortRef.current = null
        setRunning(false)
        setStatusText('')
      }
      wasOpenRef.current = false
      return
    }
    if (!wasOpenRef.current) {
      setResult(null)
      setError('')
      setStatusText('')
      setActiveStep(0)
    }
    wasOpenRef.current = true
  }, [open])

  useEffect(() => () => {
    ++requestSeq.current
    abortRef.current?.abort()
  }, [])

  if (!open) return null

  const steps = result?.steps ?? []
  const current = steps[activeStep]

  const gotoStep = (index: number) => {
    const next = Math.max(0, Math.min(steps.length - 1, index))
    setActiveStep(next)
    const step = steps[next]
    if (step) onOpenEvidence(jumpEvidence(step.node.path, step.node.start_line))
  }

  const handleExport = () => {
    if (!result) return
    const blob = new Blob([traceMarkdown(result, projectName)],
      { type: 'text/markdown;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `调用链-${result.start.name}.md`
    link.click()
    URL.revokeObjectURL(url)
  }

  return (
    <div className="trace-drawer" role="dialog" aria-label="链路追踪">
      <div className="trace-head">
        <span>链路追踪</span>
        <span className="trace-tools">
          <button className="icon-btn" onClick={onClose} aria-label="关闭链路追踪">×</button>
        </span>
      </div>
      <div className="trace-ctx">
        <span className="chip chip-file" title={relativePath}>{relativePath.split('/').pop()}</span>
        <span className="trace-anchor">起点第 {anchorLine} 行</span>
        <div className="trace-direction" role="group" aria-label="追踪方向">
          {(['downstream', 'upstream'] as const).map(dir => (
            <button key={dir} aria-pressed={direction === dir}
              className={direction === dir ? 'active' : ''}
              disabled={running}
              onClick={() => { setDirection(dir); runTrace(dir, false) }}>
              {DIRECTION_LABEL[dir]}
            </button>
          ))}
        </div>
      </div>
      <div className="trace-toolbar">
        <button className="btn-sm" disabled={running || !relativePath}
          onClick={() => runTrace(direction, false)}>追踪</button>
        <button className="btn-sm" disabled={running}
          onClick={() => runTrace(direction, true)}>强制重算</button>
        <button className="btn-sm" disabled={!result} onClick={handleExport}>导出 Markdown</button>
        {result?.truncated && <span className="trace-warn">结果已达节点上限，链路被截断</span>}
      </div>
      <div className="trace-body">
        {running && <p className="trace-status" role="status">{statusText || '正在追踪…'}</p>}
        {error && <p className="trace-error" role="alert">{error}</p>}
        {!running && !error && !result && (
          <p className="trace-hint">
            从当前行所在的函数、方法或类出发，沿索引中已解析的调用边逐跳展开；
            每一步都可点击定位到真实代码行。
          </p>
        )}
        {result && (
          <>
            {result.mermaid && (
              <section className="trace-diagram">
                <Mermaid code={result.mermaid} ariaLabel="调用链时序图" />
              </section>
            )}
            {!!result.possible_branches.length && (
              <details className="trace-branches">
                <summary>可能的分支（{result.possible_branches.length}，索引无法唯一确定，未计入主链）</summary>
                <ul>
                  {result.possible_branches.map((branch, index) => (
                    <li key={index}>
                      <button type="button" className="trace-branch-link"
                        onClick={() => onOpenEvidence(
                          jumpEvidence(branch.call_path, branch.call_line))}>
                        <code>{branch.callee_name}</code> @ {branch.call_path}:{branch.call_line}
                      </button>
                    </li>
                  ))}
                </ul>
              </details>
            )}
            <div className="trace-steps-head">
              <span>追踪步骤（{steps.length}）</span>
              <span className="trace-nav">
                <button className="icon-btn" aria-label="上一步"
                  disabled={activeStep <= 0} onClick={() => gotoStep(activeStep - 1)}>←</button>
                <span className="trace-nav-pos">{Math.min(steps.length, activeStep + 1)}/{steps.length}</span>
                <button className="icon-btn" aria-label="下一步"
                  disabled={activeStep >= steps.length - 1} onClick={() => gotoStep(activeStep + 1)}>→</button>
              </span>
            </div>
            <ol className="trace-steps">
              {steps.map((step, index) => (
                <li key={`${step.node.symbol_id}-${index}`}
                  className={index === activeStep ? 'active' : ''}>
                  <button type="button" className="trace-step"
                    onClick={() => { setActiveStep(index); onOpenEvidence(
                      jumpEvidence(step.node.path, step.node.start_line)) }}>
                    <span className="trace-step-title">
                      <strong>{step.node.qualified_name || step.node.name}</strong>
                      <em>{step.node.path}:{step.node.start_line}</em>
                    </span>
                    {step.edge && (
                      <span className="trace-step-edge">
                        {step.edge.call_path}:{step.edge.call_start_line}
                        {step.edge.callee_expr ? ` · ${step.edge.callee_expr}` : ''}
                      </span>
                    )}
                    {step.note && <span className="trace-step-note">{step.note}</span>}
                  </button>
                </li>
              ))}
            </ol>
            {current && (
              <p className="trace-current" role="status">
                当前：{current.node.qualified_name || current.node.name}
                （{current.node.path}:{current.node.start_line}）
              </p>
            )}
          </>
        )}
      </div>
    </div>
  )
}
