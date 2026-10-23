import { MutableRefObject, useEffect, useRef } from 'react'
import Editor from '@monaco-editor/react'
import { loader } from '@monaco-editor/react'
import * as monaco from 'monaco-editor/esm/vs/editor/editor.api'
import editorWorker from 'monaco-editor/esm/vs/editor/editor.worker?worker'
import 'monaco-editor/esm/vs/basic-languages/python/python.contribution'
import 'monaco-editor/esm/vs/basic-languages/markdown/markdown.contribution'
import 'monaco-editor/esm/vs/basic-languages/yaml/yaml.contribution'
import 'monaco-editor/esm/vs/basic-languages/sql/sql.contribution'
import 'monaco-editor/esm/vs/basic-languages/shell/shell.contribution'
import { FileInfo, LineRange } from '../types'
import { registerCodeReaderTheme } from '../monacoTheme'
import type { EditorViewState } from '../workspace'

// 本组件本身由 React.lazy 延迟加载；只有真正打开文件时才下载 Monaco 代码块。
;(self as any).MonacoEnvironment = { getWorker: () => new editorWorker() }
loader.config({ monaco })
registerCodeReaderTheme()

export interface CodePaneApi {
  revealRange: (startLine: number, endLine: number) => void
  getPosition: () => { line: number; column: number }
  getSelectedText: () => string
  clearSelection: () => void
  getViewState: () => EditorViewState
}

interface Props {
  projectId: string
  fileInfo: FileInfo
  initialView?: EditorViewState
  onViewChange: (view: EditorViewState) => void
  activeRange: LineRange | null
  onLineClick: (line: number) => void
  onSelection: (range: LineRange | null) => void
  onCursorPosition: (line: number, column: number) => void
  onNavigateRequest?: (kind: 'definition' | 'references', line: number, column: number) => void
  onHistoryRequest?: (direction: -1 | 1) => void
  apiRef: MutableRefObject<CodePaneApi | null>
  onReady?: () => void
}

