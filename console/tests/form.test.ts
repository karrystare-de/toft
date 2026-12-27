// The run form of an operation (screen 4): any operation can be started from it, so what it sends,
// what it asks first and what it never shows is the sharpest part of the console.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { formOf, REAL } from './answers'
import { type Answers, type Asked, close, later, level, open, refused, settled } from './page'

afterEach(close)
const LEVEL = '/api/levels/acme'
const SECRET = 'hunter2-is-secret'
const BEGUN = { problems: [], asks: [], started: 'S1' }
const at = (operation: string) => `${LEVEL}/commands/${operation}`
const of = (operation: keyof typeof REAL.forms, more: Answers = {}): Answers => ({
  [at(operation)]: formOf(operation), [`POST ${at(operation)}/start`]: BEGUN,
  [`${LEVEL}/started/S1`]: REAL.ended.table, ...more,
})
type Page = Awaited<ReturnType<typeof open>>
const show = (operation: keyof typeof REAL.forms, more: Answers = {}) => open(`/l/acme/commands/${operation}`, of(operation, more))
const sent = (page: Page) => page.of('/start', 'POST').map((asked) => asked.body as { params: object; once: string; confirmed?: string[] })
const problems = (page: Page) => page.all('.param .problem').map((e) => e.textContent?.trim())
const run = (page: Page) => page.button('RunCtrlEnter')

it('is not remembered by the browser, whatever is typed in a run form', async () => {
  const page = await show('storage.create')
  await page.press('Alt+O')
  const typed = page.all('.param input[type=text], .param textarea') as (HTMLInputElement | HTMLTextAreaElement)[]
  expect(typed.length).toBeGreaterThan(2)
  // Edge writes what is typed in a field to its profile, `autocomplete=off` or not; not a code's
  expect(new Set(typed.map((field) => field.getAttribute('autocomplete')))).toEqual(new Set(['one-time-code']))
})

