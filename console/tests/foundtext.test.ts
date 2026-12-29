// A document that a search found by its text opens at the line that the hit showed, with its words lit: from
// the Search page and from Ctrl+K, here, in a tab and beside. The words are in no address, and in nothing that
// the browser keeps.
import { EditorView } from '@codemirror/view'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { focusedNow, keysNow } from '../src/keys'
import { isTextAwaited } from '../src/letters'
import { keepers } from '../src/screens/documents/keeper'
import { atWords, soughtIn } from '../src/sought'
import { beside } from '../src/tabs'
import { addresses } from './addresses'
import { REAL } from './answers'
import { addressesSeen, type Answers, type Asked, close, keptByBrowser, later, open, refused, settled, type ShownPage } from './page'

/** The editor is loaded with the first text: until this is over, that is under way. */
const loading = vi.hoisted(() => ({ until: Promise.resolve() }))
vi.mock('../src/editor/load', async (its) => {
  const real = await its<typeof import('../src/editor/load')>()
  return { ...real, openWhenLoaded: async (...given: Parameters<typeof real.openWhenLoaded>) => { await loading.until; return real.openWhenLoaded(...given) } }
})

const { documents: DOCS, daily: DAILY } = REAL
const AT = '/api/levels/acme'
const ID = DOCS.document.id
const LOG = DAILY.offered.id as string
const HERE = `/l/acme/documents/${ID}`
const TEXT = `# Keep\n\n${'Nothing of note.\n'.repeat(12)}\nWe keep the orders for seven years.\n${'Nothing of note.\n'.repeat(12)}\nOrders end.\n`
/** As the server says it of that text (`snippet_of`). */
const SNIPPET = '…ing of note. Nothing of note. Nothing of note. We keep the **orders** for seven years. Nothing of note. Nothing of note. Nothing…'
const [FIRST] = REAL.search.artifacts
const hit = (more: object = {}) => ({ ...FIRST, id: ID, type: 'document', kind: 'note', name: 'Retention', level: 'tenant', snippet: SNIPPET, in_text: true, ...more })

afterEach(() => {
  for (const keeper of [...keepers]) keeper.drop()
  beside.value = null
  close()
  expect([window.localStorage.length, window.sessionStorage.length]).toEqual([0, 0])
})
const served = (text = TEXT, more: Answers = {}): Answers => ({
  [`${AT}/search`]: { artifacts: [hit()], more: false }, [`${AT}/commands`]: { operations: [] }, [`${AT}/documents`]: DOCS.list, [`${AT}/documents/words`]: DOCS.words,
  [`${AT}/documents/${ID}`]: { ...DOCS.document, title: 'Retention', text, draft: false, place: { line: 1, letter: 2 } }, [`${AT}/artifacts/${ID}`]: { ...DOCS.linked, links: [] },
  [`POST ${AT}/artifacts/${ID}/visit`]: {}, [`POST ${AT}/documents/${ID}/place`]: {}, [`POST ${AT}/documents/${ID}/draft`]: { ...DOCS.drafted, edit: 9 }, ...more,
})
const editor = (page: ShownPage, nth = 0): EditorView => {
  const view = EditorView.findFromDOM(page.all('.editor')[nth]?.shadowRoot?.querySelector('.cm-content') as HTMLElement)
  if (!view) throw new Error(`no editor: ${page.text}`)
  return view
}
const ready = (page: ShownPage, nth = 0) => vi.waitFor(async () => { await settled(); editor(page, nth) }, { timeout: 5000 })
const lineOf = (page: ShownPage, nth = 0) => { const { state } = editor(page, nth); return state.doc.lineAt(state.selection.main.head).text }
const lit = (page: ShownPage, nth = 0) => [...editor(page, nth).contentDOM.querySelectorAll('.cm-lit')].map((one) => one.textContent)
const bar = (page: ShownPage) => page.all('.lit-bar').map((one) => one.querySelector('[role=status]')?.textContent)
const search = (more: Answers = {}, text = TEXT) => open('/l/acme/search', served(text, more), { text: 'orders' })
/** Ctrl+K with `typed`, once its answers are there. */
async function lookFor(page: ShownPage, typed: string): Promise<void> {
  await page.press('Ctrl+K')
  await page.fill('Search and commands', typed)
  await later(700)
}