export default function CodePane({
  projectId, fileInfo, initialView, onViewChange, activeRange, onLineClick, onSelection, onCursorPosition,
  onNavigateRequest, onHistoryRequest, apiRef, onReady,
}: Props) {
  const editorRef = useRef<monaco.editor.IStandaloneCodeEditor | null>(null)
  const decorRef = useRef<monaco.editor.IEditorDecorationsCollection | null>(null)
  // 用 ref 转发回调，避免 Monaco 事件闭包捕获旧值
  const cbRef = useRef({ onLineClick, onSelection, onCursorPosition, onNavigateRequest, onHistoryRequest, onViewChange, onReady })
  cbRef.current = { onLineClick, onSelection, onCursorPosition, onNavigateRequest, onHistoryRequest, onViewChange, onReady }

  const highlightRange = (range: LineRange | null) => {
    decorRef.current?.set(range ? [{
      range: new monaco.Range(range.start, 1, range.end, 1),
      options: { isWholeLine: true, className: 'seg-active-line', linesDecorationsClassName: 'seg-active-gutter' },
    }] : [])
  }

  const handleMount = (editor: monaco.editor.IStandaloneCodeEditor) => {
    editorRef.current = editor
    decorRef.current = editor.createDecorationsCollection([])
    const getViewState = (): EditorViewState => {
      const selected = editor.getSelection() ?? new monaco.Selection(1, 1, 1, 1)
      return { scrollTop: editor.getScrollTop(), scrollLeft: editor.getScrollLeft(), selection: {
        startLineNumber: selected.selectionStartLineNumber, startColumn: selected.selectionStartColumn,
        positionLineNumber: selected.positionLineNumber, positionColumn: selected.positionColumn,
      } }
    }
    const publishView = () => {
      const view = getViewState()
      const selected = editor.getSelection()
      cbRef.current.onViewChange(view)
      cbRef.current.onCursorPosition(view.selection.positionLineNumber, view.selection.positionColumn)
      cbRef.current.onSelection(selected && !selected.isEmpty()
        ? { start: selected.startLineNumber, end: selected.endLineNumber } : null)
    }
    apiRef.current = {
      revealRange: (s: number, e: number) => {
        editor.setSelection(new monaco.Range(s, 1, Math.max(s, e), 1))
        editor.revealRangeNearTop(new monaco.Range(s, 1, Math.max(s, e), 1), monaco.editor.ScrollType.Smooth)
        publishView()
      },
      getPosition: () => {
        const position = editor.getPosition()
        return { line: position?.lineNumber ?? 1, column: position?.column ?? 1 }
      },
      getSelectedText: () => {
        const model = editor.getModel()
        const selection = editor.getSelection()
        if (!model || !selection || selection.isEmpty()) return ''
        return model.getValueInRange(selection)
      },
      clearSelection: () => {
        const selection = editor.getSelection()
        const position = selection?.getPosition() ?? editor.getPosition()
        if (position) {
          editor.setSelection(new monaco.Selection(
            position.lineNumber,
            position.column,
            position.lineNumber,
            position.column,
          ))
        }
        publishView()
      },
      getViewState,
    }
    if (initialView) {
      const saved = initialView.selection
      editor.setSelection(new monaco.Selection(saved.startLineNumber, saved.startColumn, saved.positionLineNumber, saved.positionColumn))
      editor.setScrollPosition({ scrollTop: initialView.scrollTop, scrollLeft: initialView.scrollLeft })
    }
    editor.onDidChangeCursorSelection(ev => {
      publishView()
      if (ev.source === 'api') return
      const sel = ev.selection
      if (sel.isEmpty()) cbRef.current.onLineClick(sel.startLineNumber)
    })
    editor.onDidScrollChange(() => cbRef.current.onViewChange(getViewState()))
    editor.onKeyDown(event => {
      const position = editor.getPosition()
      if (!position) return
      if (event.keyCode === monaco.KeyCode.F12) {
        event.preventDefault()
        event.stopPropagation()
        cbRef.current.onNavigateRequest?.(
          event.shiftKey ? 'references' : 'definition',
          position.lineNumber,
          position.column,
        )
      } else if (event.altKey && event.keyCode === monaco.KeyCode.LeftArrow) {
        event.preventDefault(); cbRef.current.onHistoryRequest?.(-1)
      } else if (event.altKey && event.keyCode === monaco.KeyCode.RightArrow) {
        event.preventDefault(); cbRef.current.onHistoryRequest?.(1)
      }
    })
    publishView()
    highlightRange(activeRange)
    cbRef.current.onReady?.()
  }

  useEffect(() => () => { apiRef.current = null }, [apiRef])

  useEffect(() => {
    highlightRange(activeRange)
  }, [activeRange, fileInfo.relative_path])

  return (
    <Editor
      height="100%"
      path={`file:///${encodeURIComponent(projectId)}/${fileInfo.relative_path.split('/').map(encodeURIComponent).join('/')}`}
      saveViewState={false}
      language={fileInfo.language}
      value={fileInfo.content}
      theme="codereader-dark"
      options={{
        readOnly: true,
        domReadOnly: true,
        fontSize: 13,
        lineHeight: 23,
        fontFamily: "'Cascadia Code', 'Cascadia Mono', Consolas, 'Courier New', monospace",
        fontLigatures: true,
        padding: { top: 18, bottom: 18 },
        minimap: { enabled: true, renderCharacters: false, maxColumn: 80 },
        scrollBeyondLastLine: false,
        renderLineHighlight: 'all',
        automaticLayout: true,
        folding: true,
        wordWrap: 'off',
        unicodeHighlight: { ambiguousCharacters: false, invisibleCharacters: false },
        stickyScroll: { enabled: false },
        contextmenu: false,
      }}
      onMount={handleMount}
    />
  )
}
