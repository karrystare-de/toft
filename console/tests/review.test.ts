// The Review queue (`screens/review/ReviewPage.vue`): what waits in a level is walked by keyboard, and put in
// order from its row: sorted, said to be still right, answered or archived, each with its Undo. No act may
// reach another row than the one with the focus.
import { afterEach, describe, expect, it } from 'vitest'
import { pageActs } from '../src/keys'
import { notice } from '../src/notices'
import type { Capture } from '../src/screens/inbox/shapes'
import { groupsOf, linked, rowsOf, ticked, whatIs, whenOf } from '../src/screens/review/queue'
import type { Asks, Found, Stale, Why } from '../src/screens/review/shapes'
import { plainly } from '../src/time'
import { beside } from '../src/tabs'
import { REAL } from './answers'
import { type Answers, type Asked, close, later, level, open, refused, settled, type ShownPage, START, undoneBy } from './page'

afterEach(close)
const QUEUE = '/api/levels/acme/review-queue'
const DAY = 86_400_000
const before = (days: number) => new Date(Date.parse('2026-12-22T09:00:00.000+00:00') - days * DAY).toISOString()
const capture = (id: string, more: Partial<Capture> = {}): Capture => ({
  id, name: `Thought ${id}`, type: 'document', kind: 'note', status: null, captured: before(1), due: null, tags: '', suggested: null, initiative: null, initiative_id: null, why: null, ...more,
})
const asks = (id: string, questions: string[], more: Partial<Asks> = {}): Asks => ({
  id, title: `Lake ${id}`, kind: 'decision', updated_at: before(3), open: questions.length, ticked: 0,
  questions: questions.map((question, at) => ({ line: at + 5, question, more: '', key: `${id}-${question}` })), ...more,
})
const old = (id: string, more: Partial<Stale> = {}): Stale => ({ id, title: `Old ${id}`, type: 'document', kind: 'runbook', updated_at: before(120), said_at: null, links: 0, ...more })
const ALL = {
  unsorted: [capture('A', { name: 'Load failed', suggested: 'problem', why: 'it says that something failed' }), capture('B', { initiative: 'DWH Exit', initiative_id: 'I1', suggested: 'note', why: 'x' })],
  questions: [asks('Q', ['Who owns it?', 'Until when?', 'Which reader?'], { ticked: 1 }), asks('R', ['Why?'])],
  stale: [old('S', { links: 2 }), old('T', { said_at: before(95) }), old('U', { type: 'query', kind: null, title: 'orders' })],
}
type Things = Pick<Found, Why>
const total = (things: Things) => ({ unsorted: things.unsorted.length, questions: things.questions.length, stale: things.stale.length })
/** A server that keeps what waits: what is put in order is gone the next time it is asked, and an Undo brings
 * it back. */
