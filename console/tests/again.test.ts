// What is made again (screen 28): a run, from its page or the list, a preset, and a run's call as a
// command to copy. What is sent, what is asked first and what is shown nowhere is what matters.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { madeOf, REAL } from './answers'
import { type Answers, type Asked, close, later, open, refused, row, settled, undoneBy } from './page'

afterEach(close)
const LEVEL = '/api/levels/acme'
const toGive = (field: string) => ({ field, why: 'run history keeps only its names', kept: null })
const MARK = 'hunter2-is-secret'
const RUN = REAL.run.succeeded
const AT = `${LEVEL}/runs/${RUN.run_id}`
const whole = madeOf('whole')
const asks = madeOf('asks')
const BEGUN = { problems: [], asks: [], started: 'S1' }
const STARTED = { operation: 'runs.rerun', ended: false, run_id: REAL.reran.run_id, warnings: [] }
type Page = Awaited<ReturnType<typeof open>>
const show = (more: Answers = {}, run: object = RUN) => open(`/l/acme/runs/${RUN.run_id}`, {
  [AT]: run, [`${AT}/log`]: REAL.log.none, [`${AT}/rerun`]: whole, [`POST ${AT}/rerun`]: BEGUN,
  [`${LEVEL}/started/S1`]: STARTED, [`${LEVEL}/runs/${REAL.reran.run_id}`]: REAL.reran,
  [`${LEVEL}/runs/${REAL.reran.run_id}/log`]: REAL.log.none, ...more,
})
interface Sent { params: Record<string, unknown>; once: string; confirmed?: string[]; saved_at?: string }
const sent = (page: Page, path = '/rerun') => page.of(path, 'POST').map((asked) => asked.body as Sent)
const notice = (page: Page) => page.all('.notice')[0]?.textContent?.replace(/\s+/g, ' ').trim() ?? ''
const inBox = (page: Page) => page.all('dialog[open]')
const value = (page: Page, name: string) => page.the('dialog .param', name).querySelector('input')

