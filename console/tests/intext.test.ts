// What a document shows inside its text (`![[name]]`), and the files that are pasted or dropped
// into one, with the server's own answers.
import { EditorView } from '@codemirror/view'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { type Component, defineComponent, h } from 'vue'
import '../src/screens/documents/InText.vue' // loaded before the page asks for it
import type { Card, Offered, Planned, Shown } from '../src/screens/library/shapes'
import { notice } from '../src/notices'
import { undoNow as undoIn } from '../src/undoing'
import { keepers } from '../src/screens/documents/keeper'
import type { Document } from '../src/screens/documents/shapes'
import { artifactOf, REAL } from './answers'
import { type Answers, type Asked, carrying, close, hand, later, madeBy, open, refused, settled, type ShownPage, undoneBy } from './page'

const { documents: DOCS, library: said } = REAL
const LEVEL = '/api/levels/acme'
const ID = DOCS.document.id
const SHOWN = said.shown.shown as Record<string, Shown | null>
/** When the library's part of a text comes, which each document asks for as it opens. */
const late = vi.hoisted(() => ({ comes: () => Promise.resolve() }))
vi.mock('../src/lazy', async (actual) => {
  const { lazily } = await actual<typeof import('../src/lazy')>()
  const again = (load: () => Promise<Component>, part: string): Component => defineComponent({
    inheritAttrs: false,
    setup(_, { attrs }) {
      const one = lazily(() => late.comes().then(load), part)
      return () => h(one, attrs)
    },
  })
  return { lazily: (load: () => Promise<Component>, part?: string) => (part ? again(load, part) : lazily(load)) }
})
const undoNow = (level: string) => undoIn(level, () => undefined)
let now: Document & { text: string }
let made = 0

const planned = (file: Offered, more: Partial<Planned> = {}): Planned =>
  ({ title: file.title ?? file.name, free: null, there: null, same_size: false, asks: false, refused: null, title_refused: null, takes_over: null, ...more })
/** A document with `text`, and a library that takes files; `plan` says more of one. */
function served(text: string, more: Answers = {}, plan: (file: Offered) => Partial<Planned> = () => ({})): Answers {
  now = { ...DOCS.document, text }
  const about = () => ({ edit: now.edit, draft: now.draft, draft_at: null, latest: now.latest })
  const take = ({ body }: Asked) => {
    const { text: other = now.text } = body as { text?: string }
    now = { ...now, text: other, edit: now.edit + 1, draft: true }
    return { ...DOCS.saved, ...DOCS.drafted, ...about(), name: null }
  }
  return {
    [`${LEVEL}/documents`]: DOCS.list,
    [`${LEVEL}/documents/words`]: DOCS.words,
    [`${LEVEL}/documents/${ID}`]: ({ query }: Asked) => (query.unless_edit === String(now.edit) ? { ...now, text: null } : now),
    [`${LEVEL}/documents/${ID}/versions`]: DOCS.versions,
    [`POST ${LEVEL}/documents/${ID}/draft`]: take,
    [`POST ${LEVEL}/documents/${ID}/save`]: take,
    [`POST ${LEVEL}/documents/${ID}/shown`]: ({ body }: Asked) => ({ shown: Object.fromEntries((body as { links: string[] }).links.map((link) => [link, SHOWN[link] ?? null])) }),
    [`POST ${LEVEL}/artifacts/${ID}/visit`]: {},
    [`${LEVEL}/artifacts/${ID}`]: { ...artifactOf('linked'), artifact: { ...artifactOf('linked').artifact, id: ID, type: 'document' } },
    [`POST ${LEVEL}/library/plan`]: ({ body }: Asked) => ({ files: (body as { files: Offered[] }).files.map((file) => planned(file, plan(file))), most: 5 * 2 ** 30, asks_above: 2 ** 30 }),
    [`POST ${LEVEL}/library/send`]: ({ body }: Asked) => {
      const { name, title = name } = body as { name: string; title?: string }
      const id = `NEW${(made += 1)}`
      return { ...said.added, id, name, title, added: true, embed: `![[${title}]]`, ...madeBy(id, { operation: 'docs.library_put' }) }
    },
    ...more,
  }
}
const root = (page: ShownPage) => page.all('.editor')[0]?.shadowRoot as ShadowRoot
const view = (page: ShownPage): EditorView => {
  const editor = EditorView.findFromDOM(root(page)?.querySelector('.cm-content') as HTMLElement)
  if (!editor) throw new Error(`no editor: ${page.text}`)
  return editor
}
async function show(answers: Answers, at = `/l/acme/documents/${ID}`): Promise<ShownPage> {
  const page = await open(at, answers)
  await vi.waitFor(async () => { await settled(); view(page) }, { timeout: 5000 })
  await later(300) // typing has rested
  return page
}
const file = (name: string, text = name) => new File([text], name, { lastModified: 1 })
async function give(page: ShownPage, what: 'paste' | 'drop', files: File[], folders: string[] = []): Promise<void> {
  hand(what, view(page).contentDOM, carrying(files, folders))
  await settled()
}
const cursor = (page: ShownPage, at: number) => view(page).dispatch({ selection: { anchor: at } })
const textIn = (page: ShownPage) => view(page).state.doc.toString()
const shownIn = (page: ShownPage) => [...root(page).querySelectorAll<HTMLElement>('.cm-shows > *')]
const bodies = (page: ShownPage, path: string) => page.of(path, 'POST').map(({ body }) => body)