function server(all: Things = ALL, more: Partial<Found> = {}): Answers {
  let now = all
  const without = (id: string): Things => ({
    unsorted: now.unsorted.filter((one) => one.id !== id), questions: now.questions.filter((one) => one.id !== id), stale: now.stale.filter((one) => one.id !== id),
  })
  const change = (then: Things) => {
    const was = now
    now = then
    return undoneBy(() => { now = was; return {} })
  }
  const ids = [...all.unsorted, ...all.questions, ...all.stale].map(({ id }) => id)
  return {
    [QUEUE]: () => ({ ...now, counts: total(now), days: 90, kinds: ['note', 'idea', 'problem', 'reference'], ...more }),
    ...Object.fromEntries(ids.map((id) => [`POST /api/levels/acme/artifacts/${id}/status`, () => ({ id, status: 'archived', ...change(without(id)) })])),
    'POST /api/levels/acme/inbox/sort': ({ body }: Asked) => {
      const { captures: [id = ''], as_ } = body as { captures: string[]; as_?: string }
      const one = now.unsorted.find((each) => each.id === id)
      return { changed: 1, left: 0, dry_run: false, captures: [{ id, name: one?.name, was: one?.kind, now: as_ ?? one?.kind, initiative: null, changes: true, why: null }], ...change(without(id)) }
    },
    [`POST ${QUEUE}/still-right`]: ({ body }: Asked) => {
      const { thing } = body as { thing: string }
      const one = now.stale.find(({ id }) => id === thing)
      return { id: thing, title: one?.title, type: one?.type, again: '2027-03-26', ...change(without(thing)) }
    },
    [`POST ${QUEUE}/tick`]: ({ body }: Asked) => {
      const { doc, key } = body as { doc: string; key: string }
      const one = now.questions.find(({ id }) => id === doc)
      const questions = one?.questions.filter((each) => each.key !== key) ?? []
      if (questions.length === one?.questions.length) return refused(409, 'QUESTION_CHANGED', 'no open question is that one', 'Look again.')
      const left = { ...one as Asks, questions, open: questions.length, ticked: (one?.ticked ?? 0) + 1 }
      const then = questions.length ? { ...now, questions: now.questions.map((each) => (each.id === doc ? left : each)) } : without(doc)
      return { id: doc, title: one?.title, question: 'x', left: questions.length, ...change(then) }
    },
  }
}
/** What it answers from now on, as another window left it. */
const waiting = (things: Things) => server(things)[QUEUE] as object
const show = (answers: Answers = server(), address = '/l/acme/review-queue') => open(address, answers)
const link = (page: ShownPage, name: string) => page.all('.to-review [data-row] a').find((one) => one.textContent === name) as HTMLElement
const links = (page: ShownPage) => page.all('.to-review [data-row] a').map((one) => one.textContent)
/** Space on a box, which a browser ticks by itself. */
const tickIt = (page: ShownPage) => page.click(document.activeElement as HTMLElement)
/** The row with the focus, by its name. */
const at = () => document.activeElement?.closest('[data-row]')?.querySelector('a')?.textContent
const go = async (page: ShownPage, name: string) => { link(page, name).focus(); await settled() }
const sent = (page: ShownPage, path: string) => page.of(path, 'POST').map(({ body }) => body)
const rowOf = (page: ShownPage, name: string) => link(page, name).closest('li')?.textContent?.replace(/\s+/g, ' ') ?? ''
const rest = () => later(450) // after which another change can be made

