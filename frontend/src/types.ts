export interface Health {
  app_version: string
  model: string
  llama: { ready: boolean; phase: string; detail: string }
  /** 思考模式：enabled = 配置开关；supported = 当前模型是否为思考型 */
  thinking: { enabled: boolean; supported: boolean }
}

export interface FileEntry {
  name: string
  ext: string
  size: number
  is_code: boolean
}

export interface BrowseResult {
  path: string
  dirs: { name: string }[]
  files: FileEntry[]
}

export interface ProjectSession {
  project_id: string
  /** 仅用于显示；项目内 API 一律使用 project_id + relative_path。 */
  root: string
  name: string
  index_status?: IndexStatus
}

export interface IndexStatus {
  state: 'idle' | 'building' | 'ready' | 'error' | string
  message?: string
  files_indexed?: number
  files_total?: number
  updated_at?: number
  languages?: Record<string, number>
  parse_errors?: Record<string, string>
  skipped_files?: string[]
}

export interface FileInfo {
  /** 兼容字段也只包含项目内相对路径，绝不包含服务端绝对根目录。 */
  path?: string
  relative_path: string
  name: string
  language: string
  encoding: string
  line_count: number
  content: string
}

export interface OutlineNode {
  kind: string
  name: string
  start_line: number
  end_line: number
  children: OutlineNode[]
}

/** 解读模式：simple = 简单版（通俗概括），detailed = 逐行版 */
export type ExplainMode = 'simple' | 'detailed'

/** 解读范围：auto = 自动全部，manual = 手动选块 */
export type ScopeMode = 'auto' | 'manual'

/** 指定解读某一段（mode 缺省时用请求级全局模式） */
export interface ExplainTarget {
  id: string
  mode?: ExplainMode
}

export interface SegmentMeta {
  id: string
  kind: string
  title: string
  start_line: number
  end_line: number
  cached_simple: boolean
  cached_detailed: boolean
}

export interface Structure {
  path: string
  language: string
  strategy: string
  total_lines: number
  outline: OutlineNode[]
  segments: SegmentMeta[]
  overview_cached: boolean
}

export type SegStatus = 'idle' | 'streaming' | 'done' | 'cancelled' | 'error'

export interface SegState {
  meta: SegmentMeta
  text: string
  status: SegStatus
  cached: boolean
  /** 当前展示文本对应的解读模式；尚未生成过时为 null */
  mode: ExplainMode | null
  error?: string | null
}

export interface Evidence {
  id: string
  path: string
  start_line: number
  end_line: number
  content?: string
  source_hash?: string
  language?: string
  relation?: 'definition' | 'reference' | 'caller' | 'callee' | 'text' | 'file' | string
  symbol?: string
  score?: number
  metadata?: Record<string, unknown>
}

export interface ChatMsg {
  role: 'user' | 'assistant'
  content: string
  evidence?: Evidence[]
  warnings?: string[]
  status?: 'streaming' | 'done' | 'cancelled' | 'error'
}

export interface LineRange {
  start: number
  end: number
}

// ---------- 项目简报 ----------

export interface BriefingEntryPoint {
  path: string
  line: number
  kind: string
  label: string
}

export interface BriefingDirectory {
  path: string
  label: string
  file_count: number
  languages: Record<string, number>
}

export interface BriefingEdge {
  from: string
  to: string
  weight: number
}

export interface BriefingSymbol {
  name: string
  kind: string
  signature: string
  start_line: number
}

export interface BriefingCoreFile {
  path: string
  score: number
  resolved_inbound: number
  import_refs: number
  line_count: number
  symbols: BriefingSymbol[]
}

export interface BriefingReadingItem {
  path: string
  line: number
  label: string
  reason: string
}

export interface BriefingSkeleton {
  project: { total_files: number; languages: Record<string, number>; total_directories: number }
  entry_points: BriefingEntryPoint[]
  directories: BriefingDirectory[]
  module_edges: BriefingEdge[]
  module_graph_mermaid: string
  core_files: BriefingCoreFile[]
  reading_order: BriefingReadingItem[]
}

export type SummarySource = 'model' | 'deterministic' | 'cache' | string

export interface SummaryRecord {
  summary: string
  source: SummarySource
}

export interface BriefingPositioning {
  positioning: string
  overview: string
  mechanisms: string[]
  source?: SummarySource
}

export interface BriefingSummaryState {
  status: 'missing' | 'partial' | 'cached' | 'complete' | 'empty' | string
  model?: string
  thinking?: boolean
  generated_at?: number
}

export interface Briefing {
  signature: string
  skeleton: BriefingSkeleton
  prompt_version?: string
  summary_state: BriefingSummaryState
  files: Record<string, SummaryRecord>
  modules: Record<string, SummaryRecord>
  positioning: BriefingPositioning | null
}

// ---------- 链路追踪 ----------

export interface TraceNode {
  symbol_id: number
  name: string
  qualified_name: string
  kind: string
  signature: string
  path: string
  module: string
  start_line: number
  end_line: number
  hop: number
}

export interface TraceEdge {
  id: string
  from: number
  to: number
  from_name: string
  to_name: string
  call_path: string
  call_start_line: number
  call_end_line: number
  callee_expr: string
  confidence: number
}

export interface TraceBranch {
  from_symbol: string
  from_path: string
  callee_name: string
  callee_expr: string
  call_path: string
  call_line: number
}

export interface TraceStep {
  hop: number
  node: TraceNode
  edge: TraceEdge | null
  note: string
}

export interface TraceResult {
  start: {
    name: string
    qualified_name: string
    path: string
    start_line: number
    end_line: number
    kind: string
    signature: string
  }
  direction: 'downstream' | 'upstream'
  steps: TraceStep[]
  edges: TraceEdge[]
  possible_branches: TraceBranch[]
  truncated: boolean
  mermaid: string
  cached: boolean
}
