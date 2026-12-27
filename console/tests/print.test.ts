// A document that is printed, or saved as a PDF by the browser's own dialog: what goes on the paper, and
// when. No test opens that dialog: `window.print` is a stand-in that looks at the page at that moment.
import { EditorView } from '@codemirror/view'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Drawn } from '../src/diagrams/draw'
import css from '../src/style.css?raw'
import '../src/screens/documents/InText.vue' // loaded before the page asks for it
import type { Shown } from '../src/screens/library/shapes'
import { keepers } from '../src/screens/documents/keeper'
import type { Document } from '../src/screens/documents/shapes'
import { pageIn } from '../src/levels'
import { beside } from '../src/tabs'
import { artifactOf, REAL } from './answers'
import { type Answers, type Asked, close, later, open, refused, settled, type ShownPage } from './page'

const drawing = vi.hoisted(() => ({ draw: (text: string): Promise<unknown> => new Promise(() => text) }))
/** The console's proof before a picture has an address: the console asks for one each time. */
const proof = vi.hoisted(() => ({ once: (): Promise<void> => Promise.resolve() }))
vi.mock('../src/recognise', async (original) => ({ ...await original<object>(), onceSure: () => proof.once() }))
vi.mock('../src/diagrams/draw', () => ({ draw: (text: string) => drawing.draw(text), drawnBefore: () => undefined }))

const { documents: DOCS, daily: DAILY } = REAL
const AT = '/api/levels/acme'
const ID = DOCS.document.id
const FILES = REAL.library.shown.shown as Record<string, Shown | null>
const PRESETS = REAL.in_text.shown.shown as Record<string, Shown | null>
let now: Document & { text: string }
/** What was on the paper each time the dialog would have opened, and what the page was called then. */
let printed: { paper: string; title: string; element: HTMLElement }[] = []
let print: ReturnType<typeof vi.fn>

function served(text: string, more: Answers = {}): Answers {
  now = { ...DOCS.document, title: 'Load <b>plan</b>', kind: 'runbook', fields: {}, own_fields: {}, text, version: 7, latest: 7, draft: false, updated_at: '2026-12-21T09:30:00.000+00:00' }
  return {
    [`${AT}/documents/words`]: DOCS.words,
    [`${AT}/documents/${ID}`]: ({ query }: Asked) => (query.unless_edit === String(now.edit) ? { ...now, text: null } : now),
    [`${AT}/documents/${ID}/versions`]: DOCS.versions,
    [`${AT}/artifacts/${ID}`]: { ...artifactOf('linked'), artifact: { ...artifactOf('linked').artifact, id: ID, type: 'document' } },
    [`POST ${AT}/artifacts/${ID}/visit`]: {},
    [`POST ${AT}/documents/${ID}/draft`]: ({ body }: Asked) => { now = { ...now, text: (body as { text: string }).text, edit: now.edit + 1, draft: true, version: null }; return { ...DOCS.drafted, edit: now.edit, latest: now.latest, draft: true } },
    [`POST ${AT}/documents/${ID}/shown`]: ({ body }: Asked) => ({ shown: Object.fromEntries((body as { links: string[] }).links.map((link) => [link, FILES[link] ?? PRESETS[link] ?? null])) }),
    ...more,
  }
}
const editor = (page: ShownPage): EditorView => EditorView.findFromDOM(page.all('.editor')[0]?.shadowRoot?.querySelector('.cm-content') as HTMLElement) as EditorView
async function show(text: string, more: Answers = {}, at = `documents/${ID}`): Promise<ShownPage> {
  const page = await open(`/l/acme/${at}`, served(text, more))
  await vi.waitFor(async () => { await settled(); if (!editor(page)) throw new Error('no editor') }, { timeout: 5000 })
  await later(300)
  return page
}
const paper = () => document.querySelector<HTMLElement>('body > .printed')
/** The pictures that the browser was asked for, by the paper and by the page; and the addresses that it has. */
let loading: HTMLImageElement[] = []
const has = new Set<string>()
const src = Object.getOwnPropertyDescriptor(HTMLImageElement.prototype, 'src') as PropertyDescriptor
const PICTURE = `${AT}/library/${FILES['![[whiteboard.png]]']?.id}/file`
/** Those of the paper came, or failed: the page shows its own. */
async function fetched(what: 'load' | 'error' = 'load'): Promise<void> {
  for (const one of loading.splice(0)) if (!one.isConnected) one.dispatchEvent(new Event(what))
  await settled()
}
/** The browser's own Print, by Ctrl+P or its menu: it tells the page, and then waits for nothing. */
async function browser(): Promise<void> {
  window.dispatchEvent(new Event('beforeprint'))
  for (let step = 0; step < 20; step += 1) await Promise.resolve() // what comes without a wait, and no more
  look()
}
const over = async () => { window.dispatchEvent(new Event('afterprint')); await settled() }
async function byMenu(page: ShownPage): Promise<void> {
  await page.press('Alt+U')
  await page.click(page.button('Print or save as PDF'))
}
function look(): void {
  const element = paper()?.cloneNode(true) as HTMLElement
  printed.push({ element, paper: element?.textContent ?? '', title: document.title })
}