describe('a run form', () => {
  it('has a field for each param, with what it is for, its default and its choices', async () => {
    const page = await show('storage.create')
    expect(page.the('h1', '').textContent).toBe('storage.create')
    expect(page.text).toContain('S1 · changes things')
    await page.press('Alt+O')
    const fields = page.all('.param').map((e) => e.querySelector('.param-name b')?.textContent)
    const params = formOf('storage.create').fields.map((field) => field.name)
    expect([...fields].sort()).toEqual(params.filter((name) => name !== 'dry_run').sort())
    expect(params).toContain('dry_run') // which has a button of its own
    expect(page.button('Dry run')).toBeTruthy()
    expect(fields[0]).toBe('scope') // what is required comes first
    expect(page.the('.param', '--kind').querySelector('option')?.textContent).toContain('(default)')
  })
  it('says what the operation does, also of an S0 one that stops something', async () => {
    const page = await show('storage.create', { [at('storage.create')]: { ...formOf('storage.create'), tier: 'S0', does: 'loses' } })
    expect(page.text).toContain('may lose something')
    expect(page.text).toContain('S0 · asks first')
  })
  it('sends what was given and nothing else, so that every other param has its default', async () => {
    const page = await show('storage.create')
    await page.fill('scope', 'raw/orders')
    await page.press('Ctrl+Enter')
    expect(sent(page).map((body) => body.params)).toEqual([{ scope: 'raw/orders' }])
    expect(page.the('[aria-label=Result]', '').textContent).toContain('succeeded')
    expect(page.link('Open its run').getAttribute('href')).toBe(`/l/acme/runs/${REAL.ended.table.run_id}`)
    expect(page.all('.rows tbody tr')).toHaveLength((REAL.ended.table.report?.scopes as object[]).length)
  })
  it('has an answer that came for good, and asks for it no more when it is shown again', async () => {
    const page = await show('runtimes.explain')
    await page.press('Ctrl+Enter')
    const asked = page.of('/started/S1').length
    page.answers[`${LEVEL}/started/S1`] = refused(404, 'STARTED_NOT_FOUND', 'It is gone.', '') // one that is given once
    await page.click(page.link('Runs and jobs'))
    await page.press('Alt+ArrowLeft')
    await later(1000)
    expect(page.the('[aria-label=Result]', '').textContent).toContain('succeeded')
    expect(page.of('/started/S1')).toHaveLength(asked)
  })
  it('has the console let go of the answer of a call that still runs as the browser page goes', async () => {
    const goes = () => window.dispatchEvent(new Event('pagehide'))
    const left = () => page.of('/left', 'POST').map(({ path }) => path)
    const page = await show('runtimes.explain', { [`POST ${LEVEL}/started/S1/left`]: {}, [`${LEVEL}/started/S1`]: { ...REAL.ended.table, ended: false } })
    goes()
    expect(left()).toEqual([])
    await page.press('Ctrl+Enter')
    await page.click(page.link('Runs and jobs')) // the form is gone too, and could be come back to
    goes()
    expect(left()).toEqual([`${LEVEL}/started/S1/left`])
    await page.press('Alt+ArrowLeft')
    page.answers[`${LEVEL}/started/S1`] = REAL.ended.table
    await later(5000)
    goes()
    expect(left()).toHaveLength(1)
  })
  it('shows a missing or wrong value on its field with its hint, and starts nothing', async () => {
    const page = await show('storage.trash', { [`POST ${at('storage.trash')}/start`]: REAL.begun.wrong })
    await page.press('Ctrl+Enter')
    expect(problems(page)[0]).toContain('This is required. ')
    expect(document.activeElement?.closest('.param')?.textContent).toContain('scope')
    expect(document.activeElement?.getAttribute('aria-invalid')).toBe('true')
    expect(page.of('/started/S1')).toEqual([])
    await page.fill('scope', 'x') // what is changed is no problem any more
    expect(problems(page)).toEqual([])
  })
  it('opens the options when a problem is in one of them', async () => {
    const problem = { field: 'purpose', message: 'too long', hint: 'Say less.' }
    const page = await show('storage.create', { [`POST ${at('storage.create')}/start`]: { problems: [problem], asks: [], started: null } })
    await page.press('Ctrl+Enter')
    expect(problems(page)).toEqual(['too long. Say less.'])
    expect(document.activeElement?.closest('.param')?.textContent).toContain('--purpose')
  })
  it('gives an empty text only when it is asked to', async () => {
    const page = await show('storage.trash', { [`POST ${at('storage.trash')}/start`]: REAL.begun.wrong })
    await page.press('Ctrl+Enter')
    await page.click(page.button('Give an empty text'))
    expect(page.the('.param', 'SCOPE').querySelector('input')?.value).toBe("''")
    expect(page.the('.param', 'SCOPE').textContent).toContain('An empty text')
    await page.press('Ctrl+Enter')
    expect(sent(page).map((body) => body.params)).toEqual([{}, { scope: "''" }]) // the server reads it
  })
  it('gives an optional text empty the same way, and a choice that has one', async () => {
    const [field] = formOf('storage.create').fields
    const fields = [{ ...field, name: 'purpose', required: false }, { ...field, name: 'classification', required: false, kind: 'choice', choices: ['public', ''] }]
    const page = await show('storage.create', { [at('storage.create')]: { ...formOf('storage.create'), fields } })
    await page.fill('purpose', "''")
    expect(page.the('.param', 'purpose').textContent).toContain('An empty text')
    const choice = page.the('.param select', '') as HTMLSelectElement
    expect([...choice.options].map((option) => option.textContent)).toEqual(['not given', 'public', 'an empty text'])
    choice.value = "''"
    choice.dispatchEvent(new Event('change', { bubbles: true }))
    await page.press('Ctrl+Enter')
    expect(sent(page)[0]?.params).toEqual({ purpose: "''", classification: "''" })
  })
  it('shows each param as the command line takes it', async () => {
    const page = await show('storage.create')
    expect(page.the('.run-form', '').textContent).toContain('toft storage create SCOPE')
    expect(page.the('.param', 'SCOPE').querySelector('.param-name code')?.textContent).toBe('SCOPE')
    await page.press('Alt+O')
    expect(page.the('.param', '--purpose')).toBeTruthy()
  })
  it('shows what is not written in the open for what it is', async () => {
    const [field] = formOf('storage.create').fields
    const bad = 'a\u202Eb'
    const fields = [
      { ...field, name: 'one', names: true, default: bad }, { ...field, name: 'two', kind: 'choice', choices: [bad], default: bad },
    ]
    const page = await show('storage.create', {
      [at('storage.create')]: { ...formOf('storage.create'), fields }, [`${at('storage.create')}/names`]: { names: [bad, 'plain'], more: false },
    })
    await page.fill('one', 'a')
    await later(300)
    expect(page.shown).not.toContain('\u202E')
    expect(page.all('.param input').map((e) => e.getAttribute('placeholder'))).toEqual(['default: a⟨202E⟩b'])
    // what is picked is the name itself
    expect(page.all('datalist option').map((e) => [e.getAttribute('value'), e.getAttribute('label')])).toEqual([[bad, 'a⟨202E⟩b'], ['plain', null]])
  })
  it('takes several values, and a text of several lines', async () => {
    const field = { ...formOf('storage.create').fields[0], required: false }
    const fields = [{ ...field, name: 'tags', kind: 'list' }, { ...field, name: 'params', kind: 'pairs' }, { ...field, name: 'text' }, { ...field, name: 'force', kind: 'flag' }]
    const page = await show('storage.create', { [at('storage.create')]: { ...formOf('storage.create'), fields } })
    await page.fill('tags', 'a, b')
    await page.click(page.button('Another value'))
    await page.fill('tags, value 2', 'c')
    await page.click(page.button('Another value')) // left empty: it is none
    await page.fill('params', 'region=EMEA')
    await page.fill('text', 'one')
    await page.press('Shift+Enter')
    const area = page.the('textarea', '') as HTMLTextAreaElement
    expect(area.value).toBe('one\n')
    await page.fill('text', 'one\ntwo')
    await page.click(page.the('.param input[type=checkbox]', ''))
    await page.press('Ctrl+Enter')
    expect(sent(page)[0]?.params).toEqual({ tags: ['a, b', 'c'], params: ['region=EMEA'], text: 'one\ntwo', force: true })
  })
  it('offers the names the command line completes', async () => {
    const page = await show('storage.trash', { [`${at('storage.trash')}/names`]: ({ query }: Asked) => ({ names: [`${query.typed}aw`], more: false }) })
    await page.fill('scope', 'r')
    await later(300)
    expect(page.all('datalist option').map((e) => e.getAttribute('value'))).toEqual(['raw'])
    expect(page.of('/names').at(-1)?.query).toMatchObject({ field: 'scope', typed: 'r' })
  })
  it('asks for no names of a field that has none', async () => {
    const page = await show('storage.create')
    expect(formOf('storage.create').fields.find(({ name }) => name === 'scope')?.names).toBe(false)
    await page.fill('scope', 'raw')
    page.all<HTMLInputElement>('.run-form input')[0]?.dispatchEvent(new Event('focus'))
    await later(300)
    expect(page.of('/names')).toEqual([])
  })
  it('keeps what was typed for a reader who comes back, and drops it for a new one', async () => {
    const page = await show('storage.create')
    await page.fill('scope', 'raw')
    await page.click(page.the('nav a', 'Vault'))
    await page.press('Alt+ArrowLeft')
    expect((page.the('.param', 'SCOPE').querySelector('input'))?.value).toBe('raw')
    await page.click(page.the('nav a', 'Vault'))
    close()
    expect((await show('storage.create')).the('.param', 'SCOPE').querySelector('input')?.value).toBe('')
  })
  it('says that an operation is not offered, with the server’s reason', async () => {
    const page = await open('/l/acme/commands/dataset.read', { [at('dataset.read')]: refused(404, 'OPERATION_NOT_OFFERED', 'it gives rows', 'Use a notebook.') })
    expect(page.the('[role=alert]', '').textContent).toContain('Use a notebook.')
    expect(page.all('.param')).toEqual([])
    expect(page.link('Find another operation')).toBeTruthy()
  })
  it('can’t change a level that is archived', async () => {
    const page = await show('storage.create', { '/api/start': { ...REAL.start, levels: [level('acme', 2, 'blue', { status: 'archived', current: true })] } })
    expect(run(page).textContent).toContain('acme is archived')
    await page.press('Ctrl+Enter')
    expect(sent(page)).toEqual([])
  })
})