describe('the list', () => {
  it('has each thing under the reason it is there, with how many there are', async () => {
    const page = await show()
    expect(page.all('.to-review h2').map((one) => one.textContent)).toEqual(['Unsorted', 'With open questions', 'Not looked at for 90 days'])
    expect(links(page)).toEqual(['Load failed', 'Thought B', 'Lake Q', 'Lake R', 'Old S', 'Old T', 'orders'])
    expect(page.text).toContain('7 artifacts in acme to put in order.')
    expect(rowOf(page, 'Load failed')).toMatch(/captured yesterday \d\d:\d\dSuggested: a problem/)
    expect(rowOf(page, 'Thought B')).toContain('Suggested: keep it a note, in DWH Exit')
    expect(rowOf(page, 'Lake Q')).toMatch(/decisionLake Q changed \d\d Dec \d\d:\d\d · 1 of 4 answeredWho owns it\?Until when\?Which reader\?/)
    expect(rowOf(page, 'Old S')).toMatch(/runbookOld S changed 24 Aug \d\d:\d\d.*2 artifacts are linked to it\./)
    expect(rowOf(page, 'Old T')).toMatch(/ · said to be right \d+ Sep \d\d:\d\d/)
    expect(rowOf(page, 'orders')).toMatch(/^queryorders/)
    expect(page.all('.to-review [data-row] a').map((one) => one.getAttribute('href'))).toEqual([
      '/l/acme/documents/A', '/l/acme/documents/B', '/l/acme/documents/Q', '/l/acme/documents/R', '/l/acme/documents/S', '/l/acme/documents/T', '/l/acme/queries/orders',
    ])
  })
  it('begins at the first one, and the arrows walk through all three', async () => {
    const page = await show()
    const seen = [at()]
    for (let step = 0; step < 6; step += 1) { await page.press('ArrowDown'); seen.push(at()) }
    expect(seen).toEqual(links(page))
  })
  it('is narrowed to one reason, and says so when none of that is left', async () => {
    const page = await show(server({ ...ALL, stale: [old('S')] }))
    await page.click(page.the('.review .chips .choice', 'Not looked at1'))
    expect([links(page), location.search]).toEqual([['Old S'], '?why=stale'])
    await later(600) // the list gave the focus on: a key is for the next one once that could be seen
    await page.press(' ')
    expect(page.text).toContain('None of this sort is left')
    expect(document.activeElement?.textContent).toContain('Show all 4')
    await page.click(document.activeElement as HTMLElement)
    expect(links(page)).toHaveLength(4)
  })
  it('says how many there are of more than it shows, and that nothing is left', async () => {
    const page = await show(server(ALL, { counts: { unsorted: 2, questions: 2, stale: 731 } }))
    expect(page.text).toContain('These are 3 of 731. The others show once some of these are in order.')
    expect(page.text).toContain('735 artifacts in acme to put in order.')
    await close()
    const empty = await show(server({ unsorted: [], questions: [], stale: [] }))
    expect(empty.text).toContain('Nothing to review in acme')
    expect(empty.text).toContain('whatever nobody has changed for 90 days')
  })
  it('says before the first answer that it asks, and never that nothing waits', async () => {
    let say: (answer: unknown) => void = () => undefined
    const page = await show({ [QUEUE]: () => new Promise((then) => { say = then }) })
    expect(page.text).toContain('Asking what waits in acme…')
    expect(page.text).not.toMatch(/Nothing (is|to put)|0 artifacts/)
    say({ ...ALL, counts: total(ALL), days: 90, kinds: [] })
    await settled()
    expect(at()).toBe('Load failed')
  })
  it('is asked for again and again, and stays at the row its reader is at', async () => {
    const page = await show(server({ ...ALL, unsorted: [] }))
    await go(page, 'Lake R')
    page.answers[QUEUE] = waiting(ALL)
    await later(16_000)
    expect([links(page).slice(0, 2), at()]).toEqual([['Load failed', 'Thought B'], 'Lake R'])
  })
  it('says in a tenant how many Personal has of its own, never which', async () => {
    const page = await show({ ...server(), '/api/levels/personal/review-queue/counts': { waiting: 4 } })
    expect(page.link('Personal has 4 of its own').getAttribute('href')).toBe('/l/personal/review-queue')
    expect(page.of('/personal/review-queue')).toEqual([])
  })
})

