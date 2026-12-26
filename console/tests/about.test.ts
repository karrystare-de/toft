// What is captured over the page of a thing is about that thing (`about.ts`), and "Make a task" on such a
// page opens the same box for a task (`screens/inbox/MakeTask.vue`).
import { afterEach, describe, expect, it, vi } from 'vitest'
import { pageIn } from '../src/levels'
import { beside } from '../src/tabs'
import { SAMPLES } from './addresses'
import { REAL } from './answers'
import { type Answers, type Asked, later, level, open, settled, type ShownPage, START, undoneBy } from './page'
import { leave } from './states'
import { DraftServer } from './typing'

afterEach(leave)
const AT = '/api/levels/acme'
const KEY = 'Ctrl+Shift+Space'
const CAPTURES: Answers = {
  [`POST ${AT}/inbox/line`]: ({ body }: Asked) => ({ title: (body as { text: string }).text, read: [], left: [], read_on: '2026-12-22' }),
  [`POST ${AT}/inbox/capture`]: ({ body }: Asked) => ({ ...REAL.inbox.made.note, name: (body as { text: string }).text, kind: (body as { kind: string }).kind, ...undoneBy() }),
}
const { failed, succeeded } = REAL.run
/** Two runs: `orders` failed in a step of its pipeline, `sales` ended well. */
const ORDERS = { ...failed, run_id: 'R1', operation: 'pipeline.run', about: 'orders', result: { ...failed.result, report: { failed: 's3' } } }
const SALES = { ...succeeded, run_id: 'R2', about: 'sales' }
const RUNS: Answers = { ...CAPTURES, [`${AT}/runs/R1`]: ORDERS, [`${AT}/runs/R2`]: SALES }
const go = async (address: string, answers: Answers = {}, ...more: [drafts?: ShownPage['drafts']]) => {
  const page = await open(address, { ...RUNS, ...answers }, {}, ...more)
  await vi.dynamicImportSettled()
  await settled()
  return page
}
/** Another page, in the same tab. */
async function to(address: string): Promise<void> {
  window.history.pushState({}, '', address)
  window.dispatchEvent(new PopStateEvent('popstate', { state: {} }))
  await settled()
  await settled()
}
const text = (page: ShownPage) => (page.the('textarea', 'What to capture') as HTMLTextAreaElement).value
const says = (page: ShownPage) => page.all<HTMLInputElement>('.capture-about input').map((one) => `${one.checked ? 'x' : '-'} ${one.closest('label')?.querySelector('span')?.textContent}`)
const sent = (page: ShownPage) => page.of('/inbox/capture', 'POST').map(({ body }) => { return Object.fromEntries(Object.entries(body as object).filter(([name]) => !['draft', 'once'].includes(name))) as Record<string, unknown> })
const boxes = (page: ShownPage) => page.all('dialog.capture-box').length