describe('one that deletes or can’t be undone', () => {
  const MOMENT = 500 // the question takes no key before
  const question = (page: Page) => page.all('[role=alertdialog]')[0]
  /** A server that asks first, as the real one does. */
  const asking = {
    [`POST ${at('storage.trash')}/start`]: ({ body }: Asked) =>
      (body as { confirmed?: string[] }).confirmed ? BEGUN : REAL.begun.asks,
  }
  it('says what it will do and asks first; Esc runs nothing', async () => {
    const page = await show('storage.trash', asking)
    await page.fill('scope', 'sales')
    await page.press('Ctrl+Enter')
    expect(page.the('[role=alertdialog]', '').textContent).toContain('It goes to the trash.')
    await page.press('Ctrl+Enter') // the key of Run says nothing to the question
    await later(MOMENT)
    await page.press('Escape')
    expect(page.all('[role=alertdialog]')).toEqual([])
    expect(sent(page).map((body) => body.confirmed)).toEqual([undefined])
    expect(page.of('/started/S1')).toEqual([])
    expect(document.activeElement?.closest('.param')?.textContent).toContain('SCOPE')
  })
  it('names what it is about', async () => {
    const page = await show('storage.trash', asking)
    await page.fill('scope', 'sales')
    await page.press('Ctrl+Enter')
    expect(question(page)?.getAttribute('aria-label')).toBe('Run storage.trash on sales?')
    const fields = [...formOf('storage.trash').fields.slice(0, 1), ...formOf('vault.export').fields]
    close()
    const more = await show('storage.trash', { ...asking, [at('storage.trash')]: { ...formOf('storage.trash'), fields } })
    await more.fill('scope', 'sales')
    await more.fill('path', '~/out')
    await more.fill('passphrase', SECRET)
    await more.fill('passphrase again', SECRET)
    await more.press('Ctrl+Enter')
    expect([...question(more)?.querySelectorAll('th, td') ?? []].map((e) => e.textContent?.trim()))
      .toEqual(['scope', 'sales', 'path', '~/out', 'passphrase', 'typed hidden'])
  })
  it('is asked no more once the form is changed: it runs what the form shows, or nothing', async () => {
    const page = await show('storage.trash', asking)
    await page.fill('scope', 'keep1')
    await page.press('Ctrl+Enter')
    await page.fill('scope', 'keep2')
    expect(question(page)).toBeUndefined()
    expect(document.activeElement?.closest('.param')?.textContent).toContain('scope') // still typing
    await page.press('Ctrl+Enter')
    expect(question(page)?.getAttribute('aria-label')).toContain('keep2')
    await later(500)
    await page.click(page.button('Run it'))
    expect(sent(page).map((body) => [body.params, body.confirmed])).toEqual([
      [{ scope: 'keep1' }, undefined], [{ scope: 'keep2' }, undefined], [{ scope: 'keep2' }, REAL.begun.asks.asks],
    ])
  })
  it('is not asked about what was changed while the server was asked', async () => {
    let answer: (body: object) => void = () => undefined
    const page = await show('storage.trash', { [`POST ${at('storage.trash')}/start`]: () => new Promise<object>((ok) => { answer = ok }) })
    await page.fill('scope', 'keep1')
    await page.press('Ctrl+Enter')
    await page.fill('scope', 'keep2')
    answer(REAL.begun.asks)
    await settled()
    expect(question(page)).toBeUndefined()
    expect(run(page).getAttribute('aria-disabled')).toBeNull()
  })
  it('takes no key for a moment: a second Enter was not meant for it', async () => {
    const page = await show('storage.trash', asking)
    await page.fill('scope', 'sales')
    await page.press('Ctrl+Enter')
    await later(180)
    await page.press('Enter')
    await page.press('Escape')
    expect(question(page)).toBeDefined()
    expect(sent(page)).toHaveLength(1)
    await later(MOMENT)
    await page.press('Enter')
    expect(sent(page)).toHaveLength(2)
  })
  it('takes no Enter that is typed in a field', async () => {
    const page = await show('storage.trash', asking)
    await page.fill('scope', 'sales')
    await page.press('Ctrl+Enter')
    await later(MOMENT)
    page.all('.param input')[0]?.focus()
    await page.press('Enter')
    expect(question(page)).toBeDefined()
    expect(sent(page)).toHaveLength(1)
    await page.press('Escape') // that keeps things as they are, from anywhere
    expect(question(page)).toBeUndefined()
  })
  it('gives the focus back to Run', async () => {
    const page = await show('storage.trash', asking)
    run(page).focus()
    await page.click(run(page))
    await later(MOMENT)
    await page.press('Escape')
    expect(document.activeElement).toBe(run(page))
  })
})