beforeEach(() => { made = 0; late.comes = () => Promise.resolve() })
afterEach(async () => {
  for (const keeper of [...keepers]) keeper.drop()
  close()
})

describe('what a text shows', () => {
  const PICTURE = '![[whiteboard.png]]'
  it('is a picture, or a card with the name, the type and the size', async () => {
    const page = await show(served(`# Plan\n${PICTURE}\n![[kick-off.pptx]]\n`))
    const [picture, card] = shownIn(page)
    const id = SHOWN[PICTURE]?.id
    expect(picture?.querySelector('img')?.getAttribute('src')).toBe(`${LEVEL}/library/${id}/file`)
    expect([picture?.querySelector('img')?.alt, picture?.getAttribute('href')]).toEqual(['whiteboard.png', `/l/acme/library/${id}`])
    expect(card?.textContent).toBe('PPTXkick-off.pptxPPTX file · 13 B')
    expect(bodies(page, '/shown')).toEqual([{ links: [PICTURE, '![[kick-off.pptx]]'] }])
    expect([textIn(page), page.of('/draft', 'POST')]).toEqual([`# Plan\n${PICTURE}\n![[kick-off.pptx]]\n`, []])
  })
  it('is a card in place of a picture that the browser can’t draw', async () => {
    const page = await show(served(PICTURE))
    shownIn(page)[0]?.querySelector('img')?.dispatchEvent(new Event('error'))
    expect(shownIn(page)[0]?.textContent).toBe('PNGwhiteboard.pngPNG image · 48 B')
  })
  it('opens the file’s page with a click, in the console', async () => {
    const page = await show(served('![[kick-off.pptx]]'))
    await page.click(shownIn(page)[0] as HTMLElement)
    expect(window.location.pathname).toBe(`/l/acme/library/${SHOWN['![[kick-off.pptx]]']?.id}`)
  })
  it('leaves a click with Ctrl, Shift or another button to the browser, which opens a tab', async () => {
    const page = await show(served('![[kick-off.pptx]]'))
    const [card] = shownIn(page)
    const taken: boolean[] = []
    card?.parentElement?.addEventListener('click', (event) => {
      taken.push(event.defaultPrevented)
      event.preventDefault() // what a browser would do with it is not tried here
    })
    for (const how of [{ ctrlKey: true }, { metaKey: true }, { shiftKey: true }, { altKey: true }, { button: 1 }]) {
      card?.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, ...how }))
    }
    expect(taken).toEqual([false, false, false, false, false])
    await settled()
    expect(window.location.pathname).toBe(`/l/acme/documents/${ID}`)
  })
  it('says a title that hides something as it is, also of a picture', async () => {
    const title = '![[whiteboard.png]]'
    const one = { ...(SHOWN[title] as Shown), title: 'a\u202egnp.exe' }
    const page = await show(served(PICTURE, { [`POST ${LEVEL}/documents/${ID}/shown`]: { shown: { [title]: one } } }))
    expect(shownIn(page)[0]?.querySelector('img')?.alt).toBe('a⟨202E⟩gnp.exe')
  })
  it('says what is not there: in the trash, missing, or nothing of that name', async () => {
    const text = '![[old.csv]]\n![[grants request]]\n![[Nobody]]\n![[A decision]]\n![[A design]]\n![[orders]]'
    const decision: Shown = { id: 'DOC', title: 'A decision', is: 'document', name: null, kind: 'decision', type: null, size: null, status: 'active', restore_by: null, missing: false }
    const page = await show(served(text, {
      [`POST ${LEVEL}/documents/${ID}/shown`]: { shown: { ...SHOWN, '![[A decision]]': decision, '![[A design]]': { ...decision, id: 'DES', title: 'A design', kind: 'design' }, '![[orders]]': { ...decision, id: 'QRY', title: 'orders', is: 'query', kind: null, status: 'archived' } } },
    }))
    expect(shownIn(page).map((one) => one.textContent)).toEqual([
      expect.stringMatching(/^CSV“old.csv” is in the trash until \d+ Jan \d\d:\d\d\. Open it$/),
      'PDFThe file of “Grants request” is missing. Open it',
      'No file of the library is called “Nobody”.',
      '“A decision” is no file of the library, so nothing of it shows here. Open it',
      '“A design” is no file of the library, so nothing of it shows here. Open it',
      '“orders” is no file of the library, so nothing of it shows here. Open it',
    ])
    expect(shownIn(page)[0]?.querySelector('time')?.title).toMatch(/^2027-01-\d\d \d\d:\d\d:\d\d$/) // the whole moment, as on any page
    expect(shownIn(page).map((one) => one.querySelector('a')?.getAttribute('href'))).toEqual([
      `/l/acme/library/${SHOWN['![[old.csv]]']?.id}`, `/l/acme/library/${SHOWN['![[grants request]]']?.id}`, undefined, '/l/acme/documents/DOC', '/l/acme/design/DES', '/l/acme/artifacts/QRY',
    ])
  })
  it('is asked again now and then, and only while the text shows something', async () => {
    let there: Shown | null = null
    const page = await show(served(PICTURE, { [`POST ${LEVEL}/documents/${ID}/shown`]: () => ({ shown: { [PICTURE]: there } }) }))
    expect(shownIn(page)[0]?.textContent).toContain('No file of the library')
    there = SHOWN[PICTURE] as Shown
    await later(20_000)
    expect(shownIn(page)[0]?.querySelector('img')).toBeTruthy()
    view(page).dispatch({ changes: { from: 0, to: PICTURE.length, insert: 'x' } })
    await later(300)
    const asked = page.of('/shown', 'POST').length
    await later(40_000)
    expect(page.of('/shown', 'POST')).toHaveLength(asked)
  })
  it('is asked about once typing rests, and not for each letter', async () => {
    const page = await show(served('![[a]]'))
    for (const letter of 'bcd') view(page).dispatch({ changes: { from: 4, insert: letter } })
    await later(300)
    expect(bodies(page, '/shown')).toEqual([{ links: ['![[a]]'] }, { links: ['![[adcb]]'] }])
  })
  it('is followed as the text has it, with its `!`', async () => {
    const page = await show(served(PICTURE, { [`POST ${LEVEL}/documents/${ID}/follow`]: { names: { id: 'F1', type: 'library_file', name: 'whiteboard.png', status: 'active', heading: null } } }))
    cursor(page, 6)
    await page.press('Ctrl+Enter', view(page).contentDOM)
    expect(bodies(page, '/follow')).toEqual([{ target: PICTURE }])
    expect(window.location.pathname).toBe('/l/acme/library/F1')
  })
})