describe('a capture', () => {
  it('has its form in its row with Space, and Esc closes that and is at the row again', async () => {
    const page = await show()
    await page.press(' ')
    expect(page.all('.to-review li.open a')[0]?.textContent).toBe('Load failed')
    expect([(document.activeElement as HTMLInputElement).value, at()]).toEqual(['problem', 'Load failed'])
    expect(page.all('.sort-card button').map((one) => one.textContent?.replace(/\s+/g, ' ').trim())).toEqual(
      expect.arrayContaining([expect.stringContaining('File it'), expect.stringContaining('Cancel')]),
    )
    expect(page.the('.sort-card', '').textContent).not.toMatch(/Skip|Delete/)
    await page.press('Escape')
    expect([page.all('.sort-card').length, at(), document.activeElement?.tagName]).toEqual([0, 'Load failed', 'A'])
  })
  it('is filed as it is picked, and the next row has the focus; Ctrl+Z brings it back', async () => {
    const page = await show()
    await page.press(' ')
    await page.click(page.the('.sort-card .choice', 'idea'))
    page.all<HTMLInputElement>('.sort-card input:checked')[0]?.focus()
    await page.press('Alt+S')
    expect(sent(page, '/inbox/sort')).toEqual([{ captures: ['A'], as_: 'idea' }])
    expect(notice.value?.text).toBe('Filed as an idea: Load failed (inbox.sort)')
    expect([links(page)[0], at(), page.all('.sort-card').length]).toEqual(['Thought B', 'Thought B', 0])
    await page.press('Ctrl+Z')
    expect([links(page)[0], at()]).toEqual(['Load failed', 'Load failed'])
  })
  it('is filed as it is suggested by one button of its row', async () => {
    const page = await show()
    await page.click(page.button('Use it for Thought B'))
    expect(sent(page, '/inbox/sort')).toEqual([{ captures: ['B'], as_: 'note', initiative: 'I1' }])
  })
  it('that comes back with Undo has the suggested one picked again', async () => {
    const page = await show()
    await page.press(' ')
    await page.click(page.the('.sort-card .choice', 'idea'))
    await page.press('Alt+S')
    await page.press('Ctrl+Z')
    await rest()
    await page.press(' ')
    expect(page.the('.sort-card .choice:has(input:checked)', '').textContent?.trim()).toBe('problem')
  })
  it('that another window filed has no form any more, also when it is back', async () => {
    const page = await show()
    await page.press(' ')
    expect(page.all('.sort-card')).toHaveLength(1)
    page.answers[QUEUE] = waiting({ ...ALL, unsorted: ALL.unsorted.slice(1) })
    await later(16_000)
    expect(links(page)[0]).toBe('Thought B')
    page.answers[QUEUE] = waiting(ALL)
    await later(16_000)
    expect([links(page)[0], page.all('.sort-card').length]).toEqual(['Load failed', 0])
  })
  it('keeps what was picked while its reader is at another one, whose key does not file it', async () => {
    const page = await show()
    await page.press(' ')
    await page.click(page.the('.sort-card .choice', 'idea'))
    await go(page, 'Old S')
    await page.press('Alt+S')
    expect(sent(page, '/inbox/sort')).toEqual([])
    await go(page, 'Thought B')
    await page.press(' ') // one form at a time
    expect(page.all('.to-review li.open a').map((one) => one.textContent)).toEqual(['Thought B'])
    await page.press('Escape')
    await go(page, 'Load failed')
    await page.press(' ')
    expect(page.the('.sort-card .choice:has(input:checked)', '').textContent?.trim()).toBe('idea')
  })
})

