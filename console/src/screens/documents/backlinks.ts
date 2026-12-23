// What links to a document, of the links of its artifact.
import type { Link } from '../artifacts/shapes'

export interface Backlink extends Link {
  /** How it links, but for `mentions`, which most do. */
  types: string[]
}
/** Each artifact that links here once, by its name; what was put away comes after the rest. */
export function backlinksOf(links: readonly Link[]): Backlink[] {
  const by = new Map<string, Backlink>()
  for (const link of links) {
    if (link.direction !== '<-') continue
    const one = by.get(link.id) ?? { ...link, types: [] }
    if (link.type !== 'mentions' && !one.types.includes(link.type)) one.types.push(link.type)
    by.set(link.id, one)
  }
  const away = ({ status }: Link) => Number(status !== 'active')
  const order = new Intl.Collator(undefined, { numeric: true })
  return [...by.values()].sort((a, b) => away(a) - away(b) || order.compare(a.name || a.id, b.name || b.id))
}