describe('a preset that a text shows', () => {
  const PRESETS = REAL.in_text.shown.shown as Record<string, Shown | null>
  const NIGHTLY = '![[preset:nightly]]'
  const its = (changed: Record<string, Shown | null> = {}): Answers => ({
    [`POST ${LEVEL}/documents/${ID}/shown`]: ({ body }: Asked) => ({ shown: Object.fromEntries((body as { links: string[] }).links.map((link) => [link, { ...PRESETS, ...changed }[link] ?? null])) }),
  })
  const linksOf = (one: Element | undefined) => [...(one?.querySelectorAll('a') ?? [])].map((a) => [a.textContent, a.getAttribute('href')])
  const LAST = PRESETS[NIGHTLY]?.preset?.last_run

  it('says letters that hide in its name', async () => {
    const [link, preset] = ['![[preset:nightly]]', PRESETS[NIGHTLY] as Shown]
    const page = await show(served(NIGHTLY, its({ [link]: { ...preset, title: 'night\u202Ely' } })))
    expect(shownIn(page)[0]?.querySelector('b')?.textContent).toBe('night⟨202E⟩ly')
  })
  it('is a card with its name, what it calls, its last run here and the way to run it', async () => {
    const page = await show(served(`# Every night\n\n${NIGHTLY}\n![[preset:count-folders]]\n`, its()))
    const [card, never] = shownIn(page)
    expect(card?.className).toContain('cm-shows-card')
    expect(card?.querySelector('b')?.textContent).toBe('nightly')
    expect(card?.textContent).toMatch(/^nightlystorage\.listsucceeded .+Run in acme…$/)
    expect(linksOf(card)).toEqual([[expect.stringMatching(/^succeeded (today|yesterday|\d+ [A-Z][a-z]{2}) \d\d:\d\d$/), `/l/acme/runs/${LAST}`], ['Run in acme…', '/l/acme/presets/nightly']])
    expect(card?.querySelector('.cm-dot')?.className).toContain('ran-success')
    expect(never?.textContent).toBe('count-foldersstorage.listnot run here yetRun in acme…')
  })
  it('is run by nothing here: Run opens its form, filled in, and the text stays as it is typed', async () => {
    const PRESET = { ...REAL.preset, name: 'nightly' }
    const page = await show(served(NIGHTLY, { ...its(), [`${LEVEL}/presets/nightly`]: PRESET, [`${LEVEL}/presets/nightly/run`]: REAL.again.whole }))
    await later(60_000)
    cursor(page, 5)
    expect(page.asked.filter(({ path }) => path.includes('/presets/'))).toEqual([])
    await page.click(shownIn(page)[0]?.querySelectorAll('a')[1] as HTMLElement)
    await later(1000)
    expect(window.location.pathname).toBe('/l/acme/presets/nightly')
    expect(page.all('form, .run-form').length).toBeGreaterThan(0)
    // and only its own button there starts it
    expect(page.asked.filter(({ method, path }) => method === 'POST' && !/\/(shown|visit|seen|days|place|command)$/.test(path)).map(({ path }) => path)).toEqual([])
    expect(now.text).toBe(NIGHTLY)
  })
  it('opens with Ctrl+Enter in its link too', async () => {
    const page = await show(served(NIGHTLY, { ...its(), [`POST ${LEVEL}/documents/${ID}/follow`]: { names: { id: 'P1', type: 'preset', name: 'nightly', status: 'active', heading: null } } }))
    cursor(page, 6)
    await page.press('Ctrl+Enter', view(page).contentDOM)
    expect(window.location.pathname).toBe('/l/acme/presets/nightly')
  })
  it('is refused as personal’s in a tenant, with the way to a copy, or to the tenant’s own', async () => {
    const [ownIs, noOwn] = ['![[personal:preset:nightly]]', '![[personal:folders]]']
    const page = await show(served(`${ownIs}\n${noOwn}`, its({ [noOwn]: { ...(PRESETS[noOwn] as Shown), preset: { ...(PRESETS[noOwn]?.preset as Card), own: false } } })))
    const [own, none] = shownIn(page)
    expect(none?.textContent).toBe('“folders” is Personal’s preset, and acme runs only its own: take a copy first. Use here…')
    expect(linksOf(none)).toEqual([['Use here…', '/l/acme/presets/personal%3Afolders']])
    expect(own?.textContent).toBe('“nightly” is Personal’s preset, and acme runs only its own, which it has under that name. Open acme’s')
    expect(linksOf(own)).toEqual([['Open acme’s', '/l/acme/presets/nightly']])
    expect(shownIn(page).every((one) => one.classList.contains('cm-shows-line'))).toBe(true)
  })
  it('says what is not there: gone, archived, without a call, or one that can’t run now', async () => {
    const card = (more: Partial<Card> | null): Shown => ({ ...(PRESETS[NIGHTLY] as Shown), preset: more && { ...(PRESETS[NIGHTLY]?.preset as Card), ...more } })
    const changed = { '![[a]]': card(null), '![[b]]': card({ runs: false }), '![[c]]': card({ runs: false, operation: null }) }
    const text = ['![[preset:nobody]]', '![[personal: preset:x|the load]]', '![[preset:old-count]]', '![[a]]', '![[b]]', '![[c]]']
    const page = await show(served(text.join('\n'), its(changed)))
    expect(shownIn(page).map((one) => one.textContent)).toEqual([
      'No preset is called “nobody” here. See the presets there are',
      'No preset is called “x|the load” here. See the presets there are',
      'The preset “old-count” is archived, so nothing runs it here. Open it',
      'The preset “nightly” could not be read. Open it',
      'The preset “nightly” can’t run now. Its page says why',
      'The preset “nightly” has no call to make: its save did not finish. Open it',
    ])
    expect(shownIn(page).map((one) => one.querySelector('a')?.getAttribute('href'))).toEqual([
      '/l/acme/presets', '/l/acme/presets', `/l/acme/artifacts/${PRESETS['![[preset:old-count]]']?.id}`, '/l/acme/presets/nightly', '/l/acme/presets/nightly', '/l/acme/presets/nightly',
    ])
  })
  it('has its card alone on a line, a step of a list too; between words only a line says what it is', async () => {
    const text = [`1. ${NIGHTLY}`, `- [ ] ${NIGHTLY}  `, `> ${NIGHTLY}`, `Then ${NIGHTLY}`, `${NIGHTLY} at 2`, `${NIGHTLY} ${NIGHTLY}`].join('\n\n')
    const page = await show(served(text, its()))
    const looks = shownIn(page).map((one) => (one.classList.contains('cm-shows-card') ? 'card' : one.textContent))
    const between = '“nightly” is a preset: alone on a line it shows as a card with Run. Open it'
    expect(looks).toEqual(['card', 'card', 'card', between, between, between, between])
    // the other words of its line go, and it is alone
    const at = textIn(page).indexOf('Then ')
    view(page).dispatch({ changes: { from: at, to: at + 5 } })
    expect(shownIn(page)[3]?.className).toContain('cm-shows-card')
  })
  it('says how a run went that ended since, asked once for all cards', async () => {
    let said = PRESETS[NIGHTLY] as Shown
    const page = await show(served(`${NIGHTLY}\n`.repeat(3) + '![[preset:count-folders]]', { [`POST ${LEVEL}/documents/${ID}/shown`]: ({ body }: Asked) => ({ shown: Object.fromEntries((body as { links: string[] }).links.map((link) => [link, link === NIGHTLY ? said : PRESETS[link] ?? null])) }) }))
    expect(bodies(page, '/shown')).toEqual([{ links: [NIGHTLY, '![[preset:count-folders]]'] }])
    said = { ...said, preset: { ...(said.preset as Card), last_status: 'failed', last_run: 'R2' } }
    await later(16_000)
    expect(shownIn(page)[2]?.textContent).toMatch(/failed/)
    expect(linksOf(shownIn(page)[2])[0]?.[1]).toBe('/l/acme/runs/R2')
    expect(bodies(page, '/shown')).toHaveLength(2)
  })
  it('is read-only with its document and can be opened all the same', async () => {
    const page = await show({ ...served(NIGHTLY, its()), [`${LEVEL}/documents/${ID}`]: { ...DOCS.document, text: NIGHTLY, status: 'archived' } })
    expect(linksOf(shownIn(page)[0]).at(-1)).toEqual(['Run in acme…', '/l/acme/presets/nightly'])
  })
})