/** Press `keys`: whether the page took them, or left them to the browser. */
async function taken(page: ShownPage, keys: string): Promise<boolean> {
  let was = false
  const hear = (event: Event) => { was = event.defaultPrevented }
  window.addEventListener('keydown', hear)
  await page.press(keys)
  window.removeEventListener('keydown', hear)
  return was
}

it('what was found in a text is for that one alone', () => {
  const to = atWords(HERE, { id: ID, text: 'orders', snippet: SNIPPET })
  const step = (typeof to === 'string' ? {} : to.state) as Parameters<typeof soughtIn>[0]
  expect([soughtIn(step, ID)?.text, soughtIn(step, LOG), soughtIn({} as typeof step, ID)]).toEqual(['orders', null, null])
})
describe('from the Search page', () => {
  it('opens at the line that shows, with all of the words lit, and says how many', async () => {
    const page = await search()
    await page.click(page.link('Retention'))
    await ready(page)
    expect([location.pathname, lineOf(page), lit(page), bar(page)]).toEqual([HERE, 'We keep the orders for seven years.', ['orders', 'Orders'], ['1 of 2 places']])
    expect(page.the('.lit-bar', '').textContent).toContain('Found by “orders”')
    expect(document.activeElement).toBe(page.all('.editor')[0])
  })
  it('keeps the words out of every address and of what the browser holds of the step', async () => {
    const page = await search()
    const seen = addressesSeen()
    await page.click(page.link('Retention'))
    await ready(page)
    expect(lit(page)).toHaveLength(2)
    expect(seen().split('\n').filter((one) => /orders|seven/i.test(one))).toEqual([])
    expect(keptByBrowser()).not.toMatch(/orders|seven/i)
  })
  it('stays in sight while the rest of the page comes, until its reader goes on or takes hold of the page', async () => {
    type Seen = { say: () => void; of: Element[] }
    const all: Seen[] = []
    class Sizes implements Seen {
      of: Element[] = []
      say: () => void
      constructor(say: () => void) {
        this.say = say
        all.push(this)
      }
      observe(one: Element) { this.of.push(one) }
      disconnect() { this.of = [] }
    }
    const grows = () => { for (const { say, of } of all) if (of.some((one) => one.matches('.page'))) say() }
    const shown = vi.spyOn(Element.prototype, 'scrollIntoView').mockImplementation(function (this: Element) { if (this.matches('.editor')) went += 1 })
    let went = 0
    const goes = () => { went = 0; grows(); return went }
    let opened = 0
    const openIt = async () => {
      close() // which takes what stands in for the browser away
      vi.stubGlobal('ResizeObserver', Sizes)
      const page = await search()
      await later(opened += 5000) // the clock begins anew with each page here, and the last key was of the one before
      await page.click(page.link('Retention'))
      await ready(page)
      return page
    }
    let page = await openIt()
    expect([goes(), goes()]).toEqual([1, 1])
    await page.press('F3')
    expect([goes(), goes()]).toEqual([0, 0]) // the reader went on
    for (const hold of ['wheel', 'pointerdown']) {
      page = await openIt()
      expect(goes()).toBe(1)
      page.all('.editor')[0]?.dispatchEvent(new Event(hold, { bubbles: true, composed: true }))
      expect(goes(), hold).toBe(0)
    }
    await openIt()
    expect(goes()).toBe(1)
    document.dispatchEvent(new Event('visibilitychange'))
    expect(goes()).toBe(0) // and who comes back finds it as it was left
    await openIt()
    expect(goes()).toBe(1)
    await later(2001)
    expect(goes()).toBe(0) // and never for long
    const listens = vi.spyOn(window, 'addEventListener')
    page = await openIt()
    const holds = listens.mock.calls.flatMap(([hold, , how]) => (hold === 'wheel' && typeof how === 'object' && how.signal ? [how.signal] : []))
    expect(holds.map(({ aborted }) => aborted)).toEqual([false])
    await page.click(page.the('.crumbs a', 'Knowledge base'))
    expect([holds.map(({ aborted }) => aborted), all.filter(({ of }) => of.some((one) => one.matches('.page')))]).toEqual([[true], []]) // nothing keeps the page that was left
    listens.mockRestore()
    page = await openIt()
    expect(goes()).toBe(1)
    page.button('Versions').focus()
    await page.press('Home')
    expect(goes()).toBe(0) // which scrolls too
    shown.mockRestore()
  })
  it('goes on with F3 from anywhere on the page, and Esc puts them out', async () => {
    const page = await search()
    await page.click(page.link('Retention'))
    await ready(page)
    page.button('Versions').focus()
    await page.press('F3')
    expect([lineOf(page), bar(page)]).toEqual(['Orders end.', ['2 of 2 places']])
    await page.press('Shift+F3')
    expect(lineOf(page)).toBe('We keep the orders for seven years.')
    await page.press('Escape')
    expect([lit(page), bar(page)]).toEqual([[], []])
    expect(await taken(page, 'F3')).toBe(false) // the browser's again
  })
  it.each([
    ['Personal’s document from a tenant', { id: `personal:${ID}`, level: 'personal', read_only: true }, `/l/acme/documents/personal%3A${ID}`],
    ['a design', { kind: 'design' }, `/l/acme/design/${ID}`],
  ])('opens %s at its line as well', async (_what, more, address) => {
    const found = hit(more)
    const its = encodeURIComponent(found.id)
    const text = { ...DOCS.document, id: found.id, title: 'Retention', kind: found.kind, text: TEXT, draft: false, read_only: found.level === 'personal' }
    const page = await search({
      [`${AT}/search`]: { artifacts: [found], more: false }, [`${AT}/designs/${its}`]: { ...REAL.designs.design, id: ID, title: 'Retention' }, [`${AT}/documents/${its}`]: text,
      [`${AT}/artifacts/${its}`]: { ...DOCS.linked, links: [] }, [`POST ${AT}/artifacts/${its}/visit`]: {}, [`${AT}/designs/templates`]: REAL.designs.templates,
    })
    await page.click(page.link('Retention'))
    await ready(page)
    expect([location.pathname, lineOf(page), lit(page)]).toEqual([address, 'We keep the orders for seven years.', ['orders', 'Orders']])
  })
  it('stands at the start of a text that says it no longer, and says so in one line', async () => {
    const page = await search({}, TEXT.replace('for seven years', 'for five years'))
    await page.click(page.link('Retention'))
    await ready(page)
    expect([lineOf(page), bar(page)]).toEqual(['# Keep', ['The line it was found by is not there any more, or was changed since: this word stands in 2 places']])
  })
  it('says that none of the words is in the text now', async () => {
    const page = await search({}, '# Keep\n\nNothing.\n')
    await page.click(page.link('Retention'))
    await ready(page)
    expect(bar(page)).toEqual(['The line it was found by is not there any more, or was changed since: this word is not in the text now'])
    expect(page.button('Next match').getAttribute('aria-disabled')).toBe('true')
  })
  it('says so of several words', async () => {
    const page = await search({}, TEXT.replace('for seven years', 'for five years'))
    await page.fill('Search everything', 'orders keep')
    await later(700)
    await page.click(page.link('Retention'))
    await ready(page)
    expect(bar(page)).toEqual(['The line it was found by is not there any more, or was changed since: these words stand in 4 places'])
  })
  it('goes to the line and brings the text in sight', async () => {
    const [lines, texts] = [vi.spyOn(EditorView, 'scrollIntoView'), vi.spyOn(Element.prototype, 'scrollIntoView')]
    const page = await search()
    await page.click(page.link('Retention'))
    await ready(page)
    expect(lines).toHaveBeenCalledWith(editor(page).state.selection.main.head, { y: 'center' })
    expect(texts.mock.contexts).toContain(page.all('.editor')[0])
    vi.restoreAllMocks()
  })
  it('opens by the words that it was found by, not by those typed since', async () => {
    const page = await search({ [`${AT}/search`]: ({ query }: Asked) => (query.text === 'orders' ? { artifacts: [hit()], more: false } : new Promise(() => undefined)) })
    await page.fill('Search everything', 'orders of nobody')
    await later(700) // it is looked for, and nothing came yet
    await page.click(page.link('Retention'))
    await ready(page)
    expect(page.the('.lit-bar', '').textContent).toContain('Found by “orders”')
  })
  it('opens one that was found by its name alone where its cursor was', async () => {
    const page = await search({ [`${AT}/search`]: { artifacts: [hit({ snippet: 'Retention of **orders**', in_text: undefined })], more: false } })
    await page.click(page.link('Retention'))
    await ready(page)
    expect([lineOf(page), lit(page), bar(page)]).toEqual(['# Keep', [], []])
  })
  it('opens it so beside, by Alt+Enter on its row', async () => {
    const page = await search()
    page.link('Retention').focus()
    await page.press('Alt+Enter')
    await ready(page)
    expect([location.pathname, page.all('.beside-page .editor').length, lineOf(page), lit(page)]).toEqual(['/l/acme/search', 1, 'We keep the orders for seven years.', ['orders', 'Orders']])
  })
})