describe('a double click', () => {
  it('runs once, also when the second click comes after the answer', async () => {
    const page = await show('storage.create')
    run(page).click()
    run(page).click()
    await settled()
    run(page).click()
    await later(300)
    run(page).click()
    await settled()
    expect(sent(page)).toHaveLength(1)
    await later(1000)
    await page.press('Ctrl+Enter') // and then it can run again
    expect(sent(page)).toHaveLength(2)
    expect(sent(page)[0]?.once).not.toBe(sent(page)[1]?.once)
  })
  it('asks for the same call again after an answer that got lost, and for another one once it is changed', async () => {
    let lost = true
    const page = await show('storage.create', { [`POST ${at('storage.create')}/start`]: () => {
      if (lost) throw new TypeError('network')
      return BEGUN
    } })
    await page.fill('scope', 'raw')
    await page.press('Ctrl+Enter')
    expect(page.the('.run-form [role=alert]', '').textContent).toContain('How to fix')
    await page.press('Ctrl+Enter')
    await page.fill('scope', 'other')
    lost = false
    await page.press('Ctrl+Enter')
    const [first, second, third] = sent(page).map((body) => body.once)
    expect(second).toBe(first)
    expect(third).not.toBe(first)
  })
  it('says what a job did so far, while it runs', async () => {
    const steps = [{ id: 'rates', op: 'file', rows: 2 }, { id: 'kept', op: 'write', rows: 2 }]
    const running = { operation: 'pipeline.run', ended: false, run_id: 'R1', warnings: [], report: { steps, writes: [] }, cut: {} }
    const page = await show('storage.create', { [`${LEVEL}/started/S1`]: running })
    await page.press('Ctrl+Enter')
    await later(500)
    const result = page.the('[aria-label=Result]', '')
    expect(result.textContent).toMatch(/is running.*So far.*steps.*rates.*file.*kept.*write/s)
    expect(result.textContent).not.toContain('writes')
    page.answers[`${LEVEL}/started/S1`] = { ...running, report: null }
    await later(2100)
    expect(result.textContent).not.toContain('So far')
    expect(result.textContent).toContain('is running')
    page.answers[`${LEVEL}/started/S1`] = { ...running, ended: true, status: 'success', errors: [] }
    await later(2000)
    expect(result.textContent).toMatch(/succeeded.*steps.*rates/s)
    expect(result.textContent).not.toContain('So far')
  })
  it('can’t start another while one runs, and says that it runs', async () => {
    const running = { operation: 'storage.create', ended: false, run_id: null, warnings: [] }
    const page = await show('storage.create', { [`${LEVEL}/started/S1`]: running })
    await page.press('Ctrl+Enter')
    await later(5000)
    expect(run(page).textContent).toContain('storage.create is running')
    expect(page.the('[aria-label=Result]', '').textContent).toContain('It goes on when you leave this page')
    await page.press('Ctrl+Enter')
    expect(sent(page)).toHaveLength(1)
    page.answers[`${LEVEL}/started/S1`] = REAL.ended.table
    await later(1000)
    expect(page.the('[aria-label=Result]', '').textContent).toContain('succeeded')
    const asked = page.of('/started/S1').length
    await later(10_000)
    expect(page.of('/started/S1')).toHaveLength(asked) // it has ended: nothing more to ask
  })
})