describe('a file that comes into a text', () => {
  it('goes to the library and shows at the cursor, with one Undo for both', async () => {
    const asked: unknown[] = []
    const page = await show(served('One two.', { [`POST ${LEVEL}/changes/NEW2/undo`]: ({ body }: Asked) => { asked.push([body, now.text]); return said.deleted } }))
    cursor(page, 4)
    await give(page, 'paste', [file('board.png'), file('plan.pdf')])
    expect(textIn(page)).toBe('One ![[board.png]]\n![[plan.pdf]]two.')
    expect(bodies(page, '/library/send')).toEqual([{ name: 'board.png', confirm: false, bytes: 'board.png' }, { name: 'plan.pdf', confirm: false, bytes: 'plan.pdf' }])
    expect(notice.value).toMatchObject({ text: 'Added 2 files to acme’s library, and the text shows them.' })
    await later(3000)
    expect(now.text).toBe('One ![[board.png]]\n![[plan.pdf]]two.') // it is kept as anything that is typed
    await undoNow('acme')
    await settled()
    expect([textIn(page), asked]).toEqual(['One two.', [[{ with: ['NEW1'] }, 'One two.']]]) // the console has the text without them by then
    expect(notice.value).toMatchObject({ text: 'Undone: Added 2 files to acme’s library, and the text shows them.', hint: 'The files are in the library’s trash for 30 days.' })
  })
  it('is asked for by /file, goes where that was typed, and can be the same one again', async () => {
    const page = await show(served('One two.'))
    const picker = page.the('input[type=file]', '') as HTMLInputElement
    const asked = vi.spyOn(picker, 'click').mockReturnValue(undefined)
    const pick = async (...files: File[]) => {
      Object.defineProperty(picker, 'files', { value: files, configurable: true })
      picker.dispatchEvent(new Event('change'))
      await settled()
    }
    await later(500) // an Enter right after the page came is not for the text
    cursor(page, 4)
    for (const letter of '/file') view(page).dispatch(view(page).state.replaceSelection(letter), { userEvent: 'input.type' })
    expect(asked).not.toHaveBeenCalled()
    await page.press('ArrowDown', view(page).contentDOM) // behind words nothing is marked by itself
    await page.press('Enter', view(page).contentDOM)
    expect([asked.mock.calls.length, textIn(page)]).toEqual([1, 'One two.'])
    await pick() // the browser's question was left without one
    expect([textIn(page), page.sent]).toEqual(['One two.', []])
    for (const letter of '/file') view(page).dispatch(view(page).state.replaceSelection(letter), { userEvent: 'input.type' })
    await page.press('ArrowDown', view(page).contentDOM)
    await page.press('Enter', view(page).contentDOM)
    await pick(file('board.png'))
    expect([textIn(page), picker.value]).toEqual(['One ![[board.png]]two.', ''])
    await pick(file('other.png')) // nobody asked for it
    expect(textIn(page)).toBe('One ![[board.png]]two.')
  })
  it('gets the moment as its name when it is a picture without one', async () => {
    const page = await show(served(''))
    await give(page, 'paste', [file('image.png')])
    expect(textIn(page)).toMatch(/^!\[\[Pasted image \d{4}-\d\d-\d\d \d\d\.\d\d\.\d\d\.png\]\]$/)
    await give(page, 'drop', [file('image.png')]) // a drop is of a file that has its name
    expect(textIn(page)).toContain('![[image.png]]')
  })
  it('gets a free title when its own is taken, as it is added: another may have got it by then', async () => {
    const taken = said.plan.files[4] as Planned
    const page = await show(served('', {
      [`POST ${LEVEL}/library/send`]: { ...said.added, id: 'NEW', name: 'Whiteboard.png', title: 'Whiteboard (2).png', added: true, embed: '![[Whiteboard (2).png]]' },
    }, () => taken))
    await give(page, 'drop', [file('Whiteboard.png')])
    expect(bodies(page, '/library/send')).toEqual([{ name: 'Whiteboard.png', confirm: false, bytes: 'Whiteboard.png' }])
    expect(textIn(page)).toBe('![[Whiteboard (2).png]]')
  })
  it('that is there already is only shown, and its Undo leaves it where it is', async () => {
    const there = { id: 'OLD', title: 'the board.png', status: 'active', missing: false, embed: '![[the board.png]]' }
    const page = await show(served('', {}, () => ({ there })))
    await give(page, 'drop', [file('board.png')])
    expect([textIn(page), page.sent]).toEqual(['![[the board.png]]', []])
    expect(notice.value?.text).toBe('“the board.png” is in acme’s library already, and the text shows it.')
    await undoNow('acme')
    expect([textIn(page), page.of('/undo', 'POST')]).toEqual(['', []])
  })
  it('that is in the trash comes back from there, and goes back with Undo', async () => {
    const there = { id: 'OLD', title: 'old.csv', status: 'trashed', missing: false, embed: '![[old.csv]]' }
    const page = await show(served('', {
      [`POST ${LEVEL}/library/OLD/restore`]: () => ({ id: 'OLD', title: 'old.csv', ...undoneBy() }),
    }, () => ({ there })))
    await give(page, 'drop', [file('old.csv')])
    expect(textIn(page)).toBe('![[old.csv]]')
    expect(notice.value?.text).toBe('“old.csv” is back from the trash of acme’s library, and the text shows it.')
    await undoNow('acme')
    expect([textIn(page), page.of('/undo', 'POST').length]).toEqual(['', 1])
  })
  it('that is in the trash stays there with why, or may be back when the answer got lost', async () => {
    const there = { id: 'OLD', title: 'old.csv', status: 'trashed', missing: false, embed: '![[old.csv]]' }
    const its = `POST ${LEVEL}/library/OLD/restore`
    const page = await show(served('x', { [its]: refused(409, 'CATALOG_BUSY', 'why', 'how') }, () => ({ there })))
    await give(page, 'drop', [file('old.csv')])
    expect(notice.value).toMatchObject({ text: 'Nothing was added to acme’s library, and the text is as it was.', warnings: [{ code: 'CATALOG_BUSY', message: '“old.csv” is in the trash, and could not be restored: why', hint: 'how' }] })
    page.answers[its] = () => { throw new TypeError('Failed to fetch') }
    await give(page, 'drop', [file('old.csv')])
    expect(notice.value).toMatchObject({ text: 'What was added to acme’s library is not known, and the text is as it was.', warnings: [{ message: expect.stringMatching(/^“old\.csv” was in the trash, and may be restored or not: the connection broke/) }] })
  })
  it('that one of the library is missing goes back to it', async () => {
    const there = { id: 'LOST', title: 'Grants', status: 'active', missing: true, embed: '![[Grants]]' }
    const page = await show(served('', { [`POST ${LEVEL}/library/send`]: { ...said.added, id: 'LOST', title: 'Grants', added: false, embed: '![[Grants]]' } }, () => ({ there })))
    await give(page, 'drop', [file('found.pdf')])
    expect(textIn(page)).toBe('![[Grants]]')
    expect(notice.value?.text).toBe('“Grants” has its file again, and the text shows it.')
  })
  it('whose answer got lost is not said to be left out', async () => {
    const page = await show(served('x', { [`POST ${LEVEL}/library/send`]: () => { throw new Error('lost') } }))
    await give(page, 'drop', [file('a.pdf')])
    await later(500)
    expect(textIn(page)).toBe('x')
    expect(notice.value).toMatchObject({ failed: true, text: 'What was added to acme’s library is not known, and the text is as it was.' })
  })
  it('that can’t be added leaves the text as it is, and says why; the others are shown', async () => {
    const refusal = said.plan.files.find(({ refused: why }) => why)?.refused
    const page = await show(served('x', {}, ({ name }) => ({ refused: name === 'film.mov' ? refusal : null, asks: name === 'talk.mp4' })))
    await give(page, 'drop', [file('film.mov')], ['Slides'])
    expect(textIn(page)).toBe('x')
    expect(notice.value).toMatchObject({ failed: true, text: 'Nothing was added to acme’s library, and the text is as it was.' })
    expect(notice.value?.warnings?.map(({ message }) => message)).toEqual([
      '“Slides” is a folder, which a page can’t read', expect.stringContaining('“film.mov”: the file holds'),
    ])
    await give(page, 'drop', [file('talk.mp4'), file('a.png')])
    expect(textIn(page)).toContain('![[a.png]]')
    expect(notice.value).toMatchObject({ failed: true, text: 'Added “a.png” to acme’s library, and the text shows it.' })
    expect(notice.value?.warnings).toMatchObject([{ message: expect.stringContaining('toft asks before it copies so much'), hint: expect.stringContaining('Library page') }])
  })
  it('that fails on its way leaves the text as it is', async () => {
    const page = await show(served('x', { [`POST ${LEVEL}/library/send`]: refused(409, 'DISK_FULL', 'the disk is full', 'Make room.') }))
    await give(page, 'drop', [file('a.png')])
    expect([textIn(page), notice.value?.failed]).toEqual(['x', true])
    expect(notice.value?.warnings).toMatchObject([{ message: '“a.png”: the disk is full', hint: 'Make room.' }])
  })
  it('stays where it is when the text around it was changed since, and Undo says so', async () => {
    const page = await show(served(''))
    await give(page, 'drop', [file('a.png')])
    view(page).dispatch({ changes: { from: 4, insert: 'b' } })
    await undoNow('acme')
    expect(textIn(page)).toBe('![[ab.png]]')
    expect(notice.value).toMatchObject({ failed: true, hint: expect.stringContaining('the text was changed there') })
    expect(page.of('/undo', 'POST')).toEqual([])
  })
  it('is refused by a text that is read-only, with why', async () => {
    const page = await show({ ...served('x'), [`${LEVEL}/documents/${ID}`]: { ...DOCS.document, text: 'x', status: 'trashed' } })
    await give(page, 'paste', [file('a.png')])
    expect(notice.value).toMatchObject({ failed: true, text: 'This text takes no file.', hint: 'It is in the trash: restore it first' })
    expect(page.of('/library/plan', 'POST')).toEqual([])
  })
  it('says how far it is once it takes a while, and can be stopped', async () => {
    const page = await show(served('x', { [`POST ${LEVEL}/library/send`]: () => new Promise(() => undefined) }))
    await give(page, 'drop', [file('film.mp4', 'x'.repeat(1000)), file('b.png')])
    await later(500)
    page.sent[0]?.gone(250)
    await settled()
    expect(page.the('[role=status]', 'film.mp4').textContent).toMatch(/Adding “film.mp4” to the library: 25%.*1 more file waits/s)
    await page.click(page.button('Stop'))
    expect([page.sent.length, page.sent[0]?.stopped, textIn(page)]).toEqual([1, true, 'x'])
    expect(notice.value).toMatchObject({ text: 'Stopped: nothing was added, and the text is as it was.' })
    expect(page.all('.adding-line')).toEqual([])
  })
  it('may be in the library when it was stopped once all of it had gone', async () => {
    const page = await show(served('x', { [`POST ${LEVEL}/library/send`]: () => new Promise(() => undefined) }))
    await give(page, 'drop', [file('a.png'), file('b.png')])
    await later(500)
    page.sent[0]?.all()
    await page.click(page.button('Stop'))
    expect(notice.value).toMatchObject({ text: 'What was added to acme’s library is not known, and the text is as it was.', failed: true, warnings: [{ message: expect.stringMatching(/^“a\.png”: it was stopped once all/) }] })
  })
  it('pasted right after another is shown after it, and both before what is typed meanwhile', async () => {
    const answers: (() => void)[] = []
    const page = await show(served('One two.', {
      [`POST ${LEVEL}/library/send`]: ({ body }: Asked) => new Promise((done) => {
        const { name } = body as { name: string }
        answers.push(() => done({ ...said.added, id: name, title: name, added: true, embed: `![[${name}]]`, ...undoneBy() }))
      }),
    }))
    cursor(page, 4)
    for (const name of ['a.png', 'b.png', 'c.png']) await give(page, 'paste', [file(name)])
    view(page).dispatch({ changes: { from: 4, insert: 'and ' }, selection: { anchor: 8 } })
    for (const nth of [0, 1, 2]) {
      answers[nth]?.()
      await settled()
    }
    expect(textIn(page)).toBe('One ![[a.png]]![[b.png]]![[c.png]]and two.')
    await undoNow('acme')
    expect(textIn(page)).toBe('One ![[a.png]]![[b.png]]and two.')
  })
  it('stops when the page is left; what was added by then is said, and can be taken back', async () => {
    const answers: (() => void)[] = []
    const page = await show(served('x', {
      [`POST ${LEVEL}/library/send`]: ({ body }: Asked) => new Promise((done) => {
        const { name } = body as { name: string }
        answers.push(() => done({ ...said.added, id: name, title: name, added: true, embed: `![[${name}]]`, ...undoneBy() }))
      }),
    }))
    await give(page, 'drop', [file('a.png'), file('b.png')])
    answers[0]?.()
    await settled()
    await page.click(page.the('nav a', 'Runs'))
    await later(500)
    expect(page.sent.map(({ stopped }) => stopped)).toEqual([false, true])
    expect(now.text).toBe('x')
    expect(notice.value).toMatchObject({ text: 'Added “a.png” to acme’s library, but its page was left before the text showed it. 1 other was stopped.' })
    await undoNow('acme')
    expect(page.of('/changes/RUN1/undo', 'POST')).toHaveLength(1)
  })
})