describe('whoever went on meanwhile', () => {
  /** The document's answer, and its text, wait until this is called. */
  function held(): { answers: Answers; come: () => void } {
    let come = () => {}
    const there = new Promise<void>((over) => { come = over })
    const text = served()[`${AT}/documents/${ID}`]
    return { answers: { [`${AT}/documents/${ID}`]: async () => { await there; return text } }, come: () => { come() } }
  }
  it('keeps the focus: a text beside opens at its line, lit, and takes no letter of theirs', async () => {
    const { answers, come } = held()
    const page = await search(answers)
    page.link('Retention').focus()
    await page.press('Alt+Enter')
    const field = page.all('main input[type=search]')[0]
    field?.focus()
    come()
    await ready(page)
    await later(600)
    expect(document.activeElement).toBe(field)
    expect([lineOf(page), lit(page)]).toEqual(['We keep the orders for seven years.', ['orders', 'Orders']])
  })
  it('has the focus in it who did nothing since', async () => {
    const { answers, come } = held()
    const page = await search(answers)
    page.link('Retention').focus()
    await page.press('Alt+Enter')
    come()
    await ready(page)
    await later(600)
    expect(document.activeElement).toBe(page.all('.beside-page .editor')[0])
  })
  it('sees what they looked for last, also while the text of the first is on its way', async () => {
    let there = () => {}
    loading.until = new Promise<void>((over) => { there = over })
    const second = '…te. Nothing of note. Nothing of note. We keep the orders for **seven** years. Nothing of note. Nothing of note. Nothing of not…'
    const page = await search({ [`${AT}/search`]: ({ query }: Asked) => ({ artifacts: [hit(query.text === 'seven' ? { snippet: second } : {})], more: false }) })
    await page.click(page.link('Retention'))
    await settled()
    await lookFor(page, 'seven')
    await page.press('Enter')
    await settled()
    there()
    await ready(page)
    loading.until = Promise.resolve()
    expect([lit(page), page.the('.lit-bar', '').textContent?.includes('Found by “seven”')]).toEqual([['seven'], true])
  })
  it.each(['Alt+E', 'Ctrl+F'])('has the page’s keys again when the text never comes, though %s was pressed for it', async (keys) => {
    let fails: (why: Error) => void = () => undefined
    loading.until = new Promise<void>((_, no) => { fails = no })
    const page = await search()
    await page.click(page.link('Retention'))
    await settled()
    expect(await taken(page, keys)).toBe(true) // it waits for the text, and what is typed next would be the text's
    fails(new Error('gone'))
    await later(50)
    loading.until = Promise.resolve()
    expect(page.all('.editor-side .error')).toHaveLength(1)
    await page.press('G')
    await page.press('K')
    await settled()
    expect(location.pathname).toBe('/l/acme/tasks')
  })
  it('leaves Ctrl+F to the browser then', async () => {
    loading.until = Promise.reject(new Error('gone'))
    loading.until.catch(() => undefined)
    const page = await search()
    await page.click(page.link('Retention'))
    await later(50)
    loading.until = Promise.resolve()
    expect(page.all('.editor-side .error')).toHaveLength(1)
    expect(await taken(page, 'Ctrl+F')).toBe(false)
  })
  it.each(['a document', 'templates/:name', 'scratch'])('and names no key into it: %s', async (path) => {
    const ways = () => keysNow().flatMap(({ lines }) => lines.map(({ does }) => does)).filter((does) => /^Into the (text|SQL)$/.test(does))
    const { address, answers } = addresses.find((one) => one.path === path) ?? { address: HERE, answers: served() }
    await open(address, answers)
    await later(50)
    ;(focusedNow() as HTMLElement).blur() // a document opens with the cursor in its text
    expect(ways()).toHaveLength(1)
    close()
    loading.until = Promise.reject(new Error('gone'))
    loading.until.catch(() => undefined)
    await open(address, answers)
    await later(50)
    loading.until = Promise.resolve()
    expect(ways()).toEqual([])
  })
})