describe('an open question', () => {
  it('Space goes to the first one, ticks it, and goes to the next; the row stays until the last', async () => {
    const page = await show()
    await go(page, 'Lake Q')
    await page.press(' ')
    expect((document.activeElement as HTMLElement).dataset.question).toBe('Q-Who owns it?')
    expect(sent(page, '/tick')).toEqual([])
    await tickIt(page)
    expect(sent(page, '/tick')).toEqual([{ doc: 'Q', key: 'Q-Who owns it?' }])
    expect(notice.value?.text).toBe('Ticked one; 2 questions are left in “Lake Q” (docs.tick_question).')
    expect((document.activeElement as HTMLElement).dataset.question).toBe('Q-Until when?')
    await tickIt(page) // the second of two quick ones
    expect(sent(page, '/tick')).toHaveLength(1)
    await later(600)
    await page.press('Escape')
    expect([at(), document.activeElement?.tagName]).toEqual(['Lake Q', 'A'])
  })
  it('one in the middle is ticked, and the one after it has the focus', async () => {
    const page = await show()
    const box = page.all('[data-question]')[1] as HTMLElement
    box.focus()
    await page.click(box)
    expect(sent(page, '/tick')).toEqual([{ doc: 'Q', key: 'Q-Until when?' }])
    expect((document.activeElement as HTMLElement).dataset.question).toBe('Q-Which reader?')
  })
  it('goes to the next one also when a tick changes what those beside it are told by', async () => {
    const answers = server()
    const [found, tick] = [answers[QUEUE] as () => Found, answers[`POST ${QUEUE}/tick`] as (asked: Asked) => object]
    let made = 0
    const page = await show({
      ...answers,
      [QUEUE]: () => { // as of questions that stand under one: it has a tick in it then
        const now = found()
        return { ...now, questions: now.questions.map((one) => ({ ...one, questions: one.questions.map((each) => ({ ...each, key: `${made}~${each.key}` })) })) }
      },
      [`POST ${QUEUE}/tick`]: ({ body, ...asked }: Asked) => {
        const { doc, key } = body as { doc: string; key: string }
        made += 1
        return tick({ ...asked, body: { doc, key: key.slice(2) } })
      },
    })
    const next = () => (document.activeElement as HTMLElement).dataset.question
    const box = page.all('[data-question]')[1] as HTMLElement
    box.focus()
    await page.click(box)
    expect(next()).toBe('1~Q-Which reader?')
    await later(600)
    await tickIt(page)
    expect(next()).toBe('2~Q-Who owns it?')
  })
  it('leaves its reader where they went while it was ticked', async () => {
    let say: () => void = () => undefined
    const answers = server()
    const tick = answers[`POST ${QUEUE}/tick`] as (asked: Asked) => object
    const page = await show({ ...answers, [`POST ${QUEUE}/tick`]: (asked: Asked) => new Promise((then) => { say = () => then(tick(asked)) }) })
    await go(page, 'Lake Q')
    await page.press(' ')
    await tickIt(page)
    await go(page, 'Old S')
    say()
    await settled()
    expect(rowOf(page, 'Lake Q')).toContain('2 of 4 answered')
    expect([at(), document.activeElement?.tagName]).toEqual(['Old S', 'A'])
  })
  it('the last one takes its document out of the list, and an Undo puts it back', async () => {
    const page = await show()
    await go(page, 'Lake R')
    await page.press(' ')
    await tickIt(page)
    expect(notice.value?.text).toBe('Every question in “Lake R” is answered (docs.tick_question).')
    expect([links(page).includes('Lake R'), at()]).toEqual([false, 'Old S'])
    await page.press('Ctrl+Z')
    expect([links(page).includes('Lake R'), at()]).toEqual([true, 'Lake R'])
  })
  it('that was changed since is not ticked, nor is another one, and it says why', async () => {
    const page = await show({ ...server(), [`POST ${QUEUE}/tick`]: refused(409, 'QUESTION_CHANGED', 'no open question is that one', 'Look again.') })
    const box = page.all<HTMLInputElement>('[data-question]')[0] as HTMLInputElement
    await page.click(box)
    expect([box.checked, notice.value?.text]).toEqual([false, expect.stringContaining('no open question is that one')])
    expect(links(page)).toHaveLength(7)
  })
  it('says how many more a document has than show', async () => {
    const page = await show(server({ ...ALL, questions: [asks('Q', ['One?'], { open: 24 })] }))
    expect(rowOf(page, 'Lake Q')).toContain('And 23 more in the document.')
  })
})

