import * as monaco from 'monaco-editor/esm/vs/editor/editor.api'

// 自定义 Monaco 主题：与 styles.css 的设计 token 对齐（docs/ui-redesign.md §5.4）。
// 编辑器背景 = --bg-app(#101310)，使用薄荷绿强调色与克制的语法色，保持长时间阅读的清晰度。
let registered = false

export function registerCodeReaderTheme() {
  if (registered) return
  registered = true
  monaco.editor.defineTheme('codereader-dark', {
    base: 'vs-dark',
    inherit: true,
    rules: [
      { token: '', foreground: 'DDE7D6', background: '101310' },
      { token: 'comment', foreground: '7F9278', fontStyle: 'italic' },
      { token: 'keyword', foreground: 'C4F58A' },
      { token: 'string', foreground: 'B9D798' },
      { token: 'number', foreground: 'D6BD87' },
      { token: 'constant', foreground: 'D6BD87' },
      { token: 'type', foreground: '8AC5BD' },
      { token: 'class', foreground: '8AC5BD' },
      { token: 'function', foreground: 'B9B6DA' },
      { token: 'variable', foreground: 'DDE7D6' },
      { token: 'operator', foreground: '95A28C' },
      { token: 'delimiter', foreground: '95A28C' },
      { token: 'tag', foreground: 'D9A69A' },
      { token: 'attribute.name', foreground: 'D6BD87' },
      { token: 'regexp', foreground: 'B9D798' },
    ],
    colors: {
      'editor.background': '#101310',
      'editor.foreground': '#DDE7D6',
      'editor.lineHighlightBackground': '#FFFFFF06',
      'editor.selectionBackground': '#C4F58A2E',
      'editor.inactiveSelectionBackground': '#C4F58A17',
      'editorCursor.foreground': '#C4F58A',
      'editorLineNumber.foreground': '#53604C',
      'editorLineNumber.activeForeground': '#B2C3A3',
      /* 新老版本 monaco 的缩进参考线 key 都写上，多余的会被忽略 */
      'editorIndentGuide.background': '#253020',
      'editorIndentGuide.activeBackground': '#3A4932',
      'editorIndentGuide.background1': '#253020',
      'editorIndentGuide.activeBackground1': '#3A4932',
      'editorGutter.background': '#101310',
      'editorWidget.background': '#191E19',
      'editorWidget.border': '#293128',
      'minimap.background': '#101310',
      'minimapSlider.background': '#FFFFFF0F',
      'minimapSlider.hoverBackground': '#FFFFFF1A',
      'minimapSlider.activeBackground': '#FFFFFF24',
      'scrollbarSlider.background': '#FFFFFF14',
      'scrollbarSlider.hoverBackground': '#FFFFFF22',
      'scrollbarSlider.activeBackground': '#FFFFFF2E',
      'editor.findMatchBackground': '#E8B45A40',
      'editor.findMatchHighlightBackground': '#E8B45A22',
      'editorBracketMatch.background': '#C4F58A22',
      'editorBracketMatch.border': '#C4F58A55',
      'editorOverviewRuler.border': '#00000000',
      'scrollbar.shadow': '#00000000',
    },
  })
}
