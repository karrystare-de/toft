// What a key does by where the focus is, on every page of the console: Del takes the page's own thing
// from the page's head alone, and what takes keys itself leaves the page those that the sheet says.
import { EditorView, type KeyBinding, keymap } from '@codemirror/view'
import { afterEach, expect, it, vi } from 'vitest'
import { type Act, ACTS } from '../src/acts'
import type * as Keys from '../src/keys'
import { ariaKeys, focusedNow, keysNow } from '../src/keys'
import { meant } from '../src/letters'
import { onTop } from '../src/modal'
import { addresses } from './addresses'
import { BROWSERS, partsWritten, saysOf } from './buttons'
import { later, open, settled, type ShownPage } from './page'
import { FURTHER, into, leave, PARTS, type State } from './states'
import { instead, live, parts } from './watched'

vi.mock('../src/keys', async (original) => (await import('./watched')).watching(await original<typeof Keys>()))
afterEach(() => { instead.of = null; live.clear(); parts.clear(); leave() })

const STATES: State[] = [...addresses.map((one) => ({ ...one, name: one.address, go: () => undefined })), ...FURTHER]
async function there({ address, answers, typed, go }: State): Promise<ShownPage> {
  const page = await open(address, typeof answers === 'function' ? answers() : answers, typed)
  await vi.dynamicImportSettled()
  await settled()
  await go(page)
  await later(500)
  instead.of = []
  return page
}
/** What a press of it would do, where the focus is. */
function pressing(init: KeyboardEventInit): { acts: string[]; taken: boolean } {
  instead.of = []
  const event = new KeyboardEvent('keydown', { bubbles: true, cancelable: true, composed: true, ...init })
  ;(focusedNow() ?? document.body).dispatchEvent(event)
  return { acts: instead.of, taken: event.defaultPrevented }
}
const FOCUSABLE = 'a[href], button, input, select, textarea, [tabindex]'
const nameOf = (one: Element) => (one.matches('button') ? saysOf(one) : one.getAttribute('aria-label') ?? (one.textContent ?? '').replace(/\s+/g, ' ').trim()).slice(0, 60)

/** What each page's Del may be pressed from, besides the page itself: the title and the buttons of the
 * one thing that it takes. Nothing else on the page, and no other link, ever stands here. */
const HEADS: Record<string, string[]> = {
  'screens/artifacts/ArtifactPage.vue': ['Add link', 'Archive', 'Copy link', 'Pin this page', 'Supersede…'],
  'screens/artifacts/SavedViews.vue': ['Delete it', 'Take x out of Ctrl+K', 'x in Ctrl+K'], // of the view that is open, and no other
  'screens/documents/MoreMenu.vue': ['Add missing sections…', 'Archive', 'Copy link', 'Focus mode', 'Make a task of the line', 'Make a task…', 'More', 'Move to trash', 'Pin this page', 'Print or save as PDF', 'Rename…', 'Save version', 'Start a project from this design'],
  'screens/initiatives/InitiativePage.vue': ['Archive', 'Copy link', 'Edit…', 'Pin this page'],
  'screens/lakes/ContractTab.vue': ['Check now', 'Clear it', 'Set other rules…'],
  'screens/library/FileMenu.vue': ['Archive', 'Copy ![[…]]', 'Copy the link to this page', 'Download', 'Make a task…', 'More', 'Move to the trash', 'Pin this page', 'Rename', 'its title'],
  'screens/runtimes/RuntimePage.vue': ['Doctor', 'Install…', 'Pin this page', 'Remove…', 'Reset…', 'Test a plugin…', 'Uninstall…'],
  'screens/storage/ScopePage.vue': ['Copy in…', 'Mark…', 'New folder…', 'Pin this page', 'Trash scope…'],
  'screens/tenants/TenantPage.vue': ['Archive', 'Pin this page'],
  'screens/vault/ProfilePage.vue': ['Archive', 'Edit', 'Pin this page', 'its title'],
}
const DEL = { key: 'Delete', code: 'Delete' }
const took = new Map(Object.keys(HEADS).map((file) => [file, new Set<string>()]))
it.each(STATES)('$name: Del is the page’s only where the page’s own thing has the focus', { timeout: 30_000 }, async (state) => {
  const page = await there(state)
  const its = [...live].find(({ act, can }) => act === 'remove' && can())
  if (!its || onTop.value) return
  if (its.button?.()?.matches('[data-act]')) { // each row has its own: no other place has the key
    for (const one of page.all(FOCUSABLE)) {
      one.focus()
      meant()
      expect(pressing(DEL).acts.length > 0, nameOf(one)).toBe(!!document.activeElement?.closest('[data-del=row]'))
    }
    return
  }
  const wrong: string[] = []
  const press = () => {
    meant() // who gets there with Tab did it on purpose
    const works = pressing(DEL).acts.length > 0
    const now = keysNow() // once for both: it takes most of this file's time
    const [said, waits] = [now.some(({ lines }) => lines.some(({ keys }) => keys === 'Delete')), now.some(({ later: how }) => how?.includes('Del, '))]
    if (said !== works || waits === works) wrong.push(`the sheet says it ${said ? 'works' : waits ? 'waits' : 'is not there'}`)
    return works
  }
  ;(focusedNow() as HTMLElement | null)?.blur() // a document's text has it as its page opens
  expect(press(), 'while nothing has the focus').toBe(true)
  const through = () => {
    const button = its.button?.() ?? null
    for (const one of page.all(FOCUSABLE)) {
      one.focus()
      if (one.closest('[data-del=row]')) continue // the row that the page is about while it has the focus: tests/inbox.test.ts
      if (document.activeElement !== one || !press() || one !== button && one.contains(button)) continue
      const name = one.matches('h1') ? 'its title' : nameOf(one)
      took.get(its.file)?.add(name)
      if (!one.matches('button, h1') || !HEADS[its.file]?.includes(name)) wrong.push(`${one.tagName} “${name}” takes the page’s thing`)
    }
  }
  through()
  const more = page.all('button[aria-expanded=false]').find((one) => saysOf(one) === 'More')
  if (more) {
    instead.of = null
    await page.click(more)
    through()
  }
  expect([...new Set(wrong)]).toEqual([])
})
it('and works from all of that', () => {
  expect(Object.fromEntries([...took].map(([file, names]) => [file, [...names].sort()]))).toEqual(HEADS)
})

