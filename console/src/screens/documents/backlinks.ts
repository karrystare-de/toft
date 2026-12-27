// What links to a document, and what it links to, of the links of its artifact.
import type { Link } from '../artifacts/shapes'

export interface Backlink extends Link {
  /** How it links, but for `mentions`, which most do. */
  types: string[]
  /** Whether a text of its names this one. */
  isNamed: boolean
}
/** Each artifact that links here once, by its name; what was put away comes after the rest. */
export const backlinksOf = (links: readonly Link[]): Backlink[] => endsOf(links, '<-')
/** The same of those it links to. */
export const linkedFrom = (links: readonly Link[]): Backlink[] => endsOf(links, '->')
function endsOf(links: readonly Link[], direction: Link['direction']): Backlink[] {
  const by = new Map<string, Backlink>()
  for (const link of links) {
    if (link.direction !== direction) continue
    const one = by.get(link.id) ?? { ...link, types: [], isNamed: false }
    one.isNamed ||= link.type === 'mentions'
    if (link.type !== 'mentions' && !one.types.includes(link.type)) one.types.push(link.type)
    by.set(link.id, one)
  }
  const away = ({ status }: Link) => Number(status !== 'active')
  const order = new Intl.Collator(undefined, { numeric: true })
  return [...by.values()].sort((a, b) => away(a) - away(b) || order.compare(a.name || a.id, b.name || b.id))
}