it('takes the cursor to the line in a text that is read-only here too', async () => {
  const theirs = served()[`${AT}/documents/${ID}`] as object
  const page = await search({ [`${AT}/documents/${ID}`]: { ...theirs, level: 'personal', read_only: true } })
  await page.click(page.link('Retention'))
  await ready(page)
  expect(editor(page).state.readOnly).toBe(true)
  expect([lineOf(page), document.activeElement]).toEqual(['We keep the orders for seven years.', page.all('.editor')[0]])
})

describe('where it goes from there', () => {
  it('has the words with it, beside and in another tab, until they are put out', async () => {
    const page = await search()
    await page.click(page.link('Retention'))
    await ready(page)
    await page.press('Alt+J')
    await ready(page, 1)
    expect([lineOf(page, 1), lit(page, 1)]).toEqual(['We keep the orders for seven years.', ['orders', 'Orders']])
  })
  it('has none any more, once they were put out: beside, with the sides swapped, and in its tab', async () => {
    const page = await search()
    await page.click(page.link('Retention'))
    await ready(page)
    await page.press('Escape')
    await page.press('Alt+J')
    await ready(page, 1)
    expect([lit(page, 0), lit(page, 1), page.all('.lit-bar').length]).toEqual([[], [], 0])
    await page.click(page.button('Swap sides'))
    await ready(page, 1)
    expect([lit(page, 0), lit(page, 1), page.all('.lit-bar').length]).toEqual([[], [], 0])
  })
  it('has none any more in its tab either, when its reader comes back from another one', async () => {
    const page = await search()
    await page.click(page.link('Retention'))
    await ready(page)
    await page.press('Escape')
    await page.click(page.button('Open this page in a new tab'))
    await ready(page)
    expect(page.all('.open-tab')).toHaveLength(2)
    await page.press('Alt+PageUp')
    await ready(page)
    expect([page.all('.open-tab').map((one) => one.classList.contains('on')), lit(page), page.all('.lit-bar').length]).toEqual([[true, false], [], 0])
    await page.press('Alt+J') // from there it goes on as any other page
    await ready(page, 1)
    expect([lit(page, 1), page.all('.lit-bar').length]).toEqual([[], 0])
  })
  it('is still lit on this side when the other one puts them out', async () => {
    const page = await search()
    await page.click(page.link('Retention'))
    await ready(page)
    await page.press('Alt+J')
    await ready(page, 1)
    page.all('.editor')[1]?.focus()
    await page.press('Escape')
    expect([lit(page, 0).length, lit(page, 1)]).toEqual([2, []])
    expect((window.history.state as { found?: string }).found).toBeTruthy()
  })
  it('is a step of its own in a tab of its own, and the same in this one', async () => {
    const page = await search()
    await page.click(page.link('Retention'))
    await ready(page)
    const steps = window.history.length
    await page.click(page.button('Open this page in a new tab'))
    await ready(page)
    expect([window.history.length, lit(page).length]).toEqual([steps + 1, 2])
  })
  it('names what was found anew in each page that is loaded: no name of one before says anything', async () => {
    const name = (to: ReturnType<typeof atWords>) => (typeof to === 'string' ? '' : to.state.found)
    const before = name(atWords(HERE, { id: ID, text: 'orders', snippet: SNIPPET }))
    vi.resetModules()
    const { atWords: again } = await import('../src/sought')
    const after = Array.from({ length: 40 }, (_, at) => name(again(HERE, { id: ID, text: `${at}`, snippet: SNIPPET })))
    expect(after).not.toContain(before)
  })
})

