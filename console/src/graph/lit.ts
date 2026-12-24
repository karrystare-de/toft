// What stands out of a picture, by the links of what is looked at.
import { type GraphLink, otherEnd } from './shapes'

/** What is as bright as ever; the rest is pale. */
export interface Lit { nodes: ReadonlySet<string>; links: ReadonlySet<string> }

/** `at` with its links and what they lead to; else those that were looked for by name (`matches`);
 * null when nothing is looked at, and all is bright. */
export function litOf(links: readonly GraphLink[], at: string | null, matches: ReadonlySet<string> | null): Lit | null {
  if (at !== null) {
    const its = links.filter((link) => otherEnd(link, at) !== null)
    return { nodes: new Set([at, ...its.map((link) => otherEnd(link, at) ?? at)]), links: new Set(its.map((link) => link.id)) }
  }
  return matches && { nodes: matches, links: new Set() }
}

/** How many links each artifact has in the picture. */
export function degreesOf(links: readonly GraphLink[]): ReadonlyMap<string, number> {
  const found = new Map<string, number>()
  for (const { source, target } of links) for (const end of [source, target]) found.set(end, (found.get(end) ?? 0) + 1)
  return found
}