describe('what nobody looked at', () => {
  it('is still right with Space, says when it is back, and the next one has the focus', async () => {
    const page = await show()
    await go(page, 'Old S')
    await page.press(' ')
    expect(sent(page, '/still-right')).toEqual([{ thing: 'S' }])
    expect(notice.value?.text).toMatch(/^“Old S” is still right\. Unless it changes, it is back here on Fri 26 Mar.* \(docs\.still_right\)\.$/)
    expect([links(page).includes('Old S'), at()]).toEqual([false, 'Old T'])
    await page.press(' ') // the second of two quick ones was meant for the first
    expect(sent(page, '/still-right')).toHaveLength(1)
    await later(600)
    await page.press(' ')
    expect(sent(page, '/still-right')[1]).toEqual({ thing: 'T' })
  })
  it('the buttons of one that is being put in order say so, and no other’s', async () => {
    let say: ((answer: unknown) => void) | undefined
    const page = await show({ ...server(), 'POST /api/levels/acme/artifacts/S/status': () => new Promise((then) => { say = then }) })
    const taken = () => page.all('.to-review [data-row] button').filter((one) => one.getAttribute('aria-disabled') === 'true').map((one) => one.closest<HTMLElement>('[data-row]')?.dataset.row)
    expect(taken()).toEqual([])
    await page.click(page.button('Archive Old S'))
    expect(taken()).toEqual(['S', 'S']) // Still right too
    say?.(refused(409, 'X', 'It was not archived', 'Look.'))
    await later(1000)
    expect(taken()).toEqual([])
  })
  it('two that are pressed on are two, however quick', async () => {
    const page = await show()
    await go(page, 'Old S')
    for (const keys of [' ', 'ArrowDown', ' ']) await page.press(keys)
    expect(sent(page, '/still-right')).toEqual([{ thing: 'S' }, { thing: 'T' }])
  })
})

describe('archiving', () => {
  it('says in Ctrl+K which one it is of', async () => {
    const page = await show()
    await go(page, 'Old T')
    expect(pageActs().map(({ does }) => does)).toEqual(['To the first row', 'Archive Old T', 'Pin this page', 'To why it is here'])
  })
  it('is of the row with the focus, whatever sort it is of, and has an Undo', async () => {
    const page = await show()
    for (const [name, id] of [['Thought B', 'B'], ['Lake Q', 'Q'], ['Old T', 'T']] as const) {
      await go(page, name)
      await page.press('Delete')
      expect(sent(page, `/artifacts/${id}/status`)).toEqual([{ status: 'archived' }])
      expect(notice.value?.text).toBe(`“${name}” is archived (artifacts.set_status).`)
      expect(links(page)).not.toContain(name)
      await page.press('Ctrl+Z')
      expect([links(page).includes(name), at()]).toEqual([true, name])
      await rest()
    }
  })
  it('has an Undo that leaves its reader where they are by then', async () => {
    const page = await show()
    await go(page, 'Old T')
    await page.press('Delete')
    const chip = page.the('.review .chips .choice', 'All').querySelector('input') as HTMLElement
    chip.focus()
    await page.press('Ctrl+Z')
    expect(links(page)).toContain('Old T')
    expect(document.activeElement).toBe(chip)
  })
  it('of a query waits for the pipelines that run it, and nothing else is archived meanwhile', async () => {
    let say: (answer: unknown) => void = () => undefined
    const page = await show({ ...server(), '/api/levels/acme/pipelines/uses': () => new Promise((then) => { say = then }) })
    const archived = () => page.asked.filter(({ method, path }) => method === 'POST' && path.endsWith('/status')).map(({ path }) => path.split('/').at(-2))
    await go(page, 'orders')
    await page.press('Delete')
    await go(page, 'Old S')
    await later(600)
    await page.press('Delete')
    expect(archived()).toEqual([])
    say({ pipelines: [], may: [], contracts: [], queries: [], said: [] })
    await settled()
    expect(archived()).toEqual(['U'])
  })
  it('Del in the form of a capture, and Del with no row, archive nothing', async () => {
    const page = await show()
    await page.press(' ')
    await page.press('Delete')
    page.the('h1', 'Review queue').focus()
    await page.press('Delete')
    expect(page.asked.filter(({ method }) => method === 'POST')).toEqual([])
  })
  it('a query that a pipeline runs is asked about first, and it is that one that goes', async () => {
    const page = await show({ ...server(), '/api/levels/acme/pipelines/uses': { pipelines: [], may: [], contracts: [], queries: [], said: ['The pipeline daily runs it.'] } })
    await go(page, 'orders')
    await page.press('Delete')
    expect(page.the('dialog.confirm', '').textContent).toContain('The pipeline daily runs it.')
    expect(sent(page, '/artifacts/U/status')).toEqual([])
    await later(600)
    await page.press('Enter')
    expect(sent(page, '/artifacts/U/status')).toEqual([{ status: 'archived' }])
    expect(links(page)).not.toContain('orders')
  })
  it('of the last one leaves the focus on the page', async () => {
    const page = await show(server({ unsorted: [], questions: [], stale: [old('S')] }))
    await page.press('Delete')
    expect(page.text).toContain('Nothing to review in acme')
    expect(document.activeElement).not.toBe(document.body)
  })
})