describe('a run again', () => {
  it('starts at once when all of it was kept, and says which run it is', async () => {
    const page = await show()
    await page.press('Alt+R')
    await later(500)
    expect(sent(page)).toEqual([{ params: {}, once: expect.any(String) }])
    expect(inBox(page)).toEqual([])
    expect(notice(page)).toContain(`Re-run of ${whole.name} started as run ${REAL.reran.run_id.slice(0, 10)}… (runs.rerun).`)
    await page.press('Alt+D')
    expect(window.location.pathname).toBe(`/l/acme/runs/${REAL.reran.run_id}`)
    expect(page.the('section.card', 'Summary').textContent).toContain('re-run of')
    expect(page.link(`${REAL.reran.rerun_of?.slice(0, 10)}…`).getAttribute('href')).toBe(`/l/acme/runs/${REAL.reran.rerun_of}`)
  })
  it('whose call has date words says the days of the run, and starts once they were there to read', async () => {
    const days = { today: '2026-12-24', now: '2026-12-25', dates: [{ name: 'day', word: '@yesterday', day: '2026-12-23' }] }
    const page = await show({
      [`${AT}/rerun`]: { ...whole, dated: true }, [`POST ${AT}/rerun/days`]: days,
      [`POST ${AT}/rerun`]: ({ body }: Asked) => ((body as { days?: object }).days ? BEGUN : { problems: [], asks: [], started: null, days }),
    })
    await page.press('Alt+R')
    await later(500)
    expect(sent(page)).toHaveLength(1)
    expect(page.of('/started/S1')).toEqual([])
    const [box] = inBox(page)
    expect(box?.textContent).toContain('Its date words are the days they were in that run')
    expect(box?.querySelector('.days-said')?.textContent).toContain('@yesterday is 23 Dec. Counted from 24 Dec')
    await page.press('Ctrl+Enter')
    await later(500)
    expect((sent(page).at(-1) as { days?: object }).days).toEqual(days)
    expect(inBox(page)).toEqual([])
    expect(notice(page)).toContain(`Re-run of ${whole.name} started`)
  })
  it('of a restore is what the pages of its level wait for, until it has ended', async () => {
    let now: object = { run_id: null, progress: { done: 1024, total: 4096 } }
    const page = await show({ [`${AT}/rerun`]: { ...whole, name: 'backup.restore' }, [`${LEVEL}/started/S1`]: () => ({ ...STARTED, ...now }) })
    await page.press('Alt+R')
    await later(500)
    expect(page.the('.note', '').textContent).toMatch(/Restoring acme: 1\.0 KiB of 4\.0 KiB \(25%\).*The pages of acme wait/)
    now = { ended: true, status: 'success', errors: [] }
    await later(2000)
    expect(page.all('.note')).toEqual([])
    expect(notice(page)).toMatch(/Re-run of backup\.restore ended as run .* \(runs\.rerun\)\./)
  })
  it('of a restore is waited for no longer once the console does not know it any more', async () => {
    const page = await show({ [`${AT}/rerun`]: { ...whole, name: 'backup.restore' }, [`${LEVEL}/started/S1`]: refused(404, 'STARTED_NOT_FOUND', 'it is gone', 'Look in Runs.') })
    await page.press('Alt+R')
    await later(500)
    expect(page.all('.note')).toEqual([])
    expect(notice(page)).toContain('it is gone')
  })
  it('is one call for two quick clicks, and for a second press while it starts', async () => {
    const page = await show()
    const button = page.button('Re-run')
    button.click()
    button.click()
    await settled()
    await page.click(button)
    expect(sent(page)).toHaveLength(1)
    await later(1000)
    await page.click(button)
    expect(sent(page)).toHaveLength(2)
    expect(new Set(sent(page).map(({ once }) => once)).size).toBe(2)
  })
  it('asks for what was dropped in a form over the page, and sends that alone', async () => {
    const page = await show({ [`${AT}/rerun`]: asks })
    await page.press('Alt+R')
    expect(sent(page)).toEqual([])
    const dialog = page.the('dialog[open]', 'Re-run artifacts.describe')
    expect(dialog.textContent).toContain('asked for again')
    expect(page.the('dialog .param', 'text').textContent).toContain('run history keeps only its size')
    expect(page.the('dialog .param .pill', '').textContent).toBe('not recorded')
    expect(document.activeElement).toBe(value(page, 'text')) // the first to give
    expect(value(page, 'id')?.value).toBe(asks.values.id)
    await page.fill('text', 'Why it is there.')
    await page.press('Ctrl+Enter')
    await later(500)
    expect(sent(page).map(({ params }) => params)).toEqual([{ text: 'Why it is there.' }])
    expect(inBox(page)).toEqual([])
    expect(notice(page)).toContain('started as run')
  })
  it('says on its field what is still missing, and Esc leaves things as they are', async () => {
    const problem = { field: 'text', message: 'Give it again: run history keeps only its size', hint: null }
    const page = await show({ [`${AT}/rerun`]: asks, [`POST ${AT}/rerun`]: { ...BEGUN, problems: [problem], started: null } })
    const button = page.button('Re-run')
    button.focus()
    await page.press('Alt+R')
    await later(500)
    await page.press('Ctrl+Enter')
    expect(page.the('dialog .problem', '').textContent).toContain('Give it again')
    expect(document.activeElement).toBe(value(page, 'text'))
    await page.press('Escape')
    expect(inBox(page)).toEqual([])
    expect(document.activeElement).toBe(button)
    expect(page.of('/started/S1')).toEqual([])
  })
  it('opens the form too when the operation takes something else now', async () => {
    const problem = { field: 'kind', message: 'This is not one of its choices', hint: 'Pick one.' }
    const page = await show({ [`POST ${AT}/rerun`]: { ...BEGUN, problems: [problem], started: null } })
    await page.press('Alt+R')
    expect(page.the('dialog[open]', '').textContent).toContain('takes something else now')
    expect(page.the('dialog .param.wrong', 'kind').textContent).toContain('This is not one of its choices')
  })
  it('asks first before what the call loses, with the values it is asked for', async () => {
    const answer = ({ body }: Asked) => ((body as Sent).confirmed ? BEGUN : { ...BEGUN, asks: ['It is deleted.'], started: null })
    const page = await show({ [`POST ${AT}/rerun`]: answer })
    await page.press('Alt+R')
    const box = page.the('dialog[open]', 'It is deleted.')
    expect(box.textContent).toContain(String(whole.values.kind))
    await later(600)
    await page.press('Escape')
    expect(inBox(page)).toEqual([])
    expect(sent(page)).toHaveLength(1)
    await later(1000)
    await page.press('Alt+R')
    await later(600)
    await page.press('Enter')
    expect(sent(page).map(({ confirmed }) => confirmed)).toEqual([undefined, undefined, ['It is deleted.']])
    expect(sent(page)[1]?.once).toBe(sent(page)[2]?.once)
  })
  it('asks twice where the server does, and two Enters answer one question only', async () => {
    const once = ['It is deleted.']
    const twice = [...once, 'toft asks twice before this one.']
    const page = await show({
      [`POST ${AT}/rerun`]: ({ body }: Asked) => {
        const said = (body as Sent).confirmed?.length ?? 0
        return said === 2 ? BEGUN : { ...BEGUN, asks: said ? twice : once, started: null }
      },
    })
    await page.press('Alt+R')
    await later(600)
    await page.press('Enter')
    await later(600)
    await page.press('Enter')
    expect(sent(page).map(({ confirmed }) => confirmed)).toEqual([undefined, once])
    expect(page.the('dialog[open]', 'toft asks twice').textContent).toContain('Yes, run it')
    await page.press('Alt+Y')
    expect(sent(page).at(-1)?.confirmed).toEqual(twice)
    expect(inBox(page)).toEqual([])
  })
  it('takes a yes back when a value is changed after it was asked', async () => {
    const answer = ({ body }: Asked) => ((body as Sent).confirmed ? BEGUN : { ...BEGUN, asks: ['It is deleted.'], started: null })
    const page = await show({ [`${AT}/rerun`]: asks, [`POST ${AT}/rerun`]: answer })
    await page.press('Alt+R')
    await page.fill('text', 'one')
    await page.press('Ctrl+Enter')
    expect(page.the('dialog .confirm', '').textContent).toContain('It is deleted.')
    await page.fill('text', 'two')
    expect(page.all('dialog .confirm')).toEqual([])
    expect(sent(page)).toHaveLength(1)
    await page.press('Ctrl+Enter')
    await later(600)
    await page.press('Escape') // answers the question, not the form
    expect(page.all('dialog .confirm')).toEqual([])
    expect(value(page, 'text')?.value).toBe('two')
    await page.press('Ctrl+Enter')
    await later(600)
    await page.press('Enter')
    expect(sent(page).at(-1)).toMatchObject({ params: { text: 'two' }, confirmed: ['It is deleted.'] })
  })
  it('types a dropped secret hidden, and keeps it nowhere', async () => {
    const fields = asks.fields.map((field) => ({ ...field, secret: field.name === 'text' }))
    const page = await show({ [`${AT}/rerun`]: { ...asks, fields }, [`POST ${AT}/rerun`]: refused(500, 'X', 'no', 'Again.') })
    await page.press('Alt+R')
    expect(value(page, 'text')?.type).toBe('password')
    expect(value(page, 'text')?.placeholder).toBe('type it again')
    await page.fill('text', MARK)
    await page.press('Ctrl+Enter')
    expect(sent(page)[0]?.params).toEqual({ text: MARK })
    expect(page.the('dialog .error', '').textContent).toContain('no')
    expect(page.text + page.all('*').flatMap((e) => [...e.attributes]).map(({ value: v }) => v).join(' ')).not.toContain(MARK)
    const kept = [window.location.href, JSON.stringify(window.history.state), ...Object.values(localStorage), ...Object.values(sessionStorage)]
    expect(kept.join(' ')).not.toContain(MARK)
    expect(page.asked.filter(({ method }) => method === 'GET').map((a) => JSON.stringify(a)).join(' ')).not.toContain(MARK)
  })
  it('says why it was refused, or why the new run failed', async () => {
    const no = await show({ [`${AT}/rerun`]: refused(409, 'PARAMS_CHANGED', 'it no longer takes `x`', 'See its help.') })
    await no.press('Alt+R')
    expect(notice(no)).toContain('it no longer takes `x` See its help.')
    close()
    const failed = { ...STARTED, ended: true, status: 'failed', errors: [{ code: 'BUSY', message: 'the file is open', hint: 'Close it.', field: null }] }
    const page = await show({ [`${LEVEL}/started/S1`]: failed })
    await page.press('Alt+R')
    await later(400)
    expect(notice(page)).toContain('The re-run of storage.list failed: the file is open Close it.')
    expect(page.button('OpenAltD')).toBeTruthy()
  })
  it('says that a param is new since, whose default was taken', async () => {
    const warnings = [{ code: 'PARAMS_ADDED', message: 'storage.list has gained `more`', hint: null }]
    const page = await show({ [`${LEVEL}/started/S1`]: { ...STARTED, ended: true, warnings } })
    await page.press('Alt+R')
    await later(400)
    expect(notice(page)).toContain('has gained `more`')
  })
  it('can’t be pressed while the run goes on, or for a part of another one', async () => {
    const page = await show({}, { ...RUN, status: 'running', job: true })
    expect(page.button('Re-run').getAttribute('aria-disabled')).toBe('true')
    expect(page.button('Re-run').textContent).toContain('still running')
    await page.press('Alt+R')
    expect(page.of('/rerun')).toEqual([])
    close()
    expect((await show({}, REAL.run.child)).button('Re-run').textContent).toContain('part of another run')
  })
  it('says when the console never makes that call again, and what to type', async () => {
    const no_rerun = 'The console does not run db.fetch_all: no page shows it. In a terminal: toft runs rerun 01'
    const page = await show({}, { ...RUN, params: { sql: 'select 1', binds: '<redacted>' }, no_rerun })
    expect(page.button('Re-run').textContent).toContain(no_rerun)
    expect(page.the('section.card', 'Params').textContent).toContain(no_rerun)
    expect(page.text).not.toContain('asks for what the record dropped')
    expect(page.button('Copy as command').getAttribute('aria-disabled')).toBeNull()
  })
  it('is not offered of a tenant command, nor as a preset or a command', async () => {
    const no_rerun = 'tenant.archive is a tenant command, which no session makes again.'
    const page = await show({}, { ...RUN, operation: 'tenant.archive', module: 'tenant', no_rerun })
    for (const name of ['Re-run', 'Save as preset', 'Copy as command']) expect(page.button(name).textContent).toContain(no_rerun)
    await page.press('Alt+P')
    await page.press('Alt+G')
    expect(page.all('dialog')).toEqual([])
    expect(page.of('/command')).toEqual([])
  })
  it('is offered after a job was cancelled', async () => {
    const page = await show({ [`POST ${AT}/cancel`]: { run_id: 'R', operation: RUN.operation, status: 'cancelled' } }, { ...RUN, status: 'running', job: true, can_cancel: true })
    await page.press('Alt+C')
    await later(600)
    await page.press('Enter')
    expect(notice(page)).toContain('Cancelled')
    await page.press('Alt+D')
    expect(sent(page)).toHaveLength(1)
  })
  it('says on the run’s page that a dropped param is asked for', async () => {
    const said = 'asks for what the record dropped'
    expect((await show({}, { ...RUN, asks_for: [toGive('file')], params: { scope: 'raw', file: 'a.csv' } })).text).toContain(said)
    close()
    // the server knows which they are: a text may read like a mark
    expect((await show({}, { ...RUN, asks_for: [], params: { scope: '<3 values>' } })).text).not.toContain(said)
  })
  it('asks for the same call again when the answer got lost, and for a new one after it came', async () => {
    const page = await show({ [`POST ${AT}/rerun`]: () => { throw new TypeError('Failed to fetch') } })
    await page.press('Alt+R')
    expect(notice(page)).toContain('the connection broke before the console said what came of this')
    page.answers[`POST ${AT}/rerun`] = BEGUN
    await later(800)
    await page.press('Alt+R')
    await later(800)
    await page.press('Alt+R')
    const [lost, same, other] = sent(page).map(({ once }) => once)
    expect(same).toBe(lost)
    expect(other).not.toBe(lost)
  })
  it('of a dry run says that it is one', async () => {
    const page = await show({ [`${AT}/rerun`]: { ...whole, values: { ...whole.values, dry_run: 'yes' } } })
    await page.press('Alt+R')
    await settled()
    expect(notice(page)).toContain('It was a dry run, and so is this one')
  })
})

