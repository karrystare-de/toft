// What is kept of the small forms (`forms.ts`) that show it no more, in the memory of the page that is open,
// and which of them are open: one that was refused goes back to where its reader is by then.
//
// Nothing that is typed hidden is ever in it, nor what run history does not keep: a form makes what is kept in
// one place (`bare`), by leaving those fields out of both sides.
import { computed, shallowReactive } from 'vue'
import type { Failure } from './api'
import { askBeforeLosing } from './unsaved'

/** What was typed in one form. */
export interface Kept<T extends object = object> {
  /** The same one wherever it goes, from form to form, from its first letter until it is done or thrown away. */
  id: symbol
  now: Partial<T>
  /** What the thing had as its reader began: never what was sent. */
  was: Partial<T>
  why: Failure | null
  lost: Lost
  /** What it went with that is no field of it, as the files that were refused: it goes by itself into no form
   * that has anything else in it. */
  with?: readonly string[]
}
const UNKEPT = { hidden: 'what is typed hidden', history: 'what run history does not keep' }
/** Why nothing of a field is ever kept. */
export type Unkept = keyof typeof UNKEPT
/** What was typed too, and is not in it: it went with what was `sent`, or it is `gone`. */
export type Lost = { how: 'sent' | 'gone'; what: readonly Unkept[] } | null
/** The same in a sentence, after what is there. */
export const butFor = (what: readonly Unkept[] = []): string => (what.length ? `, but for ${what.map((one) => UNKEPT[one]).join(' and ')}` : '')
/** One that was sent. `there`: what the page said of the thing then. */
export interface OnItsWay<T extends object = object> { id: symbol; one: Kept<T> | null; there: Partial<T> }
/** A form that is open. */
export interface Open {
  /** The one that it shows. */
  id: () => symbol
  /** Whether that one can go in by itself: nothing is typed there, and nothing else is in it. */
  isFree: (one: Kept) => boolean
  /** Whether it says what that one does, as one that was opened again while it was on its way. */
  shows: (one: Kept) => boolean
  put: (one: Kept) => void
  refuse: (why: Failure | null) => void
  saved: (sent: OnItsWay) => void
}

const places = shallowReactive(new Map<string, readonly Kept[]>())
const open = new Map<string, readonly Open[]>()
/** Of each form that was left and whose text is somewhere else, what was typed beside that and is not kept. */
const lacking = new Map<string, readonly Unkept[]>()
/** The forms that are open with something typed that nothing else keeps. */
export const typedNow = shallowReactive(new Set<Open>())
askBeforeLosing(() => typedNow.size > 0 || places.size > 0)

function set<Its>(all: Map<string, readonly Its[]>, key: string, its: readonly Its[]): void {
  if (its.length) all.set(key, its)
  else all.delete(key)
}
export const copy = <T>(of: T): T => JSON.parse(JSON.stringify(of)) as T
/** A field that is not there says nothing, as an empty one does. */
export const isSame = (one: unknown, other: unknown): boolean => JSON.stringify(one ?? '') === JSON.stringify(other ?? '')

type Fields = Record<string, unknown>
/** The fields of a form by their names, and one of a group as `settings.host`. */
export function fieldsOf<T extends object>(groups: readonly string[] = []) {
  const isGroup = (name: string) => groups.includes(name)
  /** What has the field, and what it is called there. */
  function placeIn(all: Partial<T>, field: string): [Fields, string] {
    const [group = '', ...part] = field.split('.')
    return isGroup(group) ? [((all as Fields)[group] ??= {}) as Fields, part.join('.')] : [all as Fields, field]
  }
  const names = (...all: Partial<T>[]) => [...new Set(all.flatMap((one) => Object.entries(one).flatMap(([name, value]) => (isGroup(name) ? Object.keys(value as Fields).map((part) => `${name}.${part}`) : [name]))))]
  function get(all: Partial<T>, field: string): unknown {
    const [group = '', ...part] = field.split('.')
    return isGroup(group) ? ((all as Fields)[group] as Fields | undefined)?.[part.join('.')] : (all as Fields)[field]
  }
  function put(all: Partial<T>, field: string, value: unknown): void {
    const [its, name] = placeIn(all, field)
    its[name] = copy(value ?? '')
  }
  /** Those that `one` has otherwise than `other`. */
  const between = (one: Partial<T>, other: Partial<T>) => names(one, other).filter((field) => !isSame(get(one, field), get(other, field)))
  /** `all` with nothing of `fields`, not even that they are there. */
  function without(all: Partial<T>, fields: readonly string[]): Partial<T> {
    const rest = copy(all)
    for (const field of fields) {
      const [its, name] = placeIn(rest, field)
      Reflect.deleteProperty(its, name)
    }
    return rest
  }
  return { get, put, between, without }
}

