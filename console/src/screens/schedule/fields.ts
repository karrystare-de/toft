// The fields of an entry's form, as the server's params and as the draft that keeps them.
import type { Texts } from '../../drafts'
import { monthDay } from '../../days'
import type { Link } from '../artifacts/shapes'
import type { Kind, Whole } from './shapes'

export interface Fields {
  title: string
  kind: Kind
  /** As it is typed: `24 Dec 2026`, `fri`. */
  day: string
  at: string
  length: string
  all_day: boolean
  /** It takes no time. */
  free: boolean
  repeat: string
  /** What it is linked to as being about, by id. */
  about: string[]
  description: string
}
export type Params = Record<string, unknown>
/** What says when an entry is: what the server reads while it is typed. */
const WHEN = ['kind', 'day', 'at', 'length', 'all_day', 'free', 'repeat'] as const

/** A day as the form has it, with its year: it reads the same tomorrow. */
export const typedDay = (day: string): string => `${monthDay(day, day)} ${day.slice(0, 4)}`

/** What it is about: what its owner linked it to, and is still there. */
export const aboutOf = ({ links }: Pick<Whole, 'links'>): Link[] =>
  links.filter(({ direction, type, status }) => direction === '->' && type === 'related_to' && status !== 'missing')
export const fieldsOf = (one: Whole): Fields => ({
  title: one.title, kind: one.kind, day: typedDay(one.day), at: one.at ?? '', length: one.length ?? '', all_day: one.all_day, free: one.free, repeat: one.repeat ?? '',
  about: aboutOf(one).map(({ id }) => id), description: one.description,
})
const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b)

/** What is typed, as `schedule.create` takes it; or as `schedule.update` does, where the entry `was`
 * something: what is another now, and no more. */
export function paramsOf(now: Fields, was: Fields | null): Params {
  const isNew = (name: keyof Fields) => !was || !same(typeof now[name] === 'string' ? now[name].trim() : now[name], was[name])
  const timed = !now.all_day
  const lasts = now.kind !== 'deadline'
  const said: Params = {}
  if (isNew('title')) said.title = now.title.trim()
  if (isNew('kind')) said.kind = now.kind
  if (isNew('day')) said.day = now.day.trim()
  if (isNew('all_day') && (was || now.all_day)) said.all_day = now.all_day
  if (timed && (isNew('at') || was?.all_day)) said.at = now.at.trim()
  // a deadline has none, and whole days are counted in days. One that was emptied is sent so: the server
  // says that it is missing, where leaving it out would keep what it was
  const isOther = isNew('length') || was?.all_day !== now.all_day || (was.kind === 'deadline')
  if (lasts && isOther && (timed || now.length.trim())) said.length = now.length.trim()
  if (lasts && isNew('free') && (was || now.free)) said.free = now.free
  if (isNew('repeat') && (was || now.repeat)) said.repeat = now.repeat || 'none'
  if (isNew('about') && (was || now.about.length)) said.about = now.about
  if (isNew('description') && (was || now.description)) said.description = now.description
  return said
}
export const whenOf = (said: Params): Params => Object.fromEntries(Object.entries(said).filter(([name]) => (WHEN as readonly string[]).includes(name)))

/** What is typed as a draft keeps it: texts alone. `which`: the day of a series, or every one. */
export function textsOf(said: Params, now: Fields, which: { on?: string; every?: boolean }): Texts {
  const texts = Object.fromEntries(Object.keys(said).map((name) => {
    const typed = now[name as keyof Fields]
    return [name, typeof typed === 'boolean' ? (typed ? 'yes' : 'no') : typed]
  }))
  if (!Object.keys(texts).length) return {}
  return { ...texts, ...(which.on ? { on: which.on } : {}), ...(which.every ? { every: 'yes' } : {}) }
}
/** `was` with what a draft says in place of it. */
export function withTexts(was: Fields, texts: Texts): Fields {
  const all: Record<string, unknown> = { ...was }
  for (const [name, text] of Object.entries(texts)) if (name in was) all[name] = typeof all[name] === 'boolean' ? text === 'yes' : text
  return all as unknown as Fields
}
