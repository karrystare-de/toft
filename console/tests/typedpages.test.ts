// The one rule for what is typed (`src/forms.ts`), on the pages themselves: `typedforms.test.ts` has the rule.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { unsavedNow } from '../src/unsaved'
import { SAMPLES } from './addresses'
import { formOf, madeOf, REAL } from './answers'
import { type Answers, goTo, later, open, refused, settled, type ShownPage, undoneBy } from './page'
import { leave } from './states'

afterEach(leave)

const LEVEL = '/api/levels/acme'
const START = `POST ${LEVEL}/commands/storage.create/start`
const notice = (page: ShownPage) => page.all('.notice')[0]?.textContent ?? ''
const inBox = (page: ShownPage) => page.all<HTMLInputElement>('dialog input:not([type=checkbox])').map(({ value }) => value).filter(Boolean)
const asks = () => unsavedNow.size > 0

/** Storage, whose New scope is an operation's own form over a page (`CallBox`). `said`: how each call ends. */
async function scopes(...said: ({ problems?: object[]; errors?: object[]; ms?: number })[]): Promise<ShownPage> {
  let begun = 0
  const answers: Answers = {
    ...SAMPLES.storage?.answers, [`${LEVEL}/commands/storage.create`]: { ...formOf('storage.create'), dry_run: false },
    [START]: async () => {
      const one = said[begun++] ?? {}
      await new Promise((ok) => setTimeout(ok, one.ms ?? 0))
      return one.problems ? { problems: one.problems, asks: [], started: null } : { problems: [], asks: [], started: `S${begun}` }
    },
  }
  for (const [at, { errors = [], ms = 0 }] of said.entries()) {
    answers[`${LEVEL}/started/S${at + 1}`] = async () => {
      await new Promise((ok) => setTimeout(ok, ms))
      return { operation: 'storage.create', ended: true, run_id: `R${at}`, status: errors.length ? 'failed' : 'success', report: { name: 'x' }, errors, warnings: [], ...(errors.length ? {} : undoneBy()) }
    }
  }
  const page = await open('/l/acme/storage', answers)
  await page.press('Alt+N')
  await vi.waitFor(async () => { await settled(); expect(page.all('dialog .param').length).toBeGreaterThan(0) })
  return page
}
const again = async (page: ShownPage) => {
  await page.press('Alt+N')
  await vi.waitFor(async () => { await settled(); expect(page.all('dialog .param').length).toBeGreaterThan(0) })
}
const names = (page: ShownPage) => page.of('/start', 'POST').map(({ body }) => (body as { params: { scope: string } }).params.scope)

