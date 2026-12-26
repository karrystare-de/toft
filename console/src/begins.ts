// What Ctrl+K begins in plain words. Each is a button of a page, which opens a form there: that page is
// gone to by its own address, and its button pressed as soon as it can be. So nothing is made by the Enter
// that picks one, and what a form asks for, it asks here too. One that has no `press` only opens its page.
// To add one, give its line here: `tests/begins.test.ts` holds each to its page.
import { type Wanted } from './keys'
import { notActive, pageIn } from './levels'
import { folded } from './marks'

interface Begin {
  name: string
  /** Its page, after the level. */
  path: string
  press?: Wanted
  /** What comes: `a form`. */
  hint: string
  /** Other words that find it. */
  also: string
  /** It is no level's own: it can be begun in Global, from Personal, and in an archived level. */
  isAnywhere?: true
  /** It changes nothing by itself, and so an archived level has it too. */
  isPage?: true
}
const MAKE = 'add create make start'
const add = (does: string): Wanted => ({ act: 'add', does })
export const BEGINS: readonly Begin[] = [
  { name: 'New task', path: 'tasks', press: add('New task…'), hint: 'a form', also: `${MAKE} todo to-do` },
  { name: 'New document', path: 'knowledge', press: add('New document'), hint: 'a form', also: `${MAKE} write note page` },
  { name: 'New design', path: 'designs/new', hint: 'its page', also: `${MAKE} draw` },
  { name: 'New query', path: 'queries', press: add('New query…'), hint: 'a form', also: `${MAKE} write` },
  { name: 'New initiative', path: 'initiatives', press: add('New initiative…'), hint: 'a form', also: `${MAKE} goal` },
  { name: 'New project', path: 'projects', press: add('New project'), hint: 'a form', also: `${MAKE} repository package` },
  { name: 'New scope', path: 'storage', press: add('New scope'), hint: 'a form', also: `${MAKE} folder lake` },
  { name: 'New runtime', path: 'runtimes', press: add('New runtime'), hint: 'a form', also: `${MAKE} venv python` },
  { name: 'Add a profile', path: 'vault', press: add('Add a profile'), hint: 'a form', also: 'new create make connection secret' },
  { name: 'Add files', path: 'library', press: add('Add files'), hint: 'a form', also: 'new upload import copy' },
  { name: 'Today’s log', path: 'daily', hint: 'its page', also: 'today\'s todays daily journal diary', isPage: true },
  { name: 'Back up now', path: 'storage/backups', press: { act: 'backUp', does: 'Back up now' }, hint: 'asks first', also: 'backup save copy' },
  { name: 'New tenant', path: 'tenants', press: add('New tenant'), hint: 'a form', also: `${MAKE} level`, isAnywhere: true },
]

/** One as Ctrl+K lists it. */
export interface Beginning {
  name: string
  hint: string
  to: string
  press?: Wanted
  /** Why it can't be begun here; null when it can. */
  why: string | null
  /** Whether it is what was typed: its name starts with it. */
  isCalled: boolean
}
const LEAST = 2 // letters: one alone begins half of them
/** Those that each of `words` (`wordsOf`) begins a word of, called so before found by another word. In
 * Global (null) there is no level to begin them in, but for a tenant. */
export function beginsLike(words: readonly string[], level: string | null): Beginning[] {
  const typed = words.join(' ')
  if (typed.length < LEAST) return []
  const has = (text: string) => { const all = ` ${text}`; return words.every((word) => all.includes(` ${word}`)) }
  return BEGINS.filter(({ isAnywhere }) => level !== null || isAnywhere)
    .filter(({ name, also }) => has(`${folded(name)} ${also}`))
    .map(({ name, path, press, hint, isAnywhere, isPage }) => ({
      name, press, to: pageIn(level ?? 'personal', ...path.split('/')), isCalled: folded(name).startsWith(typed),
      hint: level === null ? `${hint}, from Personal` : hint, why: level === null || isAnywhere || isPage ? null : notActive(level),
    }))
    .sort((a, b) => Number(b.isCalled) - Number(a.isCalled))
}

// -- a note with what was typed

let handed: string | null = null
/** What a new document is called that Ctrl+K began, for the form that opens now: once, and in the page's
 * memory only, as it is a part of somebody's words. */
export function takenTitle(): string | null {
  const title = handed
  handed = null
  return title
}
/** A new note called `text`. In Global it is Personal's. This is the one place that says what becomes of
 * it: a box that takes a note without leaving the page (`act: 'capture'`) has its place here. */
export function newNote(text: string, level: string | null): Pick<Beginning, 'to' | 'press' | 'why'> {
  const at = level ?? 'personal'
  const before = () => {
    handed = text
    window.setTimeout(() => { handed = null }) // the form has it by then, or none came
  }
  return { to: pageIn(at, 'knowledge'), press: { ...add('New document'), before }, why: notActive(at) }
}
