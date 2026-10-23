import './RecentProjects.css'

interface RecentProject {
  path: string
  openedAt?: number
}

interface Props {
  recentProjects: RecentProject[]
  loading: boolean
  onOpenRecent: (path: string) => void
}

function FolderIcon() {
  return <svg viewBox="0 0 20 20" fill="none" aria-hidden="true"><path d="M2.5 6V4.8c0-.7.6-1.3 1.3-1.3h4l2 2h6.4c.7 0 1.3.6 1.3 1.3v8.4c0 .7-.6 1.3-1.3 1.3H3.8c-.7 0-1.3-.6-1.3-1.3V6Zm0 1.5h15" /></svg>
}

function openedDate(timestamp?: number): string | null {
  if (timestamp === undefined || !Number.isFinite(timestamp) || timestamp <= 0) return null
  const date = new Date(timestamp)
  if (Number.isNaN(date.getTime())) return null
  return date.toLocaleDateString('zh-CN', { year: 'numeric', month: '2-digit', day: '2-digit' })
}

export default function RecentProjects({ recentProjects, loading, onOpenRecent }: Props) {
  const projects = recentProjects.slice(0, 4)

  return (
    <section className="ws-recents" aria-labelledby="ws-recents-title">
      <header className="ws-recents-heading">
        <div><span className="ws-section-overline">PICK UP WHERE YOU LEFT OFF</span><h2 id="ws-recents-title">继续你的探索</h2></div>
        <span className="ws-recents-caption">最近打开 · 保存在本机</span>
      </header>
      {projects.length > 0 ? (
        <div className="ws-recent-grid">
          {projects.map(project => {
            const name = project.path.replace(/[\\/]+$/, '').split(/[\\/]/).pop() || project.path
            const date = openedDate(project.openedAt)
            return (
              <button key={project.path} className="ws-recent-card" disabled={loading}
                onClick={() => onOpenRecent(project.path)} title={project.path} aria-label={`打开最近项目 ${project.path}`}>
                <span className="ws-recent-icon"><FolderIcon /></span>
                <span className="ws-recent-copy"><strong>{name}</strong><span className="ws-recent-path">{project.path}</span>
                  <span className="ws-recent-meta">{date ? <time dateTime={new Date(project.openedAt!).toISOString()}>上次打开 {date}</time> : '本地项目'}<span className="ws-recent-action">继续阅读 ↗</span></span>
                </span>
              </button>
            )
          })}
        </div>
      ) : (
        <div className="ws-recents-empty"><span className="ws-recent-icon"><FolderIcon /></span><div><strong>下一次，从这里继续。</strong><p>打开一个本地项目后，这里会保留最近的阅读入口。</p></div><span className="ws-recents-empty-mark" aria-hidden="true">↗</span></div>
      )}
    </section>
  )
}