describe('beside the list', () => {
  const side = () => (beside.value ? [beside.value.level, beside.value.place] : null)
  it('Alt+Enter shows the thing of the row, the focus stays, and the arrows show the next', async () => {
    const page = await show()
    await page.press('Alt+Enter')
    expect([side(), at()]).toEqual([['acme', '/l/acme/documents/A'], 'Load failed'])
    expect(page.all('.beside-page')).toHaveLength(1)
    await page.press('ArrowDown')
    await later(300)
    expect([side(), at()]).toEqual([['acme', '/l/acme/documents/B'], 'Thought B'])
    await page.press('ArrowUp')
    await page.press('ArrowDown')
    await page.press('ArrowDown')
    await later(300)
    expect(side()).toEqual(['acme', '/l/acme/documents/Q'])
    expect(page.of('/documents/B').length).toBeLessThan(2) // it was only passed
  })
  it('Space, sort and archive are of the row, and the one after a row that went shows', async () => {
    const page = await show()
    await go(page, 'Old S')
    await page.press('Alt+Enter')
    await page.press(' ')
    expect(sent(page, '/still-right')).toEqual([{ thing: 'S' }])
    await later(600)
    expect([at(), side()]).toEqual(['Old T', ['acme', '/l/acme/documents/T']])
    await page.press('Delete')
    expect(sent(page, '/artifacts/T/status')).toEqual([{ status: 'archived' }])
    await later(600)
    expect([at(), side()]).toEqual(['orders', ['acme', '/l/acme/queries/orders']])
  })
  it('Alt+Enter that is held shows it once', async () => {
    const page = await show()
    await page.press('Alt+Enter')
    const shown = beside.value
    await page.press('Alt+Enter', undefined, true)
    expect(beside.value).toBe(shown)
  })
  it('shows nothing more there once the list was left', async () => {
    const page = await show()
    await page.press('Alt+Enter')
    await page.press('ArrowDown')
    await page.click(page.all('a[href="/l/acme/runs"]')[0] as HTMLElement)
    await later(600)
    expect([location.pathname, side()]).toEqual(['/l/acme/runs', ['acme', '/l/acme/documents/A']])
  })
  it('the queue that is itself beside a page opens a row in its own place, and stays the way back', async () => {
    const page = await open('/l/acme/runs', server())
    beside.value = { level: 'acme', place: '/l/acme/review-queue' }
    await later(600)
    link(page, 'Old S').focus()
    await page.press('Alt+Enter')
    await later(600)
    expect(page.of('/documents/S')).toHaveLength(1)
    expect([page.all('.beside-page').length, location.pathname]).toEqual([1, '/l/acme/runs'])
    expect(document.activeElement?.closest('.beside-page')).toBeTruthy()
  })
  it('a late answer of the page beside moves neither the focus nor the row', async () => {
    let say: (answer: unknown) => void = () => undefined
    const page = await show({ ...server(), '/api/levels/acme/documents/A': () => new Promise((then) => { say = then }) })
    await page.press('Alt+Enter')
    await page.press('ArrowDown')
    say(REAL.documents.document)
    await later(300)
    expect([at(), side()]).toEqual(['Thought B', ['acme', '/l/acme/documents/B']])
  })
  it('what its reader opened beside it themselves stays, and one that was closed stays closed', async () => {
    const page = await show()
    await page.press('Alt+Enter')
    beside.value = null
    await page.press('ArrowDown')
    await later(300)
    expect(side()).toBeNull()
    beside.value = { level: 'acme', place: '/l/acme/runs' }
    await page.press('ArrowDown')
    await later(300)
    expect(side()).toEqual(['acme', '/l/acme/runs'])
  })
})

