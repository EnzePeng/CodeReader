import type { SVGProps } from 'react'

export type StudioIconName = 'home' | 'files' | 'search' | 'layers' | 'spark' | 'branch' | 'shield' | 'arrow' | 'keyboard' | 'code' | 'chevron'

const paths: Record<StudioIconName, string> = {
  home: 'M3 10 12 3l9 7M5 9v11h5v-6h4v6h5V9',
  files: 'M3 7V5a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z',
  search: 'm21 21-5-5M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0',
  layers: 'm12 3 10 5-10 5L2 8l10-5Zm-9 9 9 5 9-5M3 16l9 5 9-5',
  spark: 'm12 3 2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5L12 3Z',
  branch: 'M6 8v8m0-8a3 3 0 1 0 0-6 3 3 0 0 0 0 6Zm0 14a3 3 0 1 0 0-6 3 3 0 0 0 0 6Zm0-10h7a5 5 0 0 0 5-5m0 0a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z',
  shield: 'M12 3 3 7v5c0 5 9 9 9 9s9-4 9-9V7l-9-4Zm-4 9 3 3 5-6',
  arrow: 'M4 12h16m-6-6 6 6-6 6',
  keyboard: 'M4 5h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2Zm2 4h.01M10 9h.01M14 9h.01M18 9h.01M6 13h.01M10 13h.01M14 13h.01M18 13h.01M8 16h8',
  code: 'm8 6-6 6 6 6m8-12 6 6-6 6M14 3l-4 18',
  chevron: 'm9 5 7 7-7 7',
}

export default function StudioIcon({ name, ...props }: SVGProps<SVGSVGElement> & { name: StudioIconName }) {
  return <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" {...props}>
    <path d={paths[name]} />
  </svg>
}