describe('a call that did not start, or whose answer is gone', () => {
  const failed = { ...REAL.ended.refused, run_id: null, report: {}, errors: [{ code: 'TENANT_LOCKED', message: 'acme is held', hint: 'Unset it.', field: null }] }
  it('says why, and can be tried again', async () => {
    const page = await show('storage.create', { [`${LEVEL}/started/S1`]: failed })
    await page.press('Ctrl+Enter')
    await later(1000)
    const result = page.the('[aria-label=Result]', '').textContent
    expect(result).toContain('acme is held')
    expect(result).toContain('Unset it.')
    expect(page.text).not.toContain('is running')
    await page.press('Ctrl+Enter')
    expect(sent(page)).toHaveLength(2)
  })
  it('is no reason to wait when the console no longer knows it', async () => {
    const page = await show('storage.create', { [`${LEVEL}/started/S1`]: refused(404, 'STARTED_NOT_FOUND', 'the console no longer holds that call’s answer', 'Its run is in Runs and jobs.') })
    await page.press('Ctrl+Enter')
    await later(1000)
    expect(page.the('[aria-label=Result]', '').textContent).toContain('Its run is in Runs and jobs.')
    expect(page.text).not.toContain('is running')
    const asked = page.of('/started/S1').length
    await later(20_000)
    expect(page.of('/started/S1')).toHaveLength(asked)
    await page.press('Ctrl+Enter')
    expect(sent(page)).toHaveLength(2)
  })
  it('is asked for again after an answer that got lost, and is not said to run meanwhile', async () => {
    const page = await show('storage.create', { [`${LEVEL}/started/S1`]: refused(503, 'LEVEL_BUSY', 'another call runs', 'Wait.') })
    await page.press('Ctrl+Enter')
    await later(1000)
    expect(page.text).not.toContain('is running')
    await page.press('Ctrl+Enter')
    expect(sent(page)).toHaveLength(1)
    page.answers[`${LEVEL}/started/S1`] = REAL.ended.table
    await later(10_000)
    expect(page.the('[aria-label=Result]', '').textContent).toContain('succeeded')
  })
})