describe('where nothing can be changed', () => {
  const archivedLevel = { ...START, levels: START.levels.map((one) => (one.name === 'acme' ? level('acme', 2, 'blue', { status: 'archived', archived_at: before(3) }) : one)) }
  it('an archived tenant shows everything, and each button says why it does nothing', async () => {
    const page = await show({ ...server(), '/api/start': archivedLevel })
    expect(links(page)).toHaveLength(7)
    expect(page.text).toContain('7 artifacts in acme, left as they were.')
    const buttons = page.all('.to-review button')
    expect(buttons.length).toBeGreaterThan(7)
    for (const one of buttons) expect([one.getAttribute('aria-disabled'), one.textContent]).toEqual(['true', expect.stringContaining('acme is archived')])
    for (const box of page.all<HTMLInputElement>('.to-review input')) expect([box.disabled, box.title]).toEqual([true, expect.stringContaining('acme is archived')])
    for (const name of ['Load failed', 'Lake Q', 'Old S']) {
      await go(page, name)
      await page.press(' ')
      expect(notice.value?.text).toContain('acme is archived')
      await page.press('Delete')
    }
    expect(page.asked.filter(({ method }) => method === 'POST')).toEqual([])
  })
})

it('Global says how many wait in each level, and never which', async () => {
  const counts = Object.fromEntries(['personal', 'acme', 'borealis'].map((of, n) => [`/api/levels/${of}/review-queue/counts`, { waiting: n * 700 }]))
  const page = await show(counts, '/global/review-queue')
  expect(page.all('.levels a').map((one) => one.textContent)).toEqual(['Personalnothing left', 'acme700 to look at', 'borealis1,400 to look at'])
  expect(page.of('/review-queue')).toEqual([])
})
it('Global says which level is archived', async () => {
  const levels = [level('personal', 1, null), level('acme', 2, 'blue', { status: 'archived' })]
  const page = await show({ '/api/start': { ...START, levels }, '/api/levels/personal/review-queue/counts': { waiting: 1 }, '/api/levels/acme/review-queue/counts': { waiting: 0 } }, '/global/review-queue')
  expect(page.all('.levels a').map((one) => one.textContent)).toEqual(['Personal1 to look at', 'acmenothing left · archived'])
})

it('the server’s own answers show as they are', async () => {
  const page = await show({ [QUEUE]: REAL.review.found })
  expect(links(page)).toEqual(['Sales load <b>failed</b> with ORA-01555', 'Lake', 'Lanes', 'How rates are loaded'])
  expect(rowOf(page, 'Lake')).toContain('Who <b>owns</b> it?Ask Bo.')
  expect(ticked(REAL.review.ticked)).toBe('Ticked one; 1 question is left in “Lake” (docs.tick_question).')
})

it('says of each what it is, and since when', () => {
  const [first] = rowsOf({ ...ALL, stale: [old('S', { type: 'library_file', kind: null })], unsorted: [], questions: [], counts: total(ALL), days: 1, kinds: [] })
  if (!first) throw new Error('no row')
  expect([whatIs(first), plainly(whenOf(first), new Date('2026-12-22T15:00:00Z'))]).toEqual(['file', expect.stringMatching(/^changed 24 Aug \d\d:\d\d/)])
  expect(linked(old('S', { links: 1 }))).toBe('One artifact is linked to it.')
  expect(groupsOf(1)[2]?.name).toBe('Not looked at for 1 day')
})
