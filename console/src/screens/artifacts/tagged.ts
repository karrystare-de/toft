// The tags that a field offers while one is typed. `perf` finds `oracle/performance`: a tag is found by how it
// begins, by how what is behind a `/` begins, or a word of it, in any case and without marks. One that nothing
// has any more is offered no more.
import { get, inLevel } from '../../api'
import { folded } from '../../marks'
import type { ArtifactCount } from './shapes'

export interface Known { tag: string; artifacts: number }

/** The tags there are in `level`, and in Personal beside it, whatever has them. */
export async function askTags(level: string): Promise<Known[]> {
  const { counts } = await get<{ counts: ArtifactCount[] }>(inLevel(level, 'artifacts', 'counts'), { level: 'all', status: 'all' })
  return counts.flatMap(({ filter, value, artifacts }) => (filter === 'tag' && value ? [{ tag: value, artifacts }] : []))
}

const bare = (typed: string): string => typed.trim().replace(/^#/, '').trim()
/** The tags of a field that takes several, with commas between them, as they were typed. */
export const tagsIn = (typed: string): string[] => [...new Set(typed.split(',').map(bare).filter(Boolean))]

/** Where in a field a tag is typed, and what of it. */
interface Part { from: number; to: number; typed: string }
/** All of a field that takes one. */
export const partAll = (text: string): Part => ({ from: 0, to: text.length, typed: bare(text) })
/** The one that the cursor `at` is in, in a field that takes several: from where to where, between two commas. */
export function partAt(text: string, at: number): Part {
  const from = text.lastIndexOf(',', at - 1) + 1
  const comma = text.indexOf(',', at)
  const to = comma < 0 ? text.length : comma
  return { from, to, typed: bare(text.slice(from, to)) }
}

const PARTS = /[/\s_-]/
/** How well a tag has what was typed: at its start, behind a `/`, at the start of a word; null when nowhere. */
function rankOf(tag: string, typed: string): number | null {
  if (!typed) return 0 // nothing is typed yet: it begins every tag
  const all = folded(tag)
  let best: number | null = null
  for (let at = all.indexOf(typed); at >= 0; at = all.indexOf(typed, at + 1)) {
    const before = all[at - 1]
    const rank = before === undefined ? 0 : before === '/' ? 1 : PARTS.test(before) ? 2 : null
    if (rank !== null && (best === null || rank < best)) best = rank
  }
  return best
}

const asCompared = (tag: string) => tag.normalize('NFC').toLowerCase()
const isSame = (one: string, other: string) => asCompared(one) === asCompared(other)
/** Those to offer for what is `typed`, the best first and then the most used; `had` are in the field already. */
export function offered(known: readonly Known[], typed: string, had: readonly string[]): string[] {
  const words = folded(typed)
  const ranked = known.flatMap((one) => {
    const rank = had.some((tag) => isSame(tag, one.tag)) ? null : rankOf(one.tag, words)
    return rank === null ? [] : [{ ...one, rank }]
  })
  return ranked.sort((a, b) => a.rank - b.rank || b.artifacts - a.artifacts || a.tag.localeCompare(b.tag)).map(({ tag }) => tag)
}

/** The text of a field with each tag as the level spells it: `Oracle` is the same one as `oracle`, and is not to
 * stand beside it. */
export function spelled(known: readonly Known[], text: string): string {
  const spell = (typed: string) => known.find(({ tag }) => isSame(tag, bare(typed)))?.tag
  return text.split(',').map((part) => {
    const its = spell(part)
    return its === undefined || its === bare(part) ? part : `${/^\s*/.exec(part)?.[0] ?? ''}${its}`
  }).join(',')
}