/** What is typed is somewhere else already, as a draft on the server. */
export interface Stored<T extends object> { now: () => Partial<T>; keep: (values: T) => void }
/** What is kept of the form `key`, and where that is open. */
export function placeOf<T extends object>(key: string, stored?: Stored<T> & { has: (one: Kept<T>) => boolean }) {
  const all = () => (places.get(key) ?? []) as readonly Kept<T>[]
  const forms = () => open.get(key) ?? []
  /** Have the one of that `id` be what `change` makes of it, or nothing. Whether there is one. */
  function amend(id: symbol, change: (one: Kept<T>) => Kept<T> | null): boolean {
    const had = all()
    set(places, key, had.flatMap((one) => (one.id === id ? change(one) ?? [] : [one])))
    return had.some((one) => one.id === id)
  }
  const isEmpty = () => !Object.keys(stored?.now() ?? {}).length
  return {
    all: computed(all),
    amend,
    drop: (id: symbol) => amend(id, () => null),
    /** The one that a form opens with, which is in that form from then on and nowhere else. */
    take(): Kept<T> | undefined {
      const [one, ...others] = all()
      set(places, key, others)
      return one
    },
    /** What is lacking in what was left elsewhere; undefined: no form of this page left it. */
    lacks: () => lacking.get(key),
    left: (what: readonly Unkept[]) => { lacking.set(key, what) },
    /** What its reader left, which the form opens with. */
    leave: (one: Kept<T>) => { set(places, key, [one, ...all()]) },
    opened: (mine: Open) => { set(open, key, [...forms(), mine]) },
    closed(mine: Open): void {
      set(open, key, forms().filter((one) => one !== mine))
      typedNow.delete(mine)
    },
    /** `one` was sent and refused, and its form shows something else, or is gone. It is where its reader has it
     * already, typed on or not; else in a form that is open and has nothing else in it, or here for who opens it. */
    back(one: Kept<T>): 'here' | 'kept' {
      const its = forms().findLast((other) => other.id() === one.id || other.shows(one as Kept))
      its?.refuse(one.why)
      if (its) return 'here'
      if (amend(one.id, (kept) => ({ ...kept, why: one.why, lost: kept.lost && { ...kept.lost, how: 'gone' } }))) return 'kept'
      const free = forms().findLast((other) => other.isFree(one as Kept))
      free?.put(one as Kept)
      if (free) return 'here'
      if (stored && isEmpty() && !all().length && !forms().length) stored.keep(one.now as T)
      else if (!stored?.has(one)) set(places, key, [...all(), one])
      return 'kept'
    },
    /** `sent` is done, and its form is gone: what is kept is what was typed since, against what was saved. */
    done(sent: OnItsWay<T>, isTyped: (now: Partial<T>, was: Partial<T>) => boolean): void {
      forms().findLast((other) => other.id() === sent.id)?.saved(sent as OnItsWay)
      amend(sent.id, (one) => {
        const was = sent.one?.now ?? one.was
        return isTyped(one.now, was) ? { ...one, was, lost: one.lost?.how === 'sent' ? null : one.lost } : null
      })
    },
  }
}

/** For a test: a page that starts anew has none. */
export function forgetForms(): void {
  places.clear()
  open.clear()
  lacking.clear()
  typedNow.clear()
}
/** For a test: all that is kept, as one text. */
export const keptNow = (): string => JSON.stringify([...places])