describe('a run again with a value changed', () => {
  const NAME = 'Change and run again'
  const changing = async (more: Answers = {}, run: object = RUN) => {
    const page = await show(more, run)
    await page.click(page.button(NAME))
    return page
  }
  it('opens the form filled in though history kept all of it, and starts nothing by itself', async () => {
    const page = await changing()
    await later(5000)
    expect(sent(page)).toEqual([])
    const dialog = page.the('dialog[open]', `Change and run ${whole.name} again`)
    expect(dialog.textContent).toContain('What it ran with is filled in')
    expect(dialog.textContent).not.toContain('takes something else now')
    const [name, was] = Object.entries(whole.values).find(([, one]) => typeof one === 'string') as [string, string]
    expect(page.the('dialog .param', name).querySelector<HTMLInputElement>('input, select')?.value).toBe(was)
  })
  it('sends only what was changed, once Run is pressed, and says which run it is', async () => {
    const page = await changing({ [`${AT}/rerun`]: { ...asks, again: [], values: { ...asks.values, text: 'As it was.' } } })
    await page.fill('text', 'Another reason.')
    await page.press('Ctrl+Enter')
    await later(500)
    expect(sent(page).map(({ params }) => params)).toEqual([{ text: 'Another reason.' }])
    expect(inBox(page)).toEqual([])
    expect(notice(page)).toContain('started as run')
  })
  it('asks for what history did not keep: the field is empty and says why, with no mark in it', async () => {
    const page = await changing({ [`${AT}/rerun`]: asks })
    const param = page.the('dialog .param', 'text')
    expect(param.textContent).toContain('run history keeps only its size')
    expect(value(page, 'text')?.value).toBe('')
    expect(page.the('dialog[open]', '').textContent).toContain('asked for again')
    expect(page.all<HTMLInputElement>('dialog input').map((one) => one.value).join(' ')).not.toMatch(/<redacted>|<\d/)
  })
  it('says of what history keeps none of that it does not keep it, and of nothing that it was typed hidden', async () => {
    const page = await changing({ [`${AT}/rerun`]: { ...asks, fields: [...asks.fields, { ...asks.fields.find(({ name }) => name === 'text'), name: 'note' }] } })
    await page.fill('text', 'Another reason.')
    await page.press('Escape')
    expect(notice(page)).toContain('is not kept, as run history does not keep it.')
    await later(1000)
    await page.click(page.button(NAME))
    expect(page.the('dialog[open]', '').textContent).not.toContain('as you left it')
    await page.fill('text', 'Another reason.')
    await page.fill('note', 'Mine')
    await page.press('Escape')
    expect(notice(page)).toContain('is kept, but for what run history does not keep, and not saved.')
    await later(1000)
    await page.click(page.button(NAME))
    expect([value(page, 'text')?.value, value(page, 'note')?.value]).toEqual(['', 'Mine'])
    const said = page.the('dialog[open]', '').textContent ?? ''
    expect(said).toContain('Filled in as you left it, but for what run history does not keep: type that again.')
    expect(said).not.toContain('typed hidden')
  })
  it('has the date words it ran with, and the days they were then', async () => {
    const days = { today: '2026-12-24', now: '2026-12-25', dates: [{ name: 'day', word: '@yesterday', day: '2026-12-23' }] }
    const page = await changing({ [`${AT}/rerun`]: { ...whole, dated: true }, [`POST ${AT}/rerun/days`]: days })
    await later(500)
    const box = page.the('dialog[open]', `Change and run ${whole.name} again`)
    expect(box.querySelector('.days-said')?.textContent).toContain('@yesterday is 23 Dec. Counted from 24 Dec')
    expect(sent(page)).toEqual([])
    await page.press('Ctrl+Enter')
    await later(500)
    expect((sent(page).at(-1) as { days?: object }).days).toEqual(days)
  })
  it('says at once which value the operation takes no longer', async () => {
    const wrong = [{ field: 'kind', message: 'This is not one of its choices', hint: 'Pick one.' }]
    const page = await changing({ [`${AT}/rerun`]: { ...whole, wrong } })
    expect(page.the('dialog .param.wrong', 'kind').textContent).toContain('This is not one of its choices')
  })
  it('of an operation that is gone says so', async () => {
    const page = await changing({ [`${AT}/rerun`]: refused(404, 'OPERATION_NOT_FOUND', 'there is no operation shop.old', 'See Tools.') })
    expect(inBox(page)).toEqual([])
    expect(notice(page)).toContain('there is no operation shop.old')
  })
  it('asks first what the operation asks first, of what the form holds then', async () => {
    const answer = ({ body }: Asked) => ((body as Sent).confirmed ? BEGUN : { ...BEGUN, asks: ['It is production.'], started: null })
    const page = await changing({ [`${AT}/rerun`]: asks, [`POST ${AT}/rerun`]: answer })
    await page.fill('text', 'Why.')
    await page.press('Ctrl+Enter')
    expect(page.the('dialog .confirm', '').textContent).toContain('It is production.')
    await later(600)
    await page.press('Enter')
    expect(sent(page).map(({ confirmed }) => confirmed)).toEqual([undefined, ['It is production.']])
  })
  it('changes nothing on Esc, and gives the button its focus back', async () => {
    const page = await show()
    page.button(NAME).focus()
    await page.click(page.button(NAME))
    await page.press('Escape')
    expect(inBox(page)).toEqual([])
    expect(document.activeElement).toBe(page.button(NAME))
    expect(sent(page)).toEqual([])
  })
  it('can’t be pressed where Re-run can’t', async () => {
    const page = await show({}, { ...RUN, status: 'running', job: true })
    expect(page.button(NAME).textContent).toContain('still running')
    await page.click(page.button(NAME))
    expect(page.of('/rerun')).toEqual([])
    close()
    expect((await show({}, REAL.run.child)).button(NAME).textContent).toContain('part of another run')
  })
  it('is there for each of a tool’s last runs, and they are asked for again once it runs', async () => {
    const at = `${LEVEL}/runs/B`
    const page = await open(`/l/acme/commands/${asks.name}`, {
      [`${LEVEL}/commands/${asks.name}`]: asks, [`${LEVEL}/presets`]: { presets: [] },
      [`${LEVEL}/runs`]: { runs: [row('A', { status: 'running' }), row('B', { about: 'orders' }), row('C', { parent: 'P', started_at: '2026-12-22T14:00:01.000+00:00' })], more: false },
      [`${at}/rerun`]: asks, [`POST ${at}/rerun`]: BEGUN, [`${LEVEL}/started/S1`]: STARTED,
    })
    const last = page.all<HTMLButtonElement>('[aria-label="Its last runs"] li button')
    expect(last).toHaveLength(3)
    expect(new Set(last.map((one) => one.getAttribute('aria-label'))).size).toBe(3)
    expect(last.map((one) => one.getAttribute('aria-disabled'))).toEqual(['true', null, 'true'])
    await page.click(last[1] as HTMLElement)
    expect(page.the('dialog[open]', '').textContent).toContain('asked for again')
    const given = value(page, 'text') as HTMLInputElement // the page's own form has a field of that name too
    given.value = 'Why.'
    given.dispatchEvent(new Event('input', { bubbles: true }))
    const before = page.of('/acme/runs').length
    await page.press('Ctrl+Enter')
    await later(1000)
    expect(page.of('/runs/B/rerun', 'POST').map(({ body }) => (body as Sent).params)).toEqual([{ text: 'Why.' }])
    expect(notice(page)).toContain('started as run')
    expect(page.of('/acme/runs').length).toBeGreaterThan(before)
  })
})