// -- the parts that take keys themselves -----------------------------------------------------------

/** `Alt+U` as a keyboard sends it. */
function sent(keys: string): KeyboardEventInit {
  const held = keys.split(/(?<=.)\+/)
  const key = held.pop() ?? ''
  const letter = /^[A-Z]$/.test(key)
  return {
    key: letter && !held.includes('Shift') ? key.toLowerCase() : key === 'Space' ? ' ' : key, code: letter ? `Key${key}` : /^\d$/.test(key) ? `Digit${key}` : key, keyCode: key.length === 1 ? key.charCodeAt(0) : 0,
    altKey: held.includes('Alt'), ctrlKey: held.includes('Ctrl'), shiftKey: held.includes('Shift'),
  } as KeyboardEventInit
}
const HOT = /^(Shift\+)?(Ctrl|Alt)\+|^F\d+$/
/** What a part takes that is an act's key or the browser's: each is the same thing there. */
const SAME: Record<string, string> = {
  'In the rows Ctrl+F': 'it finds, in all of the rows', 'In the log Ctrl+F': 'it finds, in all of the log', 'In the SQL Ctrl+F': 'it finds, in the SQL',
  'In the rows Ctrl+C': 'it copies, the whole values', 'In the rows Ctrl+A': 'all of it, the rows', 'In the SQL Ctrl+Z': 'Undo, of what was typed', 'In the text Ctrl+Z': 'Undo, of what was typed',
  'In the text Ctrl+Enter': 'it opens a link, as on a row', 'In the SQL Ctrl+D': 'the browser’s bookmark is no use in a text', 'In the text Ctrl+D': 'as in the SQL',
  'On the board Ctrl+Enter': 'it opens a row in a tab', 'On the board Alt+Enter': 'it opens a row beside', 'On a row Ctrl+Enter': 'the same', 'On a row Alt+Enter': 'the same',
  'On the board Tab': 'a card that is picked up stays with who holds it',
  'In the week Ctrl+Enter': 'it opens an entry in a tab', 'In the week Alt+Enter': 'it opens an entry beside', 'In the month Ctrl+Enter': 'the same', 'In the month Alt+Enter': 'the same', 'In the days Ctrl+Enter': 'the same', 'In the days Alt+Enter': 'the same',
  'In the week Tab': 'an entry that is picked up stays with who holds it',
}
/** Whether the grey button of the key shows why it can't be pressed now: that is what the key did. */
function tells(page: ShownPage, keys: string): boolean {
  return page.all('.button.told').some((one) => one.getAttribute('aria-keyshortcuts') === ariaKeys(keys) && !!one.querySelector('.tip[role=alert]')?.textContent?.trim())
}
/** What a text does with these is what the browser does, there: all of it, and the next one found. */
const OWN = ['Ctrl+A', 'Ctrl+G', 'F3']
it('no part of a page takes a key of an act, or of the browser, for something else', () => {
  expect(partsWritten().length).toBeGreaterThan(5)
  expect([...new Set(partsWritten())].sort()).toEqual([...new Set([...PARTS.map(([name]) => name), 'In JupyterLab'])].sort()) // that one: tests/lab.test.ts
})
const KEYS = [...new Set<string>(Object.values(ACTS))].filter((keys) => HOT.test(keys))
it.each(PARTS)('%s the page’s keys that the sheet says do their act, and it takes no other of them (%s)', async (name, state, box) => {
  const found = STATES.find((one) => one.name === state || 'path' in one && one.path === state) as State
  const page = await there(found)
  expect(into(page, box), 'the focus').not.toBe(document.body)
  const groups = keysNow()
  const inside = groups.find((one) => one.name === name)?.lines.flatMap(({ keys }) => keys.split(' | ')) ?? []
  const said = groups.filter((one) => one.name !== name).flatMap(({ lines }) => lines.flatMap(({ keys, joined }) => (joined ? ['Alt+1'] : keys.split(' | ')))).filter((keys) => HOT.test(keys))
  expect(inside.length * said.length, 'keys of it, and of the page').toBeGreaterThan(0)
  const wrong = inside.filter((keys) => HOT.test(keys) && [...KEYS, ...BROWSERS].includes(keys) && !SAME[`${name} ${keys}`]).map((keys) => `${keys} is something else elsewhere`)
  const taking: string[] = []
  for (const keys of [...KEYS, ...BROWSERS].filter((one) => !inside.includes(one))) {
    const { acts, taken } = pressing(sent(keys))
    if (said.includes(keys) && !(acts.length === 1 && ACTS[acts[0] as Act] === keys)) wrong.push(`${keys} does ${acts.join() || 'nothing'}`)
    else if (taken && !acts.length && !OWN.includes(keys) && !SAME[`${name} ${keys}`]) taking.push(keys)
  }
  await settled() // all at once at the end: a card that is picked up is put down while one waits
  wrong.push(...taking.filter((keys) => !tells(page, keys)).map((keys) => `${keys} is taken, and does nothing of the page`))
  expect(wrong).toEqual([])
})