it('that is too large is not sent, and says what to do', async () => {
  const page = await show('storage.create', { [`POST ${at('storage.create')}/start`]: { problems: [], asks: [], started: 'S1' } })
  await page.press('Alt+O')
  await page.fill('scope', 'raw')
  const large = 'é'.repeat(524_288) // 1 MiB, as the server counts it
  await page.fill('purpose', large)
  await page.press('Ctrl+Enter')
  const said = page.the('.run-form .error', '').textContent
  expect(said).toContain('FORM_TOO_LARGE')
  expect(said).toContain('1.0 MiB')
  expect(said).toContain('s.storage.create(')
  expect(said).not.toContain('Start it again')
  expect(page.of('/start', 'POST')).toEqual([])
  for (const key of ['Alt+G', 'Alt+P']) {
    await page.press(key)
    expect(page.the('.notice', '').textContent).toContain('s.storage.create(')
    await page.press('Escape')
  }
  expect(page.of('/command', 'POST')).toEqual([])
  await page.fill('purpose', large.slice(1000))
  await page.press('Ctrl+Enter')
  expect(page.of('/start', 'POST')).toHaveLength(1)
})
it('a dry run is asked for as one, and Run then does it', async () => {
  const form = { ...formOf('storage.create'), dry_run: true, fields: [...formOf('storage.create').fields, { ...formOf('storage.create').fields[0], name: 'dry_run', flag: '--dry-run', kind: 'flag', required: false }] }
  const page = await show('storage.create', { [at('storage.create')]: form })
  expect(page.all('.param').some((e) => e.textContent?.includes('--dry-run'))).toBe(false)
  await page.fill('scope', 'raw')
  await page.press('Alt+W')
  await later(1000)
  await page.press('Ctrl+Enter')
  expect(sent(page).map((body) => body.params)).toEqual([{ scope: 'raw', dry_run: true }, { scope: 'raw' }])
})

