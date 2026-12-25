// The colour that each level goes by, wherever its sign is. Here are those of the light look, which the
// tab's icon has in both, as a browser's tabs don't follow toft; `style.css` has the two looks
// (`.tone-blue`), and tests/contrast.test.ts holds them together.
import { labelOf, type Level } from './levels'

/** A tenant's, by their names, in the order in which toft gives them. */
export const TONES = {
  blue: '#175cf7', brown: '#7a4200', teal: '#0d4f47', pink: '#b0108f', olive: '#786900', wine: '#520716', navy: '#161b48', slate: '#54586a',
} as const
export const COLOURS = Object.keys(TONES)
const FILLS: Readonly<Record<string, string>> = { ...TONES, personal: '#6b4fc0', global: '#5e6066' }

/** The level a sign is of: null is Global, and none is one that isn't there. */
export type Signed = Pick<Level, 'name' | 'colour'> | null | undefined
function nameOf(of: Signed): string | undefined {
  if (of === null) return 'global'
  if (!of || of.name === 'personal') return of?.name
  return COLOURS.find((colour) => colour === of.colour) ?? 'none' // a later toft's, which has none here
}
/** The class that gives what has it the level's colour (`--tone`). */
export const toneOf = (of: Signed): string => (nameOf(of) ? `tone-${nameOf(of)}` : '')

/** The tab's icon: the level's letter, white on its colour. toft's own for a level that isn't there,
 * or has a colour that this page doesn't know. */
export function iconOf(of: Signed): string {
  const fill = FILLS[nameOf(of) ?? '']
  if (of === undefined || !fill) return '/icon.svg'
  const letter = (of ? labelOf(of.name) : 'Global').charAt(0).toUpperCase()
  const svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
    + `<rect width="16" height="16" rx="4" fill="${fill}"/>`
    + `<text x="8" y="12" text-anchor="middle" font-family="system-ui, sans-serif" font-size="11" font-weight="700" fill="#fff">${letter}</text></svg>`
  return `data:image/svg+xml,${encodeURIComponent(svg)}`
}
export function showIcon(of: Signed): void {
  const link = document.querySelector<HTMLLinkElement>('link[rel=icon]')
    ?? document.head.appendChild(Object.assign(document.createElement('link'), { rel: 'icon' }))
  link.setAttribute('href', iconOf(of))
}