describe('files that come before the part that takes them', () => {
  const lost = () => Promise.reject(new TypeError('Failed to fetch'))
  const waiting = (page: ShownPage) => page.all('.editor-side [role=status]').map((one) => one.textContent).join(' ')
  it('wait for it, each of them, and are all added', async () => {
    let comes: () => void = () => undefined
    late.comes = () => new Promise((ok) => { comes = ok })
    const page = await show(served('Notes\n'))
    cursor(page, 6)
    await give(page, 'paste', [file('a.pdf')])
    await give(page, 'paste', [file('b.pdf'), file('c.pdf')])
    await later(300)
    expect(waiting(page)).toContain('3 files wait')
    expect([textIn(page), page.of('/library/send', 'POST')]).toEqual(['Notes\n', []])
    comes()
    await later(300)
    expect(waiting(page)).not.toContain('wait')
    for (const name of ['a.pdf', 'b.pdf', 'c.pdf']) expect(textIn(page).split(`![[${name}]]`)).toHaveLength(2)
  })
  it('are added once Try again has loaded it', async () => {
    late.comes = lost
    const page = await show(served('Notes\n'))
    cursor(page, 6)
    await give(page, 'paste', [file('a.pdf')])
    await later(300)
    expect(page.the('.not-answered', '').textContent).toContain('the files in the text could not be loaded')
    expect(waiting(page)).toContain('1 file waits')
    late.comes = () => Promise.resolve()
    await page.press('Alt+T')
    await later(300)
    expect(textIn(page)).toBe('Notes\n![[a.pdf]]')
  })
  it('are named when the page is left before it came', async () => {
    late.comes = lost
    const page = await show(served('Notes\n'))
    await give(page, 'paste', [file('a.pdf')])
    await page.click(page.the('nav a', 'Vault'))
    expect(notice.value?.text).toBe('The page was left before “a.pdf” could be added.')
  })
})
