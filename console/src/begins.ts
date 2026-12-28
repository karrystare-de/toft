// What Ctrl+K begins in plain words. Each is a button of a page, which opens a form there: that page is
// gone to by its own address, and its button pressed as soon as it can be; a note opens quick capture. So
// nothing is made by the Enter that picks one, and what a form asks for, it asks here too. One that has no
// `press` only opens its page.
// To add one, give its line here: `tests/begins.test.ts` holds each to its page.
import { ACTS } from './acts'
import { draftOf } from './drafts'
import { single } from './goto'
import { shownKeys, type Wanted } from './keys'
import { notActive, pageIn } from './levels'
import { type Look, look as now, LOOKS, pick } from './look'
import { folded } from './marks'
import { turnMenu } from './menu'
import type { Words } from './notices'
import { takeNote } from './screens/inbox/capturing'
import { newOf } from './screens/queries/keeper'
import type { Keeper } from './typed'

interface Begin {
  name: string
  /** Its page, after the level; none for what opens over the page one is at. */
  path?: string
  press?: Wanted
  /** What comes: `a form`. */
  hint: string
  /** What is made, by every name it has: `new todo`. */
  thing: string
  /** The one of these that begins it by itself; any other alone is looked for. */
  alone?: string
  /** Other words that find it. */
  also: string
  /** It is no level's own: it can be begun in Global, from Personal, and in an archived level. */
  isAnywhere?: true
  /** It changes nothing by itself, and so an archived level has it too. */
  isPage?: true
  /** What keeps the text that is typed in its form and not saved: a draft on the server, in a level. */
  draft?: (level: string) => Pick<Keeper<object>, 'state' | 'fails'>
}
const VERBS = 'new add create make'
const MAKE = `${VERBS} start`
const add = (does: string): Wanted => ({ act: 'add', does })
const draft = (save: string) => (level: string) => draftOf({ level, save })
const NOTE: Begin = { name: 'New note', hint: 'quick capture', thing: 'note', alone: 'note', also: `${MAKE} write capture thought idea` }
export const BEGINS: readonly Begin[] = [
  { name: 'New task', path: 'tasks', press: add('New task…'), draft: draft('work.create'), hint: 'a form', thing: 'task todo', alone: 'todo', also: MAKE },
  NOTE,
  { name: 'New entry', path: 'schedule', press: add('New entry…'), draft: draft('schedule.create'), hint: 'a form', thing: 'entry meeting deadline', also: `${MAKE} schedule calendar appointment event time block` },
  { name: 'New document', path: 'knowledge', press: add('New document'), hint: 'a form', thing: 'document doc', also: `${MAKE} write note page` },
  { name: 'New design', path: 'designs/new', hint: 'its page', thing: 'design', also: `${MAKE} draw` },
  { name: 'New query', path: 'queries', press: add('New query…'), draft: newOf, hint: 'a form', thing: 'query', also: `${MAKE} write` },
  { name: 'New pipeline', path: 'pipelines', press: add('New pipeline…'), draft: draft('pipeline.new'), hint: 'a form', thing: 'pipeline', also: `${MAKE} load etl` },
  { name: 'New initiative', path: 'initiatives', press: add('New initiative…'), draft: draft('work.initiative_create'), hint: 'a form', thing: 'initiative', also: `${MAKE} goal` },
  { name: 'New project', path: 'projects', press: add('New project'), hint: 'a form', thing: 'project', also: `${MAKE} repository package` },
  { name: 'New scope', path: 'storage', press: add('New scope'), hint: 'a form', thing: 'scope', also: `${MAKE} folder lake` },
  { name: 'New runtime', path: 'runtimes', press: add('New runtime'), hint: 'a form', thing: 'runtime', also: `${MAKE} venv python` },
  { name: 'Add a profile', path: 'vault', press: add('Add a profile'), hint: 'a form', thing: 'profile', also: `${VERBS} connection secret` },
  { name: 'Add files', path: 'library', press: add('Add files'), hint: 'a form', thing: 'file', also: 'new upload import copy' },
  { name: 'Today’s log', path: 'daily', hint: 'its page', thing: 'log', also: 'today\'s todays daily journal diary', isPage: true },
  { name: 'Back up now', path: 'storage/backups', press: { act: 'backUp', does: 'Back up now' }, hint: 'asks first', thing: 'backup', also: 'save copy' },
  { name: 'New tenant', path: 'tenants', press: add('New tenant'), hint: 'a form', thing: 'tenant', also: `${MAKE} level`, isAnywhere: true },
]
const ALSO: Record<Look, string> = { '': 'system automatic appearance', light: 'day bright white appearance', dark: 'night black appearance' }
/** Not begun but done, in Global too: another look of the console (`look.ts`), and the menu, whose key some
 * keyboards have only with AltGr. */