it('a document’s page says what linking and a line’s task are done with, and no key twice', async () => {
  into(await there(STATES.find((one) => 'path' in one && one.path === 'documents/:id') as State), '.editor')
  const lines = keysNow().flatMap((one) => one.lines).flatMap(({ keys, does }) => keys.split(' | ').map((key) => [key, does] as const))
  expect(lines).toEqual(expect.arrayContaining([
    ['Alt+B', 'Unlinked'], ['Alt+.', 'Pin this page'], ['Ctrl+Shift+Enter', 'Show what it leads to, and close that'],
    ['Alt+U', 'More'], ['Ctrl+Shift+.', 'Make a task of a checklist’s line; Ctrl+Z right after it takes that back'],
  ]))
  const twice = lines.map(([key]) => key).filter((key, at, all) => HOT.test(key) && all.indexOf(key) !== at)
  expect(twice).toEqual([])
})

/** The keys of one binding of CodeMirror's, by the console's names: on a Mac, or elsewhere. */
function keysOfOne({ key, mac, linux, win, shift }: KeyBinding, onMac: boolean): string[] {
  const names = onMac ? [mac ?? key] : [key, linux, win].map((one) => one?.replace('Mod', 'Ctrl'))
  return names.filter((one): one is string => !!one && !/Mod|Meta|Cmd/.test(one)).flatMap((one) => {
    const held = one.split(/-(?!$)/)
    const last = held.pop() ?? ''
    const plain = (more: string[]) => [...['Ctrl', 'Alt', 'Shift'].filter((mod) => [...held, ...more].includes(mod)), last.length === 1 ? last.toUpperCase() : last].join('+')
    return [plain(/^[A-Z]$/.test(last) ? ['Shift'] : []), ...(shift ? [plain(['Shift'])] : [])]
  })
}
it.each(PARTS.filter(([, , box]) => /^\.(sql|editor)$/.test(box)))('%s CodeMirror has no key of the page or the browser, unless its lines name it (%s)', async (name, state, box) => {
  const page = await there(STATES.find((one) => 'path' in one && one.path === state) as State)
  const view = EditorView.findFromDOM(into(page, box) as HTMLElement)
  const lines = keysNow().find((one) => one.name === name)?.lines.flatMap(({ keys }) => keys.split(' | ')) ?? []
  const all = view?.state.facet(keymap).flat() ?? []
  const itsOn = (mac: boolean) => [...new Set(all.flatMap((one) => keysOfOne(one, mac)))].filter((keys) => HOT.test(keys) && !lines.includes(keys))
  expect(all.length).toBeGreaterThan(20)
  expect(itsOn(false).filter((keys) => [...KEYS, ...BROWSERS].includes(keys)).sort()).toEqual(OWN)
  // a word back or on, as in every text on a Mac, and the next one found
  expect(itsOn(true).filter((keys) => KEYS.includes(keys)).sort()).toEqual(['Alt+ArrowLeft', 'Alt+ArrowRight', 'F3'])
})