beforeEach(() => {
  [printed, loading] = [[], []]
  has.clear()
  drawing.draw = () => new Promise(() => undefined)
  proof.once = () => Promise.resolve()
  Object.defineProperty(HTMLImageElement.prototype, 'src', { ...src, set(this: HTMLImageElement, to: string) {
    src.set?.call(this, to)
    loading.push(this)
    if (has.has(to)) Object.defineProperties(this, { complete: { value: true }, naturalWidth: { value: 300 } })
  } })
  print = vi.fn(() => {
    window.dispatchEvent(new Event('beforeprint')) // as a browser does then
    look()
  })
  vi.stubGlobal('print', print)
})
afterEach(() => {
  for (const keeper of [...keepers]) keeper.drop()
  window.dispatchEvent(new Event('afterprint'))
  close()
  vi.unstubAllGlobals()
  Object.defineProperty(HTMLImageElement.prototype, 'src', src)
})

describe('a document that is printed', () => {
  it('has its title, its version and all of its text on paper, by the menu and by the browser’s own key, and goes from the page then', async () => {
    const lines = Array.from({ length: 600 }, (_, at) => `line${at}`)
    const page = await show(`## Steps\n\n${lines.join('\n\n')}\n`)
    const [asked, called] = [page.asked.length, document.title]
    await byMenu(page)
    expect(print).toHaveBeenCalledTimes(1)
    const [first] = printed
    expect(first?.element.querySelector('h1')?.textContent).toBe('Load <b>plan</b>')
    expect(first?.element.querySelector('.printed-about')?.textContent).toMatch(/^runbook · acme · version 7 · changed 2026-12-21$/)
    expect(first?.element.querySelector('h2')?.textContent).toBe('Steps')
    expect(first?.paper.match(/line\d+/g)).toEqual(lines)
    expect(first?.title).toBe('Load <b>plan</b>') // the name that the PDF gets
    expect(paper()).not.toBeNull()
    await over()
    expect([paper(), document.title]).toEqual([null, called])
    await browser()
    expect(printed).toHaveLength(2)
    expect([printed[1]?.paper, printed[1]?.title]).toEqual([first?.paper, 'Load <b>plan</b>'])
    document.title = '(1) acme · toft' // a job ended meanwhile
    await over()
    expect([paper(), document.title]).toEqual([null, '(1) acme · toft'])
    // it is a look: nothing was asked or changed for it, and the dialog is the browser's own that time
    expect(page.asked.slice(asked).filter(({ method }) => method !== 'GET')).toEqual([])
    expect(print).toHaveBeenCalledTimes(1)
    expect(page.text).not.toContain('On the paper')
  })
  it('leaves Ctrl+P to the browser', async () => {
    const page = await show('One.')
    const event = new KeyboardEvent('keydown', { key: 'p', code: 'KeyP', keyCode: 80, ctrlKey: true, bubbles: true, cancelable: true })
    editor(page).contentDOM.dispatchEvent(event)
    expect([event.defaultPrevented, print.mock.calls.length]).toEqual([false, 0])
  })
  it('has what was typed last, and says that no version has it yet', async () => {
    const page = await show('One.')
    editor(page).dispatch({ changes: { from: 4, insert: ' Two.' }, userEvent: 'input.type' })
    await browser()
    expect(printed[0]?.paper).toContain('One. Two.')
    expect(printed[0]?.paper).toContain('version 7 and what was typed since')
  })
  it('does not say its title twice when the text begins with it', async () => {
    await show('# Load <b>plan</b>\n\nOne.')
    await browser()
    const [head, about] = printed[0]?.element.children ?? []
    expect([head?.tagName, head?.textContent, about?.className]).toEqual(['H1', 'Load <b>plan</b>', 'printed-about'])
    expect(printed[0]?.element.querySelectorAll('h1')).toHaveLength(1)
  })
  it('waits for its pictures and its diagrams, and has the words of its files and presets', async () => {
    let drawn: (answer: Drawn) => void = () => undefined
    const page = await show('![[whiteboard.png]]\n\n![[kick-off.pptx]]\n\n1. ![[preset:nightly]]\n\n![[Nobody]]\n\n```mermaid\nflowchart LR\n```\n')
    drawing.draw = () => new Promise<unknown>((done) => { drawn = done })
    const before = page.of('/shown', 'POST').length
    await byMenu(page)
    expect(print).not.toHaveBeenCalled()
    expect(page.of('/shown', 'POST')).toHaveLength(before + 1)
    expect(paper()?.textContent).toContain('whiteboard.png (PNG image · 48 B)')
    expect(loading.filter((one) => !one.isConnected).map((one) => one.getAttribute('src'))).toEqual([PICTURE])
    drawn({ src: 'data:image/svg+xml,x', dark: 'data:image/svg+xml,dark', kind: 'flowchart', width: 300, height: 100, said: [] })
    await settled()
    expect(print).not.toHaveBeenCalled()
    await byMenu(page) // pressed again meanwhile: once is enough, and there is nothing to say of it
    expect(page.text).not.toContain('print this one after it')
    await fetched()
    expect(print).toHaveBeenCalledTimes(1)
    const [{ element, paper: said }] = printed as [(typeof printed)[number]]
    expect([...element.querySelectorAll('img')].map((one) => one.alt)).toEqual(['whiteboard.png', 'a drawing of the flowchart'])
    expect(element.querySelectorAll('img')[1]?.src).toBe('data:image/svg+xml,x') // the light one, whatever look the page has
    expect(element.querySelector('pre')).toBeNull()
    expect(said).toContain('kick-off.pptx (PPTX file · 13 B)')
    expect(said).toContain('Preset nightly (storage.list)')
    expect(said).toContain('Nobody (nothing has that name)')
    expect(element.querySelectorAll('button, a[href^="/"], input')).toHaveLength(0)
    await over()
    expect(page.text).not.toContain('On the paper')
  })
  it('is printed all the same without what can’t be shown, and says so on paper', async () => {
    const page = await show('![[whiteboard.png]]\n\n```mermaid\nflowchart LR\n```\n')
    drawing.draw = () => Promise.resolve({ fault: 'it has no arrows', line: 2 })
    await byMenu(page)
    await fetched('error')
    expect(printed[0]?.paper).toContain('whiteboard.png (PNG image · 48 B)')
    expect(printed[0]?.element.querySelector('pre')?.textContent).toBe('flowchart LR')
    expect(printed[0]?.paper).toContain('Not drawn: line 2: it has no arrows')
  })
  it('says the day until which a file is in the trash, as `tomorrow` is wrong a day later', async () => {
    const DAY = 86_400_000
    const page = await show('![[whiteboard.png]]', { [`POST ${AT}/documents/${ID}/shown`]: ({ body }: Asked) => ({ shown: Object.fromEntries((body as { links: string[] }).links.map((link) => [link, { ...FILES[link], status: 'trashed', restore_by: new Date(Date.now() + DAY).toISOString() }])) }) })
    await byMenu(page)
    await settled()
    expect(printed[0]?.paper).toMatch(/“whiteboard\.png” is in the trash until 20\d\d-\d\d-\d\d\./)
  })
  it('by the browser’s own key has the pictures that were there already, and says how many were not', async () => {
    const page = await show('![[whiteboard.png]]\n\nWords')
    await browser()
    expect(printed[0]?.element.querySelectorAll('img')).toHaveLength(0)
    expect(printed[0]?.paper).toContain('whiteboard.png')
    await over()
    expect(page.text).toContain('On the paper 1 picture is there by its name only: it was not loaded.')
    // the page offers to wait for it
    await page.press('Alt+D')
    await fetched()
    expect(print).toHaveBeenCalledTimes(1)
    expect(printed[1]?.element.querySelectorAll('img')).toHaveLength(1)
    await over()
  })
  it('by the browser’s own key has a picture that the page showed, and asks nobody for it', async () => {
    const page = await show('![[whiteboard.png]]\n\nWords')
    const [shown] = loading.filter((one) => one.isConnected)
    expect(shown?.getAttribute('src')).toBe(PICTURE)
    Object.defineProperties(shown, { naturalWidth: { value: 300 }, naturalHeight: { value: 200 } })
    shown?.dispatchEvent(new Event('load'))
    proof.once = () => new Promise(() => undefined) // a dialog waits for no proof
    loading = []
    await browser()
    const copy = printed[0]?.element.querySelector('canvas')
    expect([copy?.width, copy?.height, copy?.getAttribute('aria-label')]).toEqual([300, 200, 'whiteboard.png'])
    expect(printed[0]?.paper).not.toContain('whiteboard.png')
    expect(loading).toEqual([])
    await over()
    expect(page.text).not.toContain('On the paper')
  })
  it('says after it when the console did not tell what a link shows', async () => {
    const page = await show('![[whiteboard.png]] ![[kick-off.pptx]]')
    page.answers[`POST ${AT}/documents/${ID}/shown`] = refused(409, 'CATALOG_BUSY', 'why', 'how')
    await byMenu(page)
    expect(printed[0]?.paper).toContain('whiteboard.png kick-off.pptx')
    await over()
    expect(page.text).toContain('On the paper 2 pictures are there by their names only: they were not loaded.')
  })
  it('asks what its links show in questions that the server takes', async () => {
    const page = await show('words')
    const links = Array.from({ length: 450 }, (_, at) => `![[nothing ${at}]]`)
    const questions = () => page.asked.filter(({ path }) => path.endsWith('/shown')).map(({ body }) => (body as { links: string[] }).links)
    editor(page).dispatch({ changes: { from: 0, insert: `words\n\n${links.join('\n\n')}\n\n` } })
    const before = questions().length
    await byMenu(page)
    await vi.waitFor(() => expect(print).toHaveBeenCalledTimes(1))
    expect(questions().slice(before).map(({ length }) => length).every((length) => length <= 200)).toBe(true)
    expect(new Set(questions().flat())).toEqual(new Set(links))
    expect(printed[0]?.paper).not.toContain('[[')
  })
  it('waits no longer than it may, and says that it waits', async () => {
    const page = await show('![[whiteboard.png]] and words')
    await byMenu(page)
    await later(1500)
    expect(page.text).toContain('Getting the pictures of “Load <b>plan</b>” for the paper…')
    expect(print).not.toHaveBeenCalled()
    await later(20_000)
    expect(print).toHaveBeenCalledTimes(1)
    expect(printed[0]?.paper).toContain('whiteboard.png')
  })
  it('is printed without a picture whose console went away, and gives that no address', async () => {
    const page = await show('![[whiteboard.png]] and words')
    let back = (): void => undefined
    proof.once = () => new Promise((done) => { back = done })
    loading = []
    await byMenu(page)
    await later(21_000)
    expect(print).toHaveBeenCalledTimes(1)
    expect(printed[0]?.paper).toContain('whiteboard.png')
    back()
    await settled()
    expect(loading).toEqual([])
  })
  it('is not printed once its page was left, nor is any other page as if it were one', async () => {
    const page = await show('![[whiteboard.png]]')
    await byMenu(page)
    expect(paper()).not.toBeNull()
    await page.click(page.the('.crumbs a', 'Knowledge base'))
    await later(21_000)
    expect([print.mock.calls.length, paper()]).toEqual([0, null])
    window.dispatchEvent(new Event('beforeprint'))
    expect(paper()).toBeNull()
  })
  it('is printed anew where the browser never said that it was done', async () => {
    const page = await show('Some words.')
    await byMenu(page)
    editor(page).dispatch({ changes: { from: 0, insert: 'More. ' }, userEvent: 'input.type' })
    await byMenu(page)
    expect(printed.map(({ paper: said }) => said.includes('More. Some words.'))).toEqual([false, true])
    editor(page).dispatch({ changes: { from: 0, insert: 'And. ' }, userEvent: 'input.type' })
    await browser()
    expect(printed[2]?.paper).toContain('And. More. Some words.')
    expect(document.querySelectorAll('body > .printed')).toHaveLength(1)
  })
  it('is one in the trash too', async () => {
    await show('Some words.', { [`${AT}/documents/${ID}`]: () => ({ ...now, status: 'trashed', restore_by: '2027-01-21T14:00:00.000+00:00' }) })
    await browser()
    expect(printed[0]?.paper).toContain('Some words.')
    expect(printed[0]?.element.querySelector('.printed-about')?.textContent).toContain('trashed')
  })
  it('is a day’s log on its own page', async () => {
    const id = DAILY.offered.id as string
    await show('', {
      [`${AT}/daily/today`]: DAILY.offered, [`${AT}/daily/2026-12-14`]: DAILY.offered, [`${AT}/daily/due`]: REAL.due,
      [`${AT}/documents/${id}`]: { ...DAILY.log, text: '- [ ] Ask the DBA\n' },
      [`${AT}/artifacts/${id}`]: artifactOf('linked'),
    }, 'daily')
    await browser()
    expect(printed[0]?.paper).toContain('☐ Ask the DBA')
  })
  it('is the one that the reader is in, of two beside each other, and else the page’s own', async () => {
    const other = { ...DOCS.document, id: DAILY.offered.id as string, title: 'Beside', text: 'The other one.' }
    const page = await show('Its own.', {
      [`${AT}/documents/${other.id}`]: other, [`${AT}/documents/${other.id}/versions`]: DOCS.versions, [`${AT}/artifacts/${other.id}`]: artifactOf('linked'),
    })
    beside.value = { level: 'acme', place: pageIn('acme', 'documents', other.id) }
    await vi.waitFor(async () => { await settled(); expect(page.all('.beside-page .editor')).toHaveLength(1) }, { timeout: 5000 })
    await later(300)
    ;(document.activeElement as HTMLElement | null)?.blur()
    await browser()
    await over()
    page.the('.beside-page', '').focus()
    await browser()
    expect(printed.map(({ title }) => title)).toEqual(['Load <b>plan</b>', 'Beside'])
  })

  describe('beside another one', () => {
    const papers = () => [...document.querySelectorAll('body > .printed')].map((one) => one.textContent ?? '')
    const ofPage = (page: ShownPage, label: string, isBeside: boolean) => page.all('button').filter((one) => !!one.closest('.beside-page') === isBeside && one.textContent?.includes(label))[0] as HTMLElement
    async function two(): Promise<ShownPage> {
      const other = { ...DOCS.document, id: DAILY.offered.id as string, title: 'Beside', text: 'The other one, private.' }
      const page = await show('Its own. ![[whiteboard.png]]', {
        [`${AT}/documents/${other.id}`]: other, [`${AT}/documents/${other.id}/versions`]: DOCS.versions, [`${AT}/artifacts/${other.id}`]: artifactOf('linked'),
      })
      beside.value = { level: 'acme', place: pageIn('acme', 'documents', other.id) }
      await vi.waitFor(async () => { await settled(); expect(page.all('.beside-page .editor')).toHaveLength(1) }, { timeout: 5000 })
      await later(300)
      ;(document.activeElement as HTMLElement | null)?.blur()
      return page
    }
    async function ask(page: ShownPage, isBeside: boolean): Promise<void> {
      if (!page.all('button').some((one) => !!one.closest('.beside-page') === isBeside && one.textContent?.includes('Print or save as PDF'))) await page.click(ofPage(page, 'More', isBeside))
      await page.click(ofPage(page, 'Print or save as PDF', isBeside))
    }

    it('is alone on its paper, which is called after it, wherever the reader went while it waited', async () => {
      const page = await two()
      const called = document.title
      await ask(page, false)
      page.the('.beside-page', '').focus()
      let there: string[] = []
      print.mockImplementation(() => { window.dispatchEvent(new Event('beforeprint')); there = papers(); look() })
      await fetched()
      await vi.waitFor(() => expect(print).toHaveBeenCalledTimes(1))
      expect(there).toHaveLength(1)
      expect(there[0]).toContain('Its own.')
      expect(printed[0]?.title).toBe('Load <b>plan</b>')
      await over()
      expect(papers()).toEqual([])
      expect(document.title).toBe(called)
    })
    it('waits on when the browser prints the other one meanwhile', async () => {
      const page = await two()
      const called = document.title
      await ask(page, false)
      page.the('.beside-page', '').focus()
      await browser()
      expect(papers()).toHaveLength(1)
      expect([printed[0]?.title, printed[0]?.paper]).toEqual(['Beside', expect.stringContaining('The other one, private.')])
      expect(printed[0]?.paper).not.toContain('Its own.')
      await over()
      expect(document.title).toBe(called)
      await fetched()
      await vi.waitFor(() => expect(print).toHaveBeenCalledTimes(1))
      expect([printed[1]?.title, printed[1]?.paper]).toEqual(['Load <b>plan</b>', expect.stringContaining('Its own.')])
      expect(printed[1]?.element.querySelectorAll('img')).toHaveLength(1)
    })
    it('is asked for again while the first waits, and says to wait', async () => {
      const page = await two()
      await ask(page, false)
      await ask(page, true)
      expect(page.text).toContain('is about to be printed: print this one after it')
      await fetched()
      await vi.waitFor(() => expect(print).toHaveBeenCalledTimes(1))
      expect(printed[0]?.title).toBe('Load <b>plan</b>')
      await over()
      await ask(page, true)
      await vi.waitFor(() => expect(print).toHaveBeenCalledTimes(2))
      expect(printed[1]?.title).toBe('Beside')
    })
  })

  it('says on paper what is not laid out, or left out', async () => {
    const page = await show(`${'>'.repeat(5000)} deep`)
    await byMenu(page)
    await vi.waitFor(() => expect(print).toHaveBeenCalledTimes(1))
    expect(printed[0]?.element.querySelector('.printed-about')?.textContent).toContain('version 7')
    expect(printed[0]?.element.querySelector('.printed-about')?.textContent).toContain('The text is as it was typed: ')
  })
  it('is printed by the menu after a Ctrl+P that the browser never said was done', async () => {
    const page = await show('Its own.')
    await browser()
    await byMenu(page)
    await vi.waitFor(() => expect(print).toHaveBeenCalledTimes(1))
    expect(document.querySelectorAll('body > .printed')).toHaveLength(1)
  })
})

