// The outline beside a text: its headings by their words, the one its reader is under, and going to one by a
// press and by keys. It moves nothing while somebody types.
import { EditorView } from '@codemirror/view'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { headsOf, isLong, type Outlined, partAt, readAs } from '../src/editor/heads'
import { partsOf } from '../src/editor/sections'
import { keysNow } from '../src/keys'
import { keepers } from '../src/screens/documents/keeper'
import { beside } from '../src/tabs'
import { REAL } from './answers'
import { editorNow, now, opened, useEditors } from './hands'
import { type Answers, close, focused, later, open, settled, type ShownPage } from './page'

const lines = (text: string) => text.split('\n')

describe('the headings of a text', () => {
  it.each([
    ['**Set** up', 'Set up'], ['*Why* now?', 'Why now?'], ['a * b * c', 'a * b * c'], ['~~Old~~ rules', 'Old rules'], ['The `orders_daily` table', 'The orders_daily table'],
    ['`**as it is**`', '**as it is**'], ['orders_daily_copy', 'orders_daily_copy'], ['_Then_ and __now__', 'Then and now'], ['See [the rules](https://a.b/c_(d) "t")', 'See the rules'],
    ['[[Keep orders]]', 'Keep orders'], ['As in [[Keep orders#Why|why]]', 'As in why'], ['![[chart.png]] of it', 'chart.png of it'], ['5\\. A \\*star\\*', '5. A *star*'],
    ['Tăng   tốc', 'Tăng tốc'], ['*', '*'], ['``a ` b``', 'a ` b'],
  ])('“%s” is read as “%s”', (said, words) => expect(readAs(said)).toBe(words))
  it('each stand as far in as the headings that they stand under, whatever their level is', () => {
    const text = '## A\n# B\n### C\n###### D\n### E\n\nF\n---\n# \n# G\n'
    expect(headsOf(lines(text)).map(({ said, depth }) => [said, depth])).toEqual([['A', 0], ['B', 0], ['C', 1], ['D', 2], ['E', 1], ['F', 1], ['G', 0]])
  })
  it('are those that a link to a section finds: none of a block of code, and one that is underlined', () => {
    const text = '# One\n\n```\n# In code\n```\n\nTwo\n===\n\n    # Indented\n\n#none\n'
    expect(headsOf(lines(text)).map(({ said, at }) => [said, at])).toEqual([['One', 0], ['Two', text.indexOf('Two')]])
    expect(headsOf(lines(text)).map(({ at }) => at)).toEqual([...partsOf(lines(text))].filter((one) => 'said' in one).map(({ at }) => at))
  })
  it('of a very long line are cut, so that no text holds the page up', () => {
    expect(readAs('*a '.repeat(330)).length).toBeLessThanOrEqual(200)
  })
  it.each([
    ['three headings and sixty lines', `# A\n# B\n# C\n${'\n'.repeat(60)}`, true], ['three headings and many letters', `# A\n# B\n# C\n${'word '.repeat(600)}`, true],
    ['three headings alone', '# A\n# B\n# C\n', false], ['two headings, however long', `# A\n# B\n${'word\n'.repeat(900)}`, false],
    ['three headings, one of them in code', `# A\n# B\n\`\`\`\n# C\n\`\`\`\n${'\n'.repeat(60)}`, false],
  ])('make it long: %s', (_, text, is) => expect(isLong(text)).toBe(is))
  it('are of the reader by the cursor while that is in sight, and else by the first line that is', () => {
    const places = [0, 100, 200]
    expect([partAt(places, 150, { from: 90, to: 300 }), partAt(places, 150, { from: 210, to: 300 }), partAt(places, 250, { from: 0, to: 90 }), partAt([10], 3, { from: 0, to: 9 })]).toEqual([1, 2, 0, -1])
  })
})