describe('coming back', () => {
  it('Back finds the text as it was left: lit, and the cursor where its reader went', async () => {
    const page = await search()
    await page.click(page.link('Retention'))
    await ready(page)
    await page.press('F3')
    await page.click(page.the('.crumbs a', 'Knowledge base'))
    window.history.back()
    await later(50)
    await ready(page)
    expect([lineOf(page), lit(page)]).toEqual(['Orders end.', ['orders', 'Orders']])
  })
  it('Back lights nothing that was put out', async () => {
    const page = await search()
    await page.click(page.link('Retention'))
    await ready(page)
    await page.press('Escape')
    await page.click(page.the('.crumbs a', 'Knowledge base'))
    window.history.back()
    await later(50)
    await ready(page)
    expect([lit(page), bar(page)]).toEqual([[], []])
  })
  it('a page that was loaded anew knows nothing of it, and opens as from anywhere', async () => {
    window.history.replaceState({ found: 'another page 1' }, '', HERE)
    const page = await open(HERE, served())
    await ready(page)
    expect([lineOf(page), lit(page)]).toEqual(['# Keep', []])
  })
})

describe('from Ctrl+K', () => {
  it('opens at the line, also in the document that is open already, and Back leads out of that', async () => {
    const page = await open('/l/acme/knowledge', served())
    await lookFor(page, 'orders')
    await page.press('Enter')
    await ready(page)
    expect([lineOf(page), lit(page).length]).toEqual(['We keep the orders for seven years.', 2])
    const steps = window.history.length
    await page.press('Escape')
    await lookFor(page, 'orders')
    await page.press('Enter')
    await later(50)
    expect([lineOf(page), lit(page).length, window.history.length]).toEqual(['We keep the orders for seven years.', 2, steps])
  })
  it('opens by the words that it was found by, not by those typed since', async () => {
    const page = await open('/l/acme/knowledge', served(TEXT, { [`${AT}/search`]: ({ query }: Asked) => (query.text === 'orders' ? { artifacts: [hit()], more: false } : new Promise(() => undefined)) }))
    await lookFor(page, 'orders')
    await page.fill('Search and commands', 'orders keep')
    await page.click(page.the('.palette-pick', 'Retention'))
    await ready(page)
    expect(page.the('.lit-bar', '').textContent).toContain('Found by “orders”')
  })
  it('opens one whose name was typed where it was left, and shows no line of its text', async () => {
    const page = await open('/l/acme/tasks', served(TEXT, { [`${AT}/search`]: { artifacts: [hit({ name: 'Orders' })], more: false } }))
    await lookFor(page, 'orders')
    expect(page.the('.palette-pick', 'Orders').textContent).not.toContain('seven')
    await page.press('Enter')
    await ready(page)
    expect([lineOf(page), lit(page)]).toEqual(['# Keep', []])
  })
})