it('shows a refusal of the call with its hint, and no answer', async () => {
  const page = await show('storage.create', { [`${LEVEL}/started/S1`]: REAL.ended.refused })
  await page.press('Ctrl+Enter')
  const result = page.the('[aria-label=Result]', '')
  expect(result.textContent).toContain('SCOPE_NOT_FOUND')
  expect(result.textContent).toContain('sales') // the close name, as the command line says it
  expect(result.textContent).not.toContain('It reported nothing')
})

it('puts a refusal of one param on its field', async () => {
  const errors = [{ code: 'NAME_TAKEN', message: 'raw is taken', hint: 'Pick another.', field: 'scope' }]
  const page = await show('storage.create', { [`${LEVEL}/started/S1`]: { ...REAL.ended.refused, errors } })
  await page.fill('scope', 'raw')
  await page.press('Ctrl+Enter')
  expect(problems(page)).toEqual(['raw is taken. Pick another.'])
})

describe('a secret', () => {
  const hidden = (page: Page) => page.all<HTMLInputElement>('.param input[type=password]')
  async function typed(page: Page, again = SECRET): Promise<void> {
    await page.fill('passphrase', SECRET)
    await page.fill('passphrase again', again)
  }
  /** Everywhere the browser keeps something, and all that the page shows. */
  const everywhere = (page: Page) => [
    page.shown, new XMLSerializer().serializeToString(document.body), document.title, location.href, JSON.stringify(history.state),
    JSON.stringify({ ...localStorage }), JSON.stringify({ ...sessionStorage }), document.cookie,
    JSON.stringify(page.asked.filter((asked) => !asked.path.endsWith('/start'))),
  ].join('\n')

  it('is typed hidden, and no password manager is asked for one', async () => {
    const page = await show('vault.export')
    expect(hidden(page).map((e) => e.autocomplete)).toEqual(['new-password', 'new-password'])
    await typed(page)
    expect(everywhere(page)).not.toContain(SECRET)
  })
  it('has a field that shows nothing, not even how long it is, and says beside it that something is typed', async () => {
    const page = await show('vault.export')
    const beside = () => page.all('.typed-hidden').map((one) => one.textContent)
    expect(beside()).toEqual(['nothing typed', 'nothing typed'])
    await page.fill('passphrase', SECRET)
    expect(beside()).toEqual(['typed, hidden', 'nothing typed'])
    expect(hidden(page).every((field) => field.classList.contains('no-ink'))).toBe(true)
    const [said] = hidden(page).map((field) => field.getAttribute('aria-describedby')?.split(' ').at(-1) ?? '')
    expect(document.getElementById(said ?? '')?.textContent).toBe('typed, hidden')
  })
  it('is typed twice alike, or nothing is sent', async () => {
    const page = await show('vault.export')
    await typed(page, 'something else')
    await page.press('Ctrl+Enter')
    expect(problems(page)).toEqual(['the two are not the same. Type it again, twice.'])
    expect(sent(page)).toEqual([])
    await page.fill('passphrase again', SECRET)
    expect(problems(page)).toEqual([])
  })
  it('is sent in the request’s body, then forgotten, and is nowhere else', async () => {
    const page = await show('vault.export')
    await typed(page)
    await page.press('Ctrl+Enter')
    expect(sent(page)[0]?.params).toEqual({ passphrase: SECRET })
    expect(hidden(page).map((e) => e.value)).toEqual(['', ''])
    expect(everywhere(page)).not.toContain(SECRET)
  })
  it('is not there for a reader who comes back, in a tab or beside, as what else was typed is', async () => {
    const page = await show('vault.export')
    await page.fill('path', '~/v.tftvault')
    await typed(page)
    await page.click(page.the('nav a', 'Vault'))
    await page.press('Alt+ArrowLeft')
    expect(page.the('.param', '--path').querySelector('input')?.value).toBe('~/v.tftvault')
    expect(hidden(page).map((e) => e.value)).toEqual(['', ''])
    await typed(page)
    await page.press('Alt+A')
    expect(hidden(page).map((e) => e.value)).toEqual(['', ''])
    await page.press('Alt+PageUp')
    expect(hidden(page).map((e) => e.value)).toEqual(['', ''])
  })
  it('of several lines is taken whole, and shows only how many there are', async () => {
    const page = await show('vault.export')
    const event = new Event('paste', { bubbles: true, cancelable: true })
    Object.assign(event, { clipboardData: { getData: () => `${SECRET}\r\nline two\n` } })
    hidden(page)[0]?.dispatchEvent(event)
    await settled()
    expect(page.the('.param', '--passphrase').textContent).toContain('3 lines pasted, hidden')
    expect(everywhere(page)).not.toContain(SECRET)
  })
  it('stays in the field when the call was refused, and shows in no error', async () => {
    const page = await show('vault.export', { [`POST ${at('vault.export')}/start`]: refused(503, 'LEVEL_BUSY', 'busy', 'Wait.') })
    await typed(page)
    await page.press('Ctrl+Enter')
    expect(page.the('.run-form [role=alert]', '').textContent).toContain('Wait.')
    expect(hidden(page)[0]?.value).toBe(SECRET)
    expect(everywhere(page)).not.toContain(SECRET)
  })
  it('is not given to what suggests names, which asks by an address', async () => {
    const [path, passphrase] = formOf('vault.export').fields
    const fields = [{ ...path, names: true, names_need: ['passphrase'] }, passphrase]
    const page = await show('vault.export', { [at('vault.export')]: { ...formOf('vault.export'), fields }, [`${at('vault.export')}/names`]: { names: [], more: false } })
    await typed(page)
    await page.fill('path', '~')
    await later(500)
    expect(page.of('/names').map((asked) => asked.query)).toContainEqual({ field: 'path', typed: '~', given: '{}' })
    expect(everywhere(page)).not.toContain(SECRET)
  })
  it('is not written to the console of the browser', async () => {
    const said = ['log', 'info', 'warn', 'error', 'debug'].map((how) => vi.spyOn(console, how as 'log').mockImplementation(() => undefined))
    const page = await show('vault.export', { [`POST ${at('vault.export')}/start`]: refused(500, 'X', 'no', 'Look.') })
    await typed(page)
    await page.press('Ctrl+Enter')
    expect(JSON.stringify(said.map((one) => one.mock.calls))).not.toContain(SECRET)
    vi.restoreAllMocks()
  })
})