describe('the editor of a text', () => {
  useEditors()
  let heard: Outlined[] = []
  const shown = (text: string) => { heard = []; return opened(text, { outlined: (its) => { heard.push(its) } }) }
  const last = () => ({ heads: heard.at(-1)?.heads.map(({ said }) => said), now: heard.at(-1)?.now })

  it('says its headings, and under which one its cursor is, once each time that changes', async () => {
    const view = shown('# One\n\nText.\n\n## Two\n\nMore¦.\n')
    await vi.waitFor(() => expect(last()).toEqual({ heads: ['One', 'Two'], now: 1 }))
    view.dispatch({ selection: { anchor: 8 } })
    await vi.waitFor(() => expect(last().now).toBe(0))
    const before = heard.length
    view.dispatch({ selection: { anchor: 9 } })
    await new Promise((ok) => { setTimeout(ok, 60) })
    expect(heard.length).toBe(before)
  })
  it('says one that was typed once its reader rests', async () => {
    const view = shown('# One\n\n¦')
    view.dispatch({ changes: { from: view.state.doc.length, insert: '## Two' }, selection: { anchor: 13 } })
    await new Promise((ok) => { setTimeout(ok, 60) })
    expect(last().heads).toEqual(['One']) // a long text is not read again at each letter
    await vi.waitFor(() => expect(last()).toEqual({ heads: ['One', 'Two'], now: 1 }))
  })
  it('goes to one of them, also to the second of the same words, and where a line came above it since', () => {
    const view = shown('¦# One\n\n## Two\n\n## Two\n\nEnd.\n')
    view.dispatch({ changes: { from: 0, insert: 'New.\n\n' } })
    editorNow()?.goToHead(2)
    expect(now(view)).toBe('New.\n\n# One\n\n## Two\n\n## Two¦\n\nEnd.\n') // what is typed at once leaves it a heading
    editorNow()?.goToHead(9)
    expect(now(view)).toContain('## Two¦\n\nEnd')
    expect(editorNow()?.goTo('Two')).toBe(true) // the first of these, as a link to a section goes there
    expect(now(view)).toBe('New.\n\n# One\n\n## Two¦\n\n## Two\n\nEnd.\n')
  })
  it('is under the heading whose part shows, once its reader scrolled away from the cursor', async () => {
    const view = shown(`¦# One\n${'\n'.repeat(40)}# Two\n${'\n'.repeat(40)}# Three\n${'\n'.repeat(40)}`)
    let gone = 0 // how far it is scrolled, each line being 10 high
    vi.spyOn(view, 'lineBlockAtHeight').mockImplementation((height) => view.lineBlockAt(view.state.doc.line(1 + Math.max(0, Math.floor(height / 10))).from))
    view.scrollDOM.getBoundingClientRect = () => new DOMRect(0, 50, 400, 100)
    view.contentDOM.getBoundingClientRect = () => new DOMRect(0, 50 - gone, 400, 1240)
    const scrollTo = (line: number) => { gone = (line - 1) * 10; view.scrollDOM.dispatchEvent(new Event('scroll')) }
    scrollTo(50)
    await vi.waitFor(() => expect(last().now).toBe(1))
    scrollTo(90)
    await vi.waitFor(() => expect(last().now).toBe(2))
    view.dispatch({ selection: { anchor: view.state.doc.line(87).from } }) // the cursor shows again, in its part
    scrollTo(82)
    await new Promise((ok) => { setTimeout(ok, 60) })
    expect(last().now).toBe(2)
    scrollTo(1)
    await vi.waitFor(() => expect(last().now).toBe(0))
  })
  it('hears another text that was written elsewhere', async () => {
    shown('# One\n¦')
    editorNow()?.show('# Other\n\n# Two\n')
    await vi.waitFor(() => expect(last().heads).toEqual(['Other', 'Two']))
  })
})

const { documents: DOCS, daily: DAILY, designs: DESIGNS } = REAL
const AT = '/api/levels/acme'
const ID = DOCS.document.id
const TEXT = `# Keep\n\n${'Nothing of note.\n'.repeat(30)}\n## The orders\n\n${'Seven years.\n'.repeat(30)}\n## [The customers](https://a.b)\n\nEnd.\n`
const served = (text = TEXT, more: object = {}): Answers => ({
  [`${AT}/documents`]: DOCS.list, [`${AT}/documents/words`]: DOCS.words, [`${AT}/documents/${ID}`]: { ...DOCS.document, title: 'Retention', text, draft: false, place: { line: 1, letter: 2 }, ...more },
  [`${AT}/artifacts/${ID}`]: { ...DOCS.linked, links: [] }, [`POST ${AT}/artifacts/${ID}/visit`]: {}, [`POST ${AT}/documents/${ID}/place`]: {}, [`POST ${AT}/documents/${ID}/draft`]: { ...DOCS.drafted, edit: 9 },
})
const editor = (page: ShownPage, nth = 0): EditorView => {
  const view = EditorView.findFromDOM(page.all('.editor')[nth]?.shadowRoot?.querySelector('.cm-content') as HTMLElement)
  if (!view) throw new Error(`no editor: ${page.text}`)
  return view
}
const ready = (page: ShownPage, nth = 0) => vi.waitFor(async () => { await settled(); editor(page, nth) }, { timeout: 5000 })
const lineOf = (page: ShownPage, nth = 0) => { const { state } = editor(page, nth); return state.doc.lineAt(state.selection.main.head).text }
const heads = (page: ShownPage) => page.all('.outline-list [role=option]').map((one) => one.textContent)
const under = (page: ShownPage) => page.all('.outline-list [aria-current]').map((one) => one.textContent)
const picked = (page: ShownPage) => page.all('.outline-list [aria-selected=true]').map((one) => one.textContent)
const field = (page: ShownPage) => page.the('[aria-label="To a heading"]', '') as HTMLInputElement
const panelOf = (page: ShownPage) => /^\s*([A-Z][a-z]+)/.exec(page.the('.document-panel .segment[aria-current]', '').textContent ?? '')?.[1]
async function shown(text = TEXT, more: object = {}): Promise<ShownPage> {
  const page = await open(`/l/acme/documents/${ID}`, served(text, more))
  await ready(page)
  await settled()
  return page
}