describe('Ctrl+F', () => {
  const field = () => (document.activeElement?.shadowRoot?.activeElement as HTMLInputElement | null)?.name
  it('goes into the text and its find, from a button beside it too', async () => {
    const page = await open(HERE, served())
    await ready(page)
    page.button('Versions').focus()
    expect(await taken(page, 'Ctrl+F')).toBe(true)
    expect(field()).toBe('search')
  })
  it('throws nothing in a browser, which gives a field the focus as its text is picked', async () => {
    vi.spyOn(HTMLInputElement.prototype, 'select').mockImplementation(function (this: HTMLInputElement) { this.focus() })
    const failed = vi.fn()
    window.addEventListener('error', failed)
    const page = await open(HERE, served())
    await ready(page)
    page.button('Versions').focus()
    await page.press('Ctrl+F')
    window.removeEventListener('error', failed)
    expect([field(), failed.mock.calls.length]).toEqual(['search', 0])
    vi.restoreAllMocks()
  })
  it('waits for a text that is not there yet, and opens the find of that', async () => {
    let there = () => {}
    loading.until = new Promise<void>((over) => { there = over })
    const page = await open(HERE, served())
    await settled()
    expect([page.all('.editor').length, page.all('.editor')[0]?.shadowRoot]).toEqual([1, null])
    page.button('Versions').focus()
    expect(await taken(page, 'Ctrl+F')).toBe(true)
    there()
    await ready(page)
    await settled()
    expect(field()).toBe('search')
    loading.until = Promise.resolve()
  })
  it('waits for the answer too, and is no page’s that has none', async () => {
    let come: (answer: object) => void = () => undefined
    let page = await open(HERE, served(TEXT, { [`${AT}/documents/${ID}`]: () => new Promise((ok) => { come = ok }) }))
    expect(page.all('.editor')).toEqual([])
    expect(await taken(page, 'Ctrl+F')).toBe(true)
    come(served()[`${AT}/documents/${ID}`] as object)
    await ready(page)
    await settled()
    expect(field()).toBe('search')
    close()
    page = await open(HERE, served(TEXT, { [`${AT}/documents/${ID}`]: refused(404, 'DOCUMENT_NOT_FOUND', 'no such document', 'Look in the trash.') }))
    expect(await taken(page, 'Ctrl+F')).toBe(false)
  })
  it('gives the page its keys back when the answer it waits for is that there is none', async () => {
    let come: (answer: object) => void = () => undefined
    const page = await open(HERE, served(TEXT, { [`${AT}/documents/${ID}`]: () => new Promise((ok) => { come = ok }) }))
    await page.press('Ctrl+F')
    expect(isTextAwaited('find')).toBe(true)
    come(refused(404, 'DOCUMENT_NOT_FOUND', 'no such document', 'Look in the trash.'))
    await settled()
    expect(isTextAwaited('find')).toBe(false)
  })
  it('waits for the answer of the daily log too', async () => {
    let come: (answer: object) => void = () => undefined
    const page = await open('/l/acme/daily', { ...served(), [`${AT}/daily/today`]: DAILY.offered, [`POST ${AT}/artifacts/${LOG}/visit`]: {}, [`${AT}/documents/${LOG}`]: () => new Promise((ok) => { come = ok }) })
    expect(page.all('.editor')).toEqual([])
    expect(await taken(page, 'Ctrl+F')).toBe(true)
    come({ ...DOCS.document, id: LOG, kind: 'daily log', text: '## Log\n\nOne.\n' })
    await ready(page)
    await settled()
    expect(field()).toBe('search')
  })
  it('puts out what a search lit', async () => {
    const page = await search()
    await page.click(page.link('Retention'))
    await ready(page)
    await page.press('Ctrl+F')
    expect([field(), lit(page), bar(page)]).toEqual(['search', [], []])
  })
  it('is the browser’s on a page with no text', async () => {
    const page = await open('/l/acme/knowledge', served())
    expect(await taken(page, 'Ctrl+F')).toBe(false)
  })
  it('goes into the daily log', async () => {
    const page = await open('/l/acme/daily', { ...served(), [`${AT}/daily/today`]: DAILY.offered, [`POST ${AT}/artifacts/${LOG}/visit`]: {}, [`${AT}/documents/${LOG}`]: { ...DOCS.document, id: LOG, kind: 'daily log', text: '## Log\n\nOne.\n' } })
    await ready(page)
    ;(document.activeElement as HTMLElement | null)?.blur()
    expect(await taken(page, 'Ctrl+F')).toBe(true)
    expect(field()).toBe('search')
  })
  it('of two texts is that of the one with the focus, and of neither the one that had it last', async () => {
    const page = await open(HERE, served())
    await ready(page)
    await page.press('Alt+J')
    await ready(page, 1)
    const [left, right] = page.all('.editor')
    right?.focus()
    await page.press('Ctrl+F')
    expect(document.activeElement === right).toBe(true)
    page.all('header button')[0]?.focus()
    await page.press('Ctrl+F')
    expect(document.activeElement === right).toBe(true)
    page.all('main button')[0]?.focus()
    await page.press('Ctrl+F')
    expect(document.activeElement === left).toBe(true)
  })
})

