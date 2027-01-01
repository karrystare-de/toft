// Every address of the console, with all its buttons there: each shows its key, and no key is
// for two things. A new page gets its line in `SAMPLES` (addresses.ts).
import { afterEach, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import readme from '../README.md?raw'
import { useKey } from '../src/keys'
import { GLOBAL } from '../src/screens'
import { addresses, all, SAMPLES, SCREENS } from './addresses'
import { addressesSeen, close, later, open, settled } from './page'
import { oddTimes } from './times'

afterEach(close)
/** What a person may write in: not a day, a number or a choice. */
const FIELDS = 'textarea, input:not([type]), input[type=text], input[type=search]'

it('what is typed in a field of any screen is in no address', async () => {
  const typedAt: string[] = []
  for (const { path, address, typed, answers } of addresses) {
    const page = await all(address, answers, typed)
    const seen = addressesSeen()
    for (const field of page.all<HTMLInputElement>(FIELDS)) {
      if (field.disabled || field.readOnly) continue
      field.value = 'zebra crossing'
      field.dispatchEvent(new Event('input', { bubbles: true }))
      await later(1000)
      if (typedAt.at(-1) !== path) typedAt.push(path)
    }
    expect(seen(), address).not.toMatch(/zebra|crossing/)
    vi.restoreAllMocks()
    close()
  }
  // with these among them, so that this has looked
  expect(typedAt).toEqual(expect.arrayContaining(['runs', 'knowledge', 'graph', 'library', 'library/:id', 'search', 'artifacts', 'queries', 'storage', 'storage/scopes/:scope', 'storage/trash', 'tasks', 'projects', 'projects/:name', 'designs', 'designs/new', 'design/:id']))
})
/** The line under a SQL box says what the button's Ctrl+Enter runs, a tenant's row which key its level has in
 * the switcher, and a list with no pins which key puts one there: that is the same key again. */
const keysOf = (page: Awaited<ReturnType<typeof open>>) => page.all(page.all('dialog').length ? 'dialog .keys:not(.focused)' : '.keys:not(.focused)') // under one, no key works
  .map((hint) => ({ keys: [...hint.querySelectorAll('kbd')].map((k) => k.textContent).join('+'), box: hint.closest('.sql-keys'), row: hint.matches('.level-key'), told: !!hint.closest('p') }))
  .filter(({ keys, box, row, told }) => (!told || keys !== 'Alt+.') && (!box || keys !== 'Ctrl+Enter') && (!row || !/^Alt\+[1-9]$/.test(keys))).map(({ keys }) => keys)

const [, letters = ''] = /A letter alone is ([^.]*)\./.exec(readme.replace(/\s+/g, ' ')) ?? []
const LETTERS = [...letters.matchAll(/`([A-Z])`/g)].map(([, key]) => key).sort()
const isLetter = (key: string) => /^[A-Z]$/.test(key)

it.each(addresses)('$address: every button shows its key, no key is twice, a letter alone is one the README names, and each moment has the one form', async ({ path, address, typed, answers }) => {
  const built = SCREENS.some((screen) => screen.pages?.some((page) => page.path === path))
  expect(!built || path in SAMPLES, `give ${path} its line in SAMPLES`).toBe(true)
  const page = await all(address, answers, typed)
  const buttons = page.all('button')
  expect(buttons.length).toBeGreaterThan(5)
  expect(page.all('table').filter((table) => !table.getAttribute('aria-label') && !table.querySelector('caption')).map((table) => table.className)).toEqual([]) // a screen reader lists them by name
  expect(page.all('main h1').length, 'titles of the page').toBe(1)
  for (const button of buttons) expect(button.querySelector('kbd'), button.textContent ?? '').not.toBeNull()
  expect(oddTimes(document.body, path === 'runs/:runId'), 'a moment is shown by TimeOf').toEqual([])
  const keys = keysOf(page)
  expect(keys.filter((key, at) => keys.indexOf(key) < at)).toEqual([])
  expect(keys.filter((key) => isLetter(key) && !LETTERS.includes(key))).toEqual([])
  // a switch says whether it is on; nothing else sounds like one
  const switches = page.all('button[aria-pressed]').map((button) => (button.textContent ?? '').replace(/(Alt|Enter).*$|F$/, '').trim())
  expect(switches.filter((name) => !/^#|^(Columns|Options.*|Unsorted|With a broken link|Without daily logs|Follow.*|Log of .*|Open this page beside.*|Note|Task|Idea|Link|File|Today’s log|Mon|Tue|Wed|Thu|Fri|Sat|Sun|(captured|researching|designed|building|validated|reusable|in use|archived) \d+)$/.test(name))).toEqual([])
})

it('each letter alone that the README names is on a page', async () => {
  expect(LETTERS.length).toBeGreaterThan(0)
  const missing = new Set(LETTERS)
  for (const { address, typed, answers } of addresses.filter(({ path }) => path && path in SAMPLES)) {
    for (const key of keysOf(await all(address, answers, typed))) missing.delete(key)
    close()
    if (!missing.size) return // each page is opened above already: no more of them than it takes
  }
  expect([...missing]).toEqual([])
}, 30_000) // it opens a page after another, as the one above that types in them

it('the keys the README says the shell takes are those it takes', async () => {
  const page = await all('/l/acme/dictionaries', {})
  const [, said = ''] = /The shell has ((?:`[^`]*`|[^.`])*)\./.exec(readme.replace(/\s+/g, ' ')) ?? []
  const taken = [...said.matchAll(/`([^`]+)`/g)].map(([, key]) => key)
  const ownKeys = ['Alt+C'] // this page's own
  const levels = Array.from({ length: 9 }, (_, at) => `Alt+${at + 1}`)
  expect(taken.filter((key) => key !== 'Alt+1' && key !== 'Alt+9').sort()).toEqual(
    [...keysOf(page), 'Alt+.'].filter((key) => ![...levels, ...ownKeys].includes(key)).sort(), // that one is beside a title, and this page is not built
  )
})

it('a key for two things in one view is an error the page shows', async () => {
  const later = SCREENS.find((screen) => screen.path === 'dictionaries') ?? GLOBAL
  const twice = ref(true)
  later.pages = [{
    path: 'dictionaries', title: 'Dictionaries',
    view: defineComponent(() => {
      const none = () => undefined
      useKey(() => 'markVersion', none, { does: () => 'It' })
      useKey(() => (twice.value ? 'compare' : 'follow'), none, { does: () => 'That', enabled: () => false }) // also one that can't be pressed now
      return () => h('p', 'here')
    }),
  }]
  try {
    const page = await open('/l/acme/dictionaries')
    expect(page.the('main', '').textContent).toContain('here')
    expect(page.the('[role=alert]', '').textContent).toContain('PAGE_FAILED')
    expect(String(page.threw())).toContain('Alt+W')
    twice.value = false
    await settled()
    expect(page.threw()).toBeNull()
  } finally {
    delete later.pages
  }
})