describe('beside a document', () => {
  afterEach(() => {
    for (const keeper of [...keepers]) keeper.drop()
    beside.value = null
    close()
  })
  it('it shows at once for one that is long, and the backlinks for another', async () => {
    const page = await shown()
    expect([panelOf(page), heads(page), under(page)]).toEqual(['Outline', ['Keep', 'The orders', 'The customers'], ['Keep']])
    close()
    expect(panelOf(await shown('# Short\n\nText.\n'))).toBe('Backlinks')
  })
  it('it takes no focus as the page opens, and no other panel comes as somebody types', async () => {
    const page = await shown(TEXT.replace('## The orders', 'The orders'))
    expect([panelOf(page), document.activeElement === page.all('.editor')[0]]).toEqual(['Backlinks', true])
    const view = editor(page)
    view.dispatch({ changes: { from: 0, insert: '# New\n\n# Newer\n\n' } })
    await later(600)
    expect([panelOf(page), document.activeElement === page.all('.editor')[0]]).toEqual(['Backlinks', true])
  })
  it('a press on a heading goes there, with the cursor in the text', async () => {
    const page = await shown()
    page.all('.outline-list [role=option]')[2]?.click()
    await settled()
    expect([lineOf(page), document.activeElement === page.all('.editor')[0]]).toEqual(['## [The customers](https://a.b)', true])
    await vi.waitFor(async () => { await settled(); expect(under(page)).toEqual(['The customers']) })
  })
  it('its key opens it from the text and goes to its field; words of a heading and Enter go there', async () => {
    const page = await shown('# Short\n\nText.\n\n## Orders kept\n\n## Orders gone\n')
    editor(page).focus()
    await page.press('Alt+Q')
    expect([panelOf(page), document.activeElement === field(page), picked(page)]).toEqual(['Outline', true, ['Short']])
    await page.fill('To a heading', 'gone ord')
    expect([heads(page), picked(page), page.all('.outline-list mark').map((one) => one.textContent)]).toEqual([['Orders gone'], ['Orders gone'], ['Ord', 'gone']])
    await page.press('Enter', field(page))
    await settled()
    expect([lineOf(page), document.activeElement === page.all('.editor')[0], field(page).value, heads(page).length]).toEqual(['## Orders gone', true, '', 3])
  })
  it('the arrows walk it from the heading that the reader is under', async () => {
    const page = await shown()
    editor(page).dispatch({ selection: { anchor: TEXT.indexOf('Seven') } })
    await vi.waitFor(async () => { await settled(); expect(under(page)).toEqual(['The orders']) })
    await page.press('Alt+Q')
    expect(picked(page)).toEqual(['The orders'])
    await page.press('ArrowDown', field(page))
    expect(picked(page)).toEqual(['The customers'])
    await page.press('ArrowUp', field(page))
    await page.press('ArrowUp', field(page))
    await page.press('Enter', field(page))
    expect(lineOf(page)).toBe('# Keep')
  })
  it('nothing is marked for Enter once the focus is elsewhere', async () => {
    const page = await shown()
    await page.press('Alt+Q')
    await page.press('ArrowDown', field(page))
    expect(picked(page)).toHaveLength(1)
    await page.press('Alt+E')
    expect([picked(page), document.activeElement === page.all('.editor')[0]]).toEqual([[], true])
  })
  it('words that no heading has are said, and so is a text that has no heading', async () => {
    const page = await shown()
    await page.fill('To a heading', 'nowhere')
    expect(page.the('.document-panel', '').textContent).toContain('No heading has these words.')
    close()
    const other = await shown('Text alone.\n')
    await other.press('Alt+Q')
    expect(other.the('.document-panel', '').textContent).toContain('A line that begins with # and a space is one')
    expect(other.all('[aria-label="To a heading"]')).toHaveLength(0)
    expect(JSON.stringify(keysNow())).not.toContain('To a heading') // its key would go nowhere
  })
  it('two of the same words are two, and each goes to its own', async () => {
    const page = await shown('# A\n\n## Why\n\n# B\n\n## Why\n\nEnd.\n')
    await page.press('Alt+Q')
    await page.fill('To a heading', 'why')
    await page.press('ArrowDown', field(page))
    await page.press('Enter', field(page))
    const { state } = editor(page)
    expect(state.doc.lineAt(state.selection.main.head).number).toBe(7)
  })
  it('three hundred headings are there, and of many more those are said that are not', async () => {
    const page = await shown(Array.from({ length: 300 }, (_, at) => `## Part ${at + 1}\n`).join('\n'))
    expect(heads(page)).toHaveLength(300)
    close()
    const more = await shown(Array.from({ length: 620 }, (_, at) => `## Part ${at + 1}\n`).join('\n'))
    expect([heads(more).length, more.the('.document-panel', '').textContent?.includes('120 more: type some words of one.')]).toEqual([500, true])
  })
  it('its list alone scrolls to the heading that the reader is under, and not while they walk it', async () => {
    const page = await shown()
    const list = page.the('.outline-list', '')
    const into = vi.spyOn(Element.prototype, 'scrollIntoView')
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      if (this === list) return new DOMRect(0, 100, 300, 50)
      const at = page.all('.outline-list [role=option]').indexOf(this)
      return at < 0 ? new DOMRect() : new DOMRect(0, 100 + at * 30 - list.scrollTop, 300, 30)
    })
    try {
      editor(page).dispatch({ selection: { anchor: TEXT.indexOf('End') } })
      await vi.waitFor(async () => { await settled(); expect(under(page)).toEqual(['The customers']) })
      expect([list.scrollTop, into.mock.contexts.filter((one) => (one as Element).closest('.outline-list'))]).toEqual([70, []])
      editor(page).dispatch({ selection: { anchor: 0 } })
      await vi.waitFor(async () => { await settled(); expect(list.scrollTop).toBeLessThanOrEqual(0) }) // a browser stops at 0
      const was = list.scrollTop
      await page.press('Alt+Q')
      editor(page).dispatch({ selection: { anchor: TEXT.indexOf('End') } })
      await vi.waitFor(async () => { await settled(); expect(under(page)).toEqual(['The customers']) })
      expect(list.scrollTop).toBe(was) // who walks it sees what is there
    } finally {
      vi.restoreAllMocks()
    }
  })
  it('one in the trash and personal’s have it too, and it goes there', async () => {
    const page = await shown(TEXT, { status: 'trashed' })
    page.all('.outline-list [role=option]')[1]?.click()
    await settled()
    expect(lineOf(page)).toBe('## The orders')
  })
})