describe('an operation’s form over a page', () => {
  it('has what was typed again after Esc and after another page, and the browser asks until it is thrown away', async () => {
    const page = await scopes()
    expect(asks()).toBe(false)
    await page.fill('scope', 'orders')
    expect(asks()).toBe(true)
    await page.press('Escape')
    expect([page.all('dialog').length, asks()]).toEqual([0, true])
    expect(notice(page)).toContain('What you typed for a new scope is kept, and not saved.')
    await goTo('/l/acme/runs')
    await goTo('/l/acme/storage')
    await again(page)
    expect(inBox(page)).toEqual(['orders'])
    expect(page.the('dialog', '').textContent).toContain('Filled in as you left it.')
    await page.press('Escape')
    await page.click(page.the('.notice button', 'Discard'))
    expect(asks()).toBe(false)
    await again(page)
    expect(inBox(page)).toEqual([])
  })
  it('is there with why, when it was refused after it was left', async () => {
    const page = await scopes({ ms: 1000, errors: [{ code: 'SCOPE_EXISTS', message: 'there is a scope orders', hint: 'Pick another name.', field: 'scope' }] })
    await page.fill('scope', 'orders')
    await page.press('Ctrl+Enter')
    await later(200)
    await page.press('Escape')
    expect(page.all('dialog')).toHaveLength(0)
    await later(5000)
    expect(notice(page)).toContain('there is a scope orders')
    await again(page)
    expect(inBox(page)).toEqual(['orders'])
  })
  it('begins the next one while the last is on its way, and each is sent once', async () => {
    const page = await scopes({ ms: 600 }, { ms: 600 })
    await page.fill('scope', 'orders')
    await page.press('Ctrl+Enter')
    await later(200)
    await page.press('Alt+N')
    expect(inBox(page)).toEqual([])
    await page.fill('scope', 'returns')
    await page.press('Ctrl+Enter')
    await later(8000)
    expect([names(page), page.all('dialog').length, asks()]).toEqual([['orders', 'returns'], 0, false])
  })
  it('has both when the first is refused while the second is typed', async () => {
    const page = await scopes({ ms: 600, errors: [{ code: 'SCOPE_EXISTS', message: 'there is a scope orders', hint: 'Pick another name.', field: 'scope' }] })
    await page.fill('scope', 'orders')
    await page.press('Ctrl+Enter')
    await later(200)
    await page.press('Alt+N')
    await page.fill('scope', 'returns')
    await later(6000)
    expect(inBox(page)).toEqual(['returns'])
    expect(page.the('dialog', '').textContent).toMatch(/Not done, and still here: “orders[^”]*”/)
    await page.click(page.the('dialog button', 'Put it in the form'))
    expect(inBox(page)).toEqual(['orders'])
    expect(page.the('dialog', '').textContent).toContain('“returns”')
  })
})

describe('an operation’s form on a page of its own', () => {
  it('is asked about until it is started, as run history has it then; and what is typed since is again', async () => {
    let isOver = false
    const page = await open('/l/acme/commands/storage.create', {
      ...SAMPLES['commands/:operation']?.answers, [`${LEVEL}/commands/storage.create`]: { ...formOf('storage.create'), dry_run: false }, [START]: { problems: [], asks: [], started: 'S1' },
      [`${LEVEL}/started/S1`]: () => ({ operation: 'storage.create', ended: isOver, run_id: 'R1', ...(isOver ? { status: 'success', report: {}, errors: [] } : {}), warnings: [] }),
    })
    const scope = () => page.the('.param', 'scope').querySelector('input')?.value
    await page.fill('scope', 'orders')
    expect(asks()).toBe(true)
    await page.press('Ctrl+Enter')
    await later(500)
    expect([page.of('/start', 'POST').length, asks()]).toEqual([1, false])
    await page.fill('scope', 'returns')
    expect(asks()).toBe(true)
    isOver = true
    await later(3000)
    await goTo('/l/acme/runs')
    await goTo('/l/acme/commands/storage.create')
    await later(500)
    expect([scope(), asks()]).toEqual(['returns', true])
  })
})

describe('a run made again with a value changed', () => {
  it('has the value again after Esc, for that run and no other', async () => {
    const run = REAL.run.succeeded
    const rerun = madeOf('asks')
    const [name] = [rerun.fields.find(({ kind }) => kind === 'text')?.name ?? '']
    const answers = Object.fromEntries(['01', '02'].flatMap((id) => [[`${LEVEL}/runs/${id}`, { ...run, run_id: id }], [`${LEVEL}/runs/${id}/rerun`, rerun]]))
    const page = await open('/l/acme/runs/01', answers)
    const value = () => page.the('dialog .param', name).querySelector<HTMLInputElement>('input, select')?.value
    await page.click(page.button('Change and run again'))
    await page.fill(name, 'mine')
    await page.press('Escape')
    expect(asks()).toBe(true)
    await goTo('/l/acme/runs/02')
    await page.click(page.button('Change and run again'))
    expect(value()).toBe(rerun.values[name] ?? '')
    await page.press('Escape')
    await goTo('/l/acme/runs/01')
    await page.click(page.button('Change and run again'))
    expect(value()).toBe('mine')
  })
})

