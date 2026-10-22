import { useRef } from 'react'
import { useDialogFocus } from '../hooks'
import StudioIcon from './StudioIcon'

const shortcuts = [
  ['搜索项目文件', 'Ctrl P'], ['搜索项目符号', 'Ctrl Shift O'],
  ['展开 / 收起导航', 'Ctrl B'], ['跳转到定义', 'F12'],
  ['查找引用', 'Shift F12'], ['后退 / 前进', 'Alt ← / →'],
  ['代码 / 双栏 / 解读 / 简报', 'Ctrl Alt 1–4'],
]

export default function ShortcutDialog({ onClose }: { onClose: () => void }) {
  const ref = useRef<HTMLDivElement>(null)
  useDialogFocus(true, ref, onClose)
  return <div className="modal-mask" onMouseDown={event => { if (event.target === event.currentTarget) onClose() }}>
    <div className="modal studio-shortcuts" ref={ref} role="dialog" aria-modal="true" aria-labelledby="shortcuts-title" tabIndex={-1}>
      <div className="modal-head"><span id="shortcuts-title"><StudioIcon name="keyboard" /> 键盘快捷键</span>
        <button className="icon-btn" onClick={onClose} aria-label="关闭快捷键帮助">×</button></div>
      <p>让阅读保持连贯，让操作更快一步。</p>
      <dl>{shortcuts.map(([label, key]) => <div key={label}><dt>{label}</dt><dd><kbd>{key}</kbd></dd></div>)}</dl>
      <div className="modal-foot"><span>文件与符号导航需要先打开项目。</span><kbd>Esc 关闭</kbd></div>
    </div>
  </div>
}