it('a design opens at its checklist, however long it is, and has the outline beside', async () => {
  const at = `${AT}/documents/${DESIGNS.document.id}`
  const page = await open(`/l/acme/design/${DESIGNS.document.id}`, { [at]: { ...DESIGNS.document, text: TEXT, draft: false }, [`${AT}/documents/words`]: DOCS.words })
  await ready(page)
  expect(panelOf(page)).toBe('Checklist')
  await page.press('Alt+Q')
  expect([panelOf(page), heads(page), document.activeElement === field(page)]).toEqual(['Outline', ['Keep', 'The orders', 'The customers'], true])
  for (const keeper of [...keepers]) keeper.drop()
  close()
})
it('a day’s log has it under what is due, with its key', async () => {
  const id = DAILY.offered.id as string
  const page = await open('/l/acme/daily', {
    [`${AT}/daily/today`]: DAILY.offered, [`${AT}/daily/${DAILY.offered.day}`]: DAILY.offered, [`${AT}/daily/due`]: { tasks: [], total: 0 }, [`${AT}/documents/words`]: DOCS.words,
    [`${AT}/documents/${id}`]: { ...DOCS.document, id, kind: 'daily', title: DAILY.offered.title, text: '## Plan\n\n## Log\n\n09:00 Began.\n\n## Notes\n', draft: false, place: null },
  })
  await ready(page)
  await settled()
  const cards = page.all('.day-log aside h2').map((one) => one.textContent)
  expect([cards.indexOf('Outline') > cards.indexOf('Tasks due or carried over'), heads(page)]).toEqual([true, ['Plan', 'Log', 'Notes']])
  await page.press('Alt+Q')
  await page.fill('To a heading', 'notes')
  await page.press('Enter', field(page))
  expect([lineOf(page), focused()]).toEqual(['## Notes', null])
  for (const keeper of [...keepers]) keeper.drop()
  close()
})