describe('a line of a page', () => {
  it('is there again and asked about, also as a row, and goes with Discard', async () => {
    const page = await open('/l/acme/tasks/W', { ...SAMPLES['tasks/:id']?.answers })
    const field = () => page.all<HTMLInputElement>('main input').find((one) => /subtask/i.test(one.getAttribute('aria-label') ?? '')) as HTMLInputElement
    field().focus()
    field().value = 'Call them'
    field().dispatchEvent(new Event('input', { bubbles: true }))
    await settled()
    expect(asks()).toBe(true)
    await goTo('/l/acme/runs')
    expect([asks(), notice(page).includes('What you typed there is kept, and not saved.')]).toEqual([true, true])
    await goTo('/l/acme/tasks/W')
    expect([field().value, asks()]).toEqual(['Call them', true])
    await goTo('/l/acme/runs')
    await page.click(page.the('.notice button', 'Discard'))
    expect(asks()).toBe(false)
    await goTo('/l/acme/tasks/W')
    expect(field().value).toBe('')
  })
})

describe('what is typed for a capture in the Inbox', () => {
  it('is there on another page and back, is asked about, and is thrown away with one press', async () => {
    const page = await open('/l/acme/inbox', { ...SAMPLES.inbox?.answers })
    const title = () => page.all('main .choices-name').find((one) => one.textContent === 'Title')?.parentElement?.querySelector('input') as HTMLInputElement
    const was = title().value
    title().focus()
    title().value = 'Another title'
    title().dispatchEvent(new Event('input', { bubbles: true }))
    title().dispatchEvent(new Event('change', { bubbles: true }))
    await settled()
    expect(asks()).toBe(true)
    await goTo('/l/acme/runs')
    expect(notice(page)).toContain('What you typed in the Inbox is kept, and not filed.')
    await goTo('/l/acme/inbox')
    expect(title().value).toBe('Another title')
    await goTo('/l/acme/runs')
    await page.click(page.the('.notice button', 'Discard'))
    expect(asks()).toBe(false)
    await goTo('/l/acme/inbox')
    expect(title().value).toBe(was)
  })
})

describe('the tags beside a list', () => {
  const many = Array.from({ length: 40 }, (_, at) => `t${String(at).padStart(2, '0')}`)
  it('are twelve and the rest by one press, with the one that is on among them', async () => {
    const counts = many.map((value, at) => ({ filter: 'tag', value, artifacts: 100 - at }))
    const page = await open('/l/acme/artifacts?tags=t30', { ...SAMPLES.artifacts?.answers, [`${LEVEL}/artifacts/counts`]: { ...REAL.artifact_counts, counts } })
    const chips = () => page.all('main button').map(({ textContent }) => /^#t\d\d/.exec(textContent ?? '')?.[0] ?? '').filter(Boolean)
    expect(chips()).toEqual(['#t30', ...many.slice(0, 11).map((tag) => `#${tag}`)])
    await page.click(page.the('main button', '28 more tags'))
    expect(chips()).toEqual(many.map((tag) => `#${tag}`))
    await page.click(page.the('main button', 'Fewer tags'))
    expect(chips()).toHaveLength(12)
  })
})

it('a form that is refused before it starts stays as it is', async () => {
  const page = await scopes({ problems: [{ field: 'scope', message: 'no such name', hint: null }] })
  await page.fill('scope', 'or ders')
  await page.press('Ctrl+Enter')
  await later(500)
  expect(inBox(page)).toEqual(['or ders'])
  expect(page.the('dialog .param.wrong', 'scope').textContent).toContain('no such name')
  await page.press('Escape')
  await again(page)
  expect(inBox(page)).toEqual(['or ders'])
})
it('a call that the console did not take leaves what was typed there', async () => {
  const page = await scopes()
  page.answers[START] = refused(503, 'LEVEL_UNREADABLE', 'its catalog can’t be read', 'Try again.')
  await page.fill('scope', 'orders')
  await page.press('Ctrl+Enter')
  await later(500)
  expect(inBox(page)).toEqual(['orders'])
  expect(asks()).toBe(true)
})