it('whatever is printed is light, and what is picked for the page changes nothing of that', () => {
  const [, paper = ''] = css.split('\n@media print {\n  :root {')
  expect(paper.split('}')[0]).toContain('color-scheme: only light;') // whose names have two colours take the light one
  expect(css.match(/[\s;{]color-scheme: (?!only light|light;)/g)).toBeNull() // and no other rule gives a page or a part of it a look
})
it('a graph that is dark has its shapes on paper too', () => {
  // it is drawn again in `beforeprint`, and what is drawn then Edge does again on the paper step by step: the
  // wipe that each layer begins with would take what is under it, unless the layer is a group of its own
  const [, paper = ''] = css.split('\n@media print {\n  :root {')
  expect(paper.split('\n}\n')[0]).toMatch(/\n {2}\.graph canvas \{ opacity: 0\.999; \}/)
})
it('on paper there is the document alone, and no heading at the foot of a page', () => {
  const part = css.split('\n/* a document on paper */\n')[1]?.split(/\n\/\* [^\n]*\*\/\n/)[0] ?? ''
  expect(part).toMatch(/^\.printed \{ display: none; \}/)
  expect(part).toMatch(/@media print \{/)
  expect(part).toMatch(/body:has\(> \.printed\) > :not\(\.printed\) \{ display: none !important; \}/)
  expect(part).toMatch(/:is\(h1, h2, h3, h4, h5, h6\)[^{]*\{[^}]*break-after: avoid;/)
  expect(part).toMatch(/thead \{ display: table-header-group; \}/)
})