describe('what is captured over a run', () => {
  it('is about it: ticked, and linked to it', async () => {
    const page = await go('/l/acme/runs/R2')
    await page.press(KEY)
    expect(says(page)).toEqual(['x About: this run storage.create sales'])
    await page.fill('What to capture', 'Took long')
    await page.press('Ctrl+Enter')
    expect(sent(page)).toEqual([{ text: 'Took long', kind: 'note', about: 'run:R2' }])
  })
  it('is not, once Alt+B says so, before a word is typed or after', async () => {
    for (const isFirst of [true, false]) {
      const page = await go('/l/acme/runs/R2')
      await page.press(KEY)
      if (isFirst) await page.press('Alt+B')
      await page.fill('What to capture', 'Call Anna')
      if (!isFirst) await page.press('Alt+B')
      expect(says(page)).toEqual(['- About: this run storage.create sales'])
      await page.press('Ctrl+Enter')
      expect(sent(page)).toEqual([{ text: 'Call Anna', kind: 'note' }])
      leave()
    }
  })
  it('stays about the one it was begun over, and says that it is another now', async () => {
    const page = await go('/l/acme/runs/R2')
    await page.press(KEY)
    await page.fill('What to capture', 'Took long')
    await page.press('Escape')
    await to('/l/acme/runs/R1')
    await page.press(KEY)
    expect([text(page), says(page)]).toEqual(['Took long', ['x About: the run storage.create sales']])
    await later(600) // a box takes no yes that was pressed before it could be read
    await page.press('Ctrl+Enter')
    expect(sent(page)).toMatchObject([{ about: 'run:R2' }])
    await page.press(KEY) // the next one is about this page again
    expect(says(page)).toEqual(['x About: this run orders'])
  })
  it('that was begun elsewhere is not about it, but can be', async () => {
    const page = await go('/l/acme/runs')
    await page.press(KEY)
    expect(says(page)).toEqual([])
    await page.fill('What to capture', 'Call Anna')
    await page.press('Escape')
    await to('/l/acme/runs/R1')
    await page.press(KEY)
    expect(says(page)).toEqual(['- About: this run orders'])
    await page.press('Alt+B')
    await later(600)
    await page.press('Ctrl+Enter')
    expect(sent(page)).toMatchObject([{ text: 'Call Anna', about: 'run:R1' }])
  })
  it('for the log has no link, and has it again as a note', async () => {
    const page = await go('/l/acme/runs/R2')
    await page.press(KEY)
    await page.fill('What to capture', 'Restarted it')
    await page.press('Alt+G')
    expect(says(page)).toEqual([])
    await page.press('Alt+N')
    expect(says(page)).toEqual(['x About: this run storage.create sales'])
    await page.press('Alt+G')
    await page.press('Ctrl+Enter')
    expect(sent(page)).toEqual([{ text: 'Restarted it', kind: 'log' }])
  })
  it('is about the page with the focus, of two side by side', async () => {
    const page = await go('/l/acme/runs/R1')
    beside.value = { level: 'acme', place: pageIn('acme', 'runs', 'R2') }
    await settled()
    await settled()
    await page.press(KEY)
    expect(says(page)).toEqual(['x About: this run orders'])
    await page.press('Escape')
    ;(page.the('.beside-page', '')).focus()
    await page.press(KEY)
    expect(says(page)).toEqual(['x About: this run storage.create sales'])
  })
})