const DONE: readonly (Begin & { does: () => void; isCalledToo?: readonly string[]; isNow?: () => boolean })[] = [
  ...LOOKS.map(({ look, label }) => ({
    name: `Look: ${label.toLowerCase()}`, hint: 'for all levels', thing: `look ${look} mode theme`, alone: look, also: ALSO[look],
    does: () => pick(look), isCalledToo: ['look', 'theme'], isNow: () => look === now.value,
  })),
  { name: 'Fold or open the menu', hint: shownKeys(ACTS.foldMenu).join('+'), thing: 'menu', alone: 'menu', also: 'navigation sidebar drawer hide show close', does: turnMenu },
]

/** One as Ctrl+K lists it. */
export interface Beginning {
  name: string
  hint: string
  to?: string
  press?: Wanted
  /** What it does right here, when it goes to no page. */
  begin?: () => void
  /** Why it can't be begun here; null when it can. */
  why: string | null
  /** Whether it is what was typed: its name starts with it. */
  isCalled: boolean
  /** Whether what was typed names what is made, alone or with a word for making it: `note`, `tasks new`. */
  isNamed: boolean
}
const LEAST = 2 // letters: one alone begins half of them
/** Those that each of `words` (`wordsOf`) begins a word of, in either number: first what is called so, then
 * whose thing is named, then what another word finds. In Global (null) there is no level to begin them
 * in, but for a tenant, and for a note, which is Personal's. */
export function beginsLike(words: readonly string[], level: string | null): Beginning[] {
  const typed = words.join(' ').replace(/\bto[ -]do\b/, 'todo')
  if (typed.length < LEAST) return []
  const asked = typed.split(' ')
  const starts = (text: string, word: string) => ` ${text}`.includes(` ${word}`)
  const has = (text: string, word: string) => starts(text, word) || (word.length > LEAST + 1 && starts(text, single(word)))
  const names = ({ thing, alone }: Begin) => (asked.length > 1
    ? asked.some((word) => has(thing, word)) && asked.every((word) => has(thing, word) || word === 'a' || VERBS.split(' ').includes(word))
    : single(typed) === alone)
  const near = ({ isCalled, isNamed }: Beginning) => (isCalled ? 2 : isNamed ? 1 : 0)
  const isLike = (one: Begin) => names(one) || asked.every((word) => has(`${folded(one.name)} ${one.thing} ${one.also}`, word))
  const done = DONE.filter(isLike).map((one): Beginning => ({
    name: one.name, hint: one.isNow?.() ? `${one.hint} · on now` : one.hint, why: null, begin: one.does,
    isCalled: folded(one.name).startsWith(typed), isNamed: names(one) || !!one.isCalledToo?.includes(single(typed)),
  }))
  return BEGINS.filter((one) => level !== null || one.isAnywhere || one === NOTE)
    .filter(isLike)
    .map((one): Beginning => {
      const { name, path, press, hint, isAnywhere, isPage } = one
      const which = { name, isCalled: folded(name).startsWith(typed), isNamed: names(one) }
      if (path === undefined) return { ...which, hint: noteHint(level), ...newNote('', level) }
      return {
        ...which, press, to: pageIn(level ?? 'personal', ...path.split('/')),
        hint: level === null ? `${hint}, from Personal` : hint, why: level === null || isAnywhere || isPage ? null : notActive(level),
      }
    })
    .concat(done)
    .sort((a, b) => near(b) - near(a))
}

/** What to tell who typed in the form that `press` opened on `page`, and is led back from it: its page says
 * that the text is kept, and they are not there. Null when nothing is typed, and when it is not kept: that
 * is said on every page. */
export function keptIn(press: Wanted, level: string, page: string): Words | null {
  const one = BEGINS.find((begin) => begin.press?.act === press.act && begin.press.does === press.does)
  const keeper = one?.draft?.(level)
  if (!one || !keeper?.state.text || keeper.fails()) return null
  return { text: `What you typed for a ${one.name.toLowerCase()} is kept, and not saved.`, hint: `“${one.name}” on the ${page} page has it.` }
}

// -- a note
export const noteHint = (level: string | null): string => (level === null ? `${NOTE.hint}, to Personal` : NOTE.hint)
/** A new note that says `text`, which may be nothing yet: quick capture opens over the page with it, and
 * keeps nothing before its reader says so. In Global it is Personal's. */
export function newNote(text: string, level: string | null): Pick<Beginning, 'why'> & { begin: () => void } {
  const at = level ?? 'personal'
  return { why: notActive(at), begin: () => { takeNote(at, text, level === null) } }
}
