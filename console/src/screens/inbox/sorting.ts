// What the Inbox (screen 2) files a capture as: what the server suggests for it, until its reader
// picks something else; and what is said of it.
import { computed, onBeforeUnmount, shallowReactive } from 'vue'
import { awayFrom, nextAct, notice, tell } from '../../notices'
import { many, visible } from '../../text'
import { askBeforeLosing } from '../../unsaved'
import type { Capture, Sorted } from './shapes'

export const AT_ONCE = 100 // captures that one change takes: the server's own limit
/** Of several that are filed at once: each as it is suggested, and each as what it is. No kind is named
 * so. */
export const SUGGESTED = 'as suggested'
export const AS_IT_IS = 'as it is'

export interface Named { id: string; name: string }
/** What is picked for one that waits, or for several. */
export interface Pick {
  as: string
  initiative: Named | null
  /** What it is linked to besides. */
  about: Named | null
  /** What is said of one in place of what it says itself: as it is typed, `none` for no day. */
  title?: string
  due?: string
  tags?: string[]
}
export const pickOf = (one: Capture): Pick => ({
  as: one.suggested ?? one.kind, about: null,
  initiative: one.initiative_id ? { id: one.initiative_id, name: one.initiative ?? 'An initiative' } : null,
})
export const FOR_MANY: Pick = { as: SUGGESTED, initiative: null, about: null }

/** What was picked for each capture of a level, until it is filed: also while its reader is at another, or on
 * another page. It is in this page's memory alone, so the browser asks before it goes with words in it. */
const picked = shallowReactive(new Map<string, Map<string, Pick>>())
const hasWords = ({ title, due, tags }: Pick) => title !== undefined || due !== undefined || tags !== undefined
askBeforeLosing(() => [...picked.values()].some((all) => [...all.values()].some(hasWords)))
export function usePicks(level: string) {
  const its = () => picked.get(level) ?? new Map<string, Pick>()
  onBeforeUnmount(() => {
    if (notice.value?.failed || ![...its().values()].some(hasWords)) return
    tell('What you typed in the Inbox is kept, and not filed. It is there when you come back.', {
      act: nextAct('Discard', () => { picked.delete(level) }), on: awayFrom(level, 'what was typed in the Inbox is kept, and not filed.', 'It is there when you come back.'),
    })
  })
  return computed({ get: its, set: (all) => { picked.set(level, all) } })
}
/** For a test: a page that starts anew has none. */
export const forgetPicks = (): void => picked.clear()
/** What a pick asks of `inbox.sort`. */
export function asked({ as, initiative, about, title, due, tags }: Pick): Record<string, unknown> {
  return {
    ...(as === SUGGESTED ? { suggested: true } : as === AS_IT_IS ? {} : { as_: as }),
    ...(initiative ? { initiative: initiative.id } : {}), ...(about ? { about: about.id } : {}),
    ...(title === undefined ? {} : { title }), ...(due === undefined || as !== 'task' ? {} : { due }), ...(tags ? { tags: tags.length ? tags : [''] } : {}),
  }
}

/** Only a document can become another kind, or a task. */
export const canBeOther = ({ type }: Capture): boolean => type === 'document'

const PLACES: Record<string, string> = { task: 'Tasks', file: 'the Library' }
export const placeOf = (kind: string): string => PLACES[kind] ?? 'the knowledge base'
const AN = /^[aeiou]/i
export const a = (kind: string): string => (kind.endsWith('s') ? kind : `${AN.test(kind) ? 'an' : 'a'} ${kind}`)

const SHORT = 60 // characters of a title in a notice
const shortly = (name: string) => visible(name.length > SHORT ? `${name.slice(0, SHORT - 2).trimEnd()}…` : name)
/** Several by what they became: `8 as tasks, 2 as notes`. */
function byKind(kinds: readonly (string | null)[]): string {
  const counts = new Map<string, number>()
  for (const kind of kinds) if (kind) counts.set(kind, (counts.get(kind) ?? 0) + 1)
  const plural = (kind: string, count: number) => (count === 1 ? a(kind) : kind.endsWith('s') ? kind : `${kind.replace(/y$/, 'ie')}s`)
  return [...counts].sort(([, one], [, other]) => other - one).map(([kind, count]) => `${count} as ${plural(kind, count)}`).join(', ')
}
/** What was filed, for the notice; `where`: the level, as it is called. */
export function filed({ captures, changed }: Sorted, about: Named | null): string {
  const done = captures.filter((one) => one.changes)
  const [first] = done
  const link = about ? `, linked to ${shortly(about.name)}` : ''
  if (changed === 1 && first?.now) return `Filed as ${a(first.now)}${first.initiative ? ` in ${shortly(first.initiative)}` : ''}${link}: ${shortly(first.name)} (inbox.sort)`
  return `Filed ${many(changed, 'capture')}: ${byKind(done.map((one) => one.now))}${link} (inbox.sort)`
}
export function deleted({ captures, changed }: Sorted): string {
  const done = captures.filter((one) => one.changes)
  const [first] = done
  const [dropped = 0, over = 0] = ['dropped', 'done'].map((what) => done.filter((one) => one.now === what).length)
  if (changed === 1 && first) return `${dropped ? 'Dropped the task' : over ? 'Out of the Inbox, and still done' : 'Moved to the trash'}: ${shortly(first.name)} (inbox.delete)`
  const trashed = changed - dropped - over
  return `Deleted ${many(changed, 'capture')}: ${[trashed && `${trashed} in the trash`, dropped && `${many(dropped, 'task')} dropped`, over && `${many(over, 'task')} still done, only out of the Inbox`].filter(Boolean).join(', ')} (inbox.delete)`
}
/** What a dry run says of one. */
export function would({ was, now, initiative, why }: Sorted['captures'][number]): string {
  if (!now) return `stays: ${why ?? 'it can’t be filed so'}`
  return `${was === now ? `stays ${a(now)}` : `${was} → ${now}`}${initiative ? `, in ${visible(initiative)}` : ''}`
}