describe('“Make a task”', () => {
  it('on a run that failed says what to look at, and is kept with one key', async () => {
    const page = await go('/l/acme/runs/R1')
    await page.press('Alt+F')
    expect([text(page), says(page)]).toEqual(['See why orders failed in step s3', ['x About: this run orders']])
    expect(page.text).not.toContain('it was not captured') // it is no text that was left
    await later(600)
    await page.press('Ctrl+Enter')
    expect(sent(page)).toMatchObject([{ text: 'See why orders failed in step s3', kind: 'task', about: 'run:R1' }])
    await page.press('Ctrl+Z') // it says the same again
    await settled()
    await page.press('Alt+F')
    expect(text(page)).toBe('See why orders failed in step s3')
  })
  /** A run's page whose server takes its time to say what was left in the box: `say` lets it. */
  const slow = async (drafts = new DraftServer()) => {
    let say = (): void => undefined
    const said = new Promise<void>((is) => { say = is })
    const at = 'inbox.capture:about:run:R2'
    const page = await go('/l/acme/runs/R2', { [`${AT}/drafts/${encodeURIComponent(at)}/typed`]: () => said.then(() => ({ typed: drafts.typed(at) })) }, drafts)
    return { page, say, kept: () => drafts.texts(at)?.text }
  }
  it('is open at once, and has each letter that is typed before the server said what was left there', async () => {
    const { page, say, kept } = await slow()
    await page.press('Alt+F')
    expect([boxes(page), document.activeElement === page.the('textarea', 'What to capture')]).toEqual([1, true])
    await page.fill('What to capture', 'Go')
    say()
    await settled()
    await page.fill('What to capture', 'Go and see')
    await later(3000)
    expect([text(page), kept()]).toEqual(['Go and see', 'Go and see'])
  })
  it('shows both when a text was left there, and another was typed before that came', async () => {
    const drafts = new DraftServer()
    drafts.other({ text: 'Ask Bo', kind: 'task' }, 'inbox.capture:about:run:R2')
    const { page, say, kept } = await slow(drafts)
    await page.press('Alt+F')
    await page.fill('What to capture', 'Go')
    say()
    await later(3000)
    expect([text(page), kept()]).toEqual(['Go', 'Ask Bo'])
    expect(page.the('dialog.capture-box', '').textContent).toContain('Ask Bo')
  })
  it('on one that did not fail begins with nothing', async () => {
    const page = await go('/l/acme/runs/R2')
    await page.press('Alt+F')
    expect([text(page), says(page), page.the('.capture-kinds [aria-pressed=true]', '').textContent]).toEqual(['', ['x About: this run storage.create sales'], expect.stringContaining('Task')])
  })
  it('has a text of its own: no thought that was left goes into it, nor it into another', async () => {
    const page = await go('/l/acme/runs/R1')
    await page.press(KEY)
    await page.fill('What to capture', 'Call Anna')
    await page.press('Escape')
    await page.press('Alt+F')
    await page.fill('What to capture', 'Ask Bo')
    await page.press('Escape')
    await page.press(KEY)
    expect(text(page)).toBe('Call Anna')
    await page.press('Escape')
    await to('/l/acme/runs/R2')
    await page.press('Alt+F')
    expect(text(page)).toBe('')
    await page.press('Escape')
    await to('/l/acme/runs/R1')
    await page.press('Alt+F')
    expect([text(page), page.text.includes('it was not captured')]).toEqual(['Ask Bo', true])
    expect([page.drafts.texts('inbox.capture:about:run:R1')?.text, page.drafts.texts('inbox.capture')?.text]).toEqual(['Ask Bo', 'Call Anna'])
  })
  it('does not say again what was taken out', async () => {
    const page = await go('/l/acme/runs/R1')
    await page.press('Alt+F')
    await page.fill('What to capture', '')
    expect(text(page)).toBe('')
    await page.fill('What to capture', 'x')
    await page.click(page.the('.capture-about input', ''))
    expect(text(page)).toBe('x')
  })
  it('opens one box, however often it is pressed, and in an archived tenant none', async () => {
    const page = await go('/l/acme/runs/R1')
    await page.press('Alt+F')
    await page.press('Alt+F') // there it is a file's
    expect(boxes(page)).toBe(1)
    leave()
    const old = await go('/l/acme/runs/R1', { '/api/start': { ...START, levels: START.levels.map((one) => (one.name === 'acme' ? level('acme', 2, null, { status: 'archived' }) : one)) } })
    await old.press('Alt+F')
    expect([boxes(old), old.button('Make a task…').getAttribute('aria-disabled')]).toEqual([0, 'true'])
  })
  const { document: paper } = REAL.documents
  const { orders: { query } } = REAL.queries.query
  const DESIGN = REAL.designs.design
  it.each([
    ['a table', 'lakes/:name', 'About: this table sales.returns'],
    ['a query', 'queries/:name', `About: this query ${query.name}`],
    ['a document', 'documents/:id', `About: this document ${paper.title}`],
    ['a design', 'design/:id', `About: this design ${DESIGN.title}`],
    ['a file', 'library/:id', `About: this file ${REAL.library.page.pdf.title}`],
  ])('is on the page of %s, whose captures are about it', async (_what, path, about) => {
    const { at, answers } = SAMPLES[path] ?? { at: '', answers: {} }
    const page = await go(`/l/acme/${at}`, answers)
    if (['design/:id', 'library/:id'].includes(path)) await page.click(page.button('Make a task…')) // its key is another act's there
    else await page.press('Alt+F')
    expect([boxes(page), says(page)]).toEqual([1, [`x ${about}`]])
    await page.fill('What to capture', 'Ask Bo')
    await page.press('Ctrl+Enter')
    const [made] = sent(page)
    expect(made).toMatchObject({ kind: 'task', about: expect.stringMatching(/^[0-9A-Z]{26}$/) as string })
    await page.press(KEY)
    expect(says(page)).toEqual([`x ${about}`])
  })
})