describe('the last failed run', () => {
  const list = (runs: object[]): Answers => ({
    [`${LEVEL}/runs`]: ({ query }: Asked) => ({ runs: query.status === 'failed' ? runs : [row('A')], more: false }),
    [`${LEVEL}/runs/B/rerun`]: whole, [`POST ${LEVEL}/runs/B/rerun`]: BEGUN, [`${LEVEL}/started/S1`]: STARTED,
  })
  it('is made again from the list', async () => {
    const page = await open('/l/acme/runs', list([row('B', { status: 'failed' }), row('C', { status: 'failed' })]))
    await page.press('Alt+R')
    await later(400)
    expect(page.of('/runs/B/rerun', 'POST')).toHaveLength(1)
    expect(notice(page)).toContain('started as run')
  })
  it('says when there is none', async () => {
    const page = await open('/l/acme/runs', list([]))
    await page.press('Alt+R')
    expect(notice(page)).toContain('No failed run in acme to re-run.')
  })
})

describe('a preset of a run', () => {
  const SAVED = { ...REAL.saved, id: 'P1', name: 'daily' }
  it('is saved under a name that is there already, and undone', async () => {
    const page = await show({ [`POST ${LEVEL}/presets`]: () => ({ ...SAVED, ...undoneBy() }) })
    await page.press('Alt+P')
    const [name] = page.all<HTMLInputElement>('dialog input') as [HTMLInputElement]
    expect(document.activeElement).toBe(name)
    expect(name.value).toMatch(/^storage_create_[a-z0-9_]+$/)
    expect(page.the('dialog', 'Save as preset').textContent).toContain('storage.create')
    await page.fill('Name', 'daily')
    await page.press('Ctrl+Enter')
    expect(page.of('/presets', 'POST').map(({ body }) => body)).toEqual([{ name: 'daily', run_id: RUN.run_id }])
    expect(inBox(page)).toEqual([])
    expect(notice(page)).toContain('Saved the preset daily (runs.preset_save).')
    await page.press('Alt+Z')
    expect(page.of('/changes/RUN1/undo', 'POST')).toHaveLength(1)
  })
  it.each([['another level', 'Alt+3'], ['Global', 'Alt+0']])('is not named while %s is open, also when its answer tells of no run', async (_, keys) => {
    const page = await show({ [`POST ${LEVEL}/presets`]: () => ({ ...SAVED, runs_made: undefined }) })
    await page.press('Alt+P')
    await page.fill('Name', 'daily')
    await page.press('Ctrl+Enter')
    await page.press(keys)
    expect(notice(page)).toMatch(/^In acme: something was changed, today \d\d:\d\d\. This can't be undone\.\s*Hide/)
    await page.press('Alt+2')
    expect(notice(page)).toContain('Saved the preset daily')
  })
  it('says what it asks for each time, and that a name is taken', async () => {
    const taken = refused(409, 'PRESET_EXISTS', 'there is a preset `daily` here already', 'Pick another name.')
    const page = await show({ [`POST ${LEVEL}/presets`]: taken }, { ...RUN, asks_for: [toGive('settings')], params: { scope: 'raw', settings: ['a'], dry_run: true } })
    await page.press('Alt+P')
    expect(page.the('dialog', '').textContent).toContain('asked for each time it runs: settings')
    expect(page.the('dialog', '').textContent).toContain('It was a dry run, and each run of the preset is one')
    await later(500)
    await page.press('Ctrl+Enter')
    expect(page.the('dialog .error', '').textContent).toContain('Pick another name.')
    expect(inBox(page)).toHaveLength(1)
    await page.fill('Name', ' ')
    expect(page.button('SaveCtrlEnter').getAttribute('aria-disabled')).toBe('true')
  })
})

describe('a run’s command', () => {
  const clipboard = (writeText: (text: string) => Promise<void>) => vi.stubGlobal('navigator', { clipboard: { writeText } })
  it('is copied as it is, and says what to fill in', async () => {
    const copied: string[] = []
    clipboard(async (text) => void copied.push(text))
    const page = await show({ [`${AT}/command`]: REAL.command })
    await page.press('Alt+G')
    expect(copied).toEqual([REAL.command.command])
    expect(notice(page)).toContain(`Copied: ${REAL.command.command}`)
    expect(notice(page)).toContain('Paste it in bash or PowerShell. Type what run history never kept in the place of <text>.')
  })
  it('says where it works when a script started the console', async () => {
    clipboard(async () => undefined)
    const page = await show({ [`${AT}/command`]: { command: 'D:/toft/run.bat -- runs list', lacks: [], folder: true } })
    await page.press('Alt+G')
    expect(notice(page)).toContain('in the folder you started the console in')
  })
  it('is there to select when the browser does not copy it, and says why there is none', async () => {
    clipboard(() => Promise.reject(new Error('denied')))
    const page = await show({ [`${AT}/command`]: REAL.command })
    await page.press('Alt+G')
    expect(notice(page)).toContain(`Here it is, to select: ${REAL.command.command}`)
    page.answers[`${AT}/command`] = refused(422, 'NO_COMMAND', 'it can’t be written as a command', 'Run it again instead.')
    await page.press('Alt+G')
    expect(notice(page)).toContain('Run it again instead.')
  })
})

describe('the presets', () => {
  const own = `${LEVEL}/presets/say-why`
  const saved_at = '2026-12-22T14:00:00.000+00:00'
  const PRESETS: Answers = {
    [`${LEVEL}/presets`]: REAL.presets, [own]: REAL.preset, [`${own}/run`]: { ...asks, saved_at }, [`POST ${own}/run`]: BEGUN,
    [`${LEVEL}/started/S1`]: REAL.ended.table,
  }
  it('are listed, the level’s own and personal’s, and open their form', async () => {
    const page = await open('/l/acme/presets', PRESETS)
    expect(page.all('tbody tr').map((tr) => tr.querySelector('a')?.textContent)).toEqual(['say-why', 'personal:folders'])
    expect(page.the('tbody tr', 'personal:folders').textContent).toContain('read-only here')
    expect(page.text).not.toMatch(/null|undefined/)
    await page.click(page.link('say-why'))
    expect(window.location.pathname).toBe('/l/acme/presets/say-why')
    expect(page.the('h1', '').textContent).toBe('say-why')
    await page.fill('text', 'Because.')
    await page.press('Ctrl+Enter')
    await settled()
    expect(sent(page, '/run')).toEqual([{ params: { text: 'Because.' }, once: expect.any(String), saved_at }])
    expect(page.the('[aria-label=Result]', '').textContent).toContain('succeeded')
  })
  it('ask for the days of the one whose form it is', async () => {
    const days = { today: '2026-12-25', now: '2026-12-25', dates: [] }
    const page = await open('/l/acme/presets/say-why', { ...PRESETS, [`${own}/run`]: { ...asks, saved_at, dated: true }, [`POST ${own}/run/days`]: days })
    await settled()
    expect(page.of('/run/days', 'POST').map(({ body }) => body)).toEqual([{ params: expect.any(Object), saved_at }])
  })
  it('are not run when they were saved again since, and say so', async () => {
    const again = refused(409, 'PRESET_CHANGED', 'the preset `say-why` was saved again since then', 'Reload the page.')
    const page = await open('/l/acme/presets/say-why', { ...PRESETS, [`POST ${own}/run`]: again })
    await page.fill('text', 'Because.')
    await page.press('Ctrl+Enter')
    expect(page.the('.error', '').textContent).toContain('was saved again since then')
    expect(page.of('/started')).toEqual([])
  })
  it('send what was changed, and a cleared one as its default', async () => {
    const page = await open('/l/acme/presets/say-why', { ...PRESETS, [`${own}/run`]: whole })
    await page.fill('kind', '')
    await page.press('Ctrl+Enter')
    expect(sent(page, '/run').map(({ params }) => params)).toEqual([{ kind: null }])
  })
  it('of a dry run say so, and can be made a real run', async () => {
    const dry = { name: 'dry_run', kind: 'flag', asked: false, secret: false, required: false, default: null, help: 'Only say it.', choices: null }
    const field = { ...whole.fields[0], ...dry }
    const form = { ...whole, name: 'backup.restore', saved_at, dry_run: true, fields: [...whole.fields.filter(({ name }) => name !== 'dry_run'), field], values: { ...whole.values, dry_run: 'yes' } }
    const page = await open('/l/acme/presets/say-why', { ...PRESETS, [`${own}/run`]: form })
    expect(page.text).toContain('Kept as a dry run')
    expect(page.all('.run-form button').map(({ textContent }) => textContent)).not.toContain('Dry runAltW')
    page.answers[`${LEVEL}/started/S1`] = { ...STARTED, run_id: null }
    await page.press('Ctrl+Enter')
    expect(page.all('.note')).toEqual([]) // it restores nothing
    page.answers[`${LEVEL}/started/S1`] = REAL.ended.table
    await later(2100)
    await page.click(page.the('.param', 'dry_run').querySelector('input') as HTMLElement)
    expect(page.text).not.toContain('Kept as a dry run')
    page.answers[`${LEVEL}/started/S1`] = { ...STARTED, run_id: null }
    await page.press('Ctrl+Enter')
    expect(sent(page, '/run').map(({ params }) => params)).toEqual([{}, { dry_run: null }])
    expect(page.the('.note', '').textContent).toContain('Restoring acme')
  })
  it('with a value that is taken no longer show it, and what is wrong with it, before a run', async () => {
    const wrong = [{ field: 'kind', message: 'This is not one of its choices', hint: 'Pick one: folder, lake.' }]
    const fields = [...whole.fields].reverse() // `kind` is the last
    const form = { ...whole, saved_at, fields, values: { ...whole.values, under: 'raw', kind: 'attic' }, wrong }
    const page = await open('/l/acme/presets', { ...PRESETS, [`${own}/run`]: form })
    await page.click(page.link('say-why'))
    const kind = page.the('.param', '--kind').querySelector('select') as HTMLSelectElement
    expect(kind.selectedOptions[0]?.textContent).toBe('attic (taken no longer)')
    expect(page.the('.param .problem', '').textContent).toContain('Pick one: folder, lake.')
    expect(document.activeElement).toBe(kind)
    await page.press('Ctrl+Enter')
    expect(sent(page, '/run').map(({ params }) => params)).toEqual([{}]) // the server refuses it on its field
    await page.fill('kind', 'lake')
    expect(page.all('.param .problem')).toEqual([])
    expect([...kind.options].map(({ textContent }) => textContent)).not.toContain('attic (taken no longer)')
  })
  it('of personal are not run in a tenant, which is told how to: with Use here (`use.test.ts`)', async () => {
    const page = await open('/l/acme/presets/personal%3Afolders', { ...PRESETS, [`${LEVEL}/presets/personal%3Afolders`]: { ...REAL.preset, name: 'personal:folders' } })
    expect(page.of('/run')).toEqual([]) // it would only be refused
    expect(page.text).toContain('take a copy with Use here, and run that')
  })
  it('that can’t run now still show what they keep', async () => {
    const gone = refused(404, 'UNKNOWN_OPERATION', 'the operation is gone', 'See toft --help.')
    const page = await open('/l/acme/presets/say-why', { ...PRESETS, [`${own}/run`]: gone })
    expect(page.the('.error', '').textContent).toContain('See toft --help.')
    expect(page.the('section.card', 'Params').textContent).toContain('text')
  })
  it('say how to make the first', async () => {
    const page = await open('/l/acme/presets', { [`${LEVEL}/presets`]: { presets: [] } })
    expect(page.text).toContain('No presets in acme yet')
    expect(page.text).toContain('toft --tenant acme runs preset_save NAME OPERATION')
  })
})
