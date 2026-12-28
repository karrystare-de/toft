// One change to many artifacts at once, or to many documents: what is sent for it, and what is said of what it
// did, or would do (`toft.artifacts.many` and `toft_docs.kinds_many`).
import { visible } from '../../text'
import { quoted } from '../initiatives/initiatives'
import { many } from '../tasks/tasks'
import { tagsIn } from './tagged'
import type { Row } from './ticks'

export type What = 'tag' | 'untag' | 'kind' | 'archive'
export type Noun = 'artifact' | 'document'
interface One {
  id: string
  /** Null for one that is gone. */
  name?: string | null
  title?: string | null
  was: string | null
  changes: boolean
  /** Why it is left as it is. */
  why: string | null
  tags?: string | null
  kind?: string | null
  status?: string | null
}
export interface Answer {
  changed: number
  unchanged: number
  left: number
  /** Those that were put on or taken off, as the level spells them. */
  tags?: string[]
  artifacts?: One[]
  documents?: One[]
}
export const linesOf = (answer: Answer): One[] => answer.artifacts ?? answer.documents ?? []

/** What is sent: each as its reader saw it, so that one that changed since is left. `to`: the tags or the kind. */
export function bodyOf(what: What, those: readonly Row[], to: string): object {
  const ids = those.map(({ id }) => id)
  const seen = Object.fromEntries(those.map(({ id, at }) => [id, at]))
  if (what === 'kind') return { docs: ids, seen, kind: to }
  return what === 'archive' ? { ids, seen } : { ids, seen, tags: tagsIn(to) }
}

const nameOf = (one: One): string => {
  const name = one.name ?? one.title ?? null
  return name === null ? 'one that is gone' : quoted(name)
}
const NAMED = 3 // of those that were left, in a notice

/** What a change came to, and which ones it left as they are: the server says only how many. */
export function saidOf(what: What, answer: Answer, noun: Noun, to: string): string {
  const lines = linesOf(answer)
  const changed = lines.filter((one) => one.changes)
  const them = changed.length === 1 && changed[0] ? nameOf(changed[0]) : many(changed.length, noun)
  const tags = (answer.tags ?? tagsIn(to)).map((tag) => `#${visible(tag)}`).join(', ')
  const said = {
    tag: `Tagged ${them} with ${tags} (artifacts.tag_many)`,
    untag: `Took ${tags} off ${them} (artifacts.untag_many)`,
    kind: `Changed the kind of ${them} to ${visible(to)} (docs.set_kind_many)`,
    archive: `Archived ${them} (artifacts.archive_many)`,
  }[what]
  const same = answer.unchanged && changed.length ? ` ${many(answer.unchanged, 'was so already', 'were so already')}.` : ''
  const left = lines.filter((one) => one.why)
  const more = left.length - NAMED
  const stay = left.length ? ` Left as ${left.length === 1 ? 'it is' : 'they are'}: ${left.slice(0, NAMED).map(nameOf).join(', ')}${more > 0 ? ` and ${more.toLocaleString('en')} more` : ''}.` : ''
  return `${changed.length ? said : 'Nothing changed'}.${same}${stay}`
}

const listOf = (value: string | null | undefined) => (value ? visible(value) : 'none')
/** What a change does to one of them, in the list of a dry run. */
export function saidOfOne(what: Exclude<What, 'archive'>, one: One): string {
  if (one.why) return `stays: ${one.why}`
  if (what === 'kind') return one.changes ? `${listOf(one.was)} → ${listOf(one.kind)}` : `stays: it is ${listOf(one.kind)} already`
  if (one.changes) return `${listOf(one.was)} → ${listOf(one.tags)}`
  return `stays: it has ${what === 'tag' ? 'them already' : 'none of them'}`
}
export const calledIn = (one: One): string => (one.name ?? one.title ?? null) === null ? 'One that is gone' : visible(one.name ?? one.title ?? '')
