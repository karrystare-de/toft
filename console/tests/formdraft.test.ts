// What is typed in the form of a new task or an initiative (`CallBox.vue` with a draft): it is kept
// until the call ended well, and what the call refuses shows at its field.
import { afterEach, describe, expect, it } from 'vitest'
import { notice } from '../src/notices'
import type { Whole } from '../src/screens/initiatives/initiatives'
import type { Form } from '../src/screens/search/form'
import { initiativeOf, REAL } from './answers'
import { type Answers, type Asked, close, focused, later, open, refused, type ShownPage, undoneBy } from './page'
import type { DraftServer } from './typing'

afterEach(close)
const AT = '/api/levels/acme'
const ended = (operation: string, more: object = {}) => ({ operation, ended: true, run_id: 'R', status: 'success', errors: [], warnings: [], ...more })
const drawn = (page: ShownPage) => page.the('.draft-line', '').textContent
const value = (page: ShownPage, field: string) => (page.the(`dialog [aria-label="${field}"], dialog label`, field), page.all<HTMLInputElement>('dialog :is(input, textarea, select)').find((one) =>
  one.getAttribute('aria-label') === field || [...one.labels ?? []].some((label) => label.textContent?.trim().startsWith(field)))?.value)
const params = (page: ShownPage) => page.of('/start', 'POST').map(({ body }) => (body as { params: object }).params)

describe('a new task', () => {
  const NAME = 'work.create'
  const refusal = REAL.new_task.refused
  /** The tasks of a level, whose calls end as `said` says; `made`: it takes the form. */
  const answers = (said: object = refusal): Answers => ({
    [`${AT}/commands/${NAME}`]: REAL.new_task.form as Form,
    [`POST ${AT}/commands/${NAME}/start`]: { problems: [], asks: [], started: 'S' },
    [`${AT}/started/S`]: said,
  })
  const made = (back = () => ({})) => ended(NAME, { report: { ...REAL.tasks.renamed, title: 'Call the bank', due: null }, ...undoneBy(back) })
  const show = (said?: object, drafts?: DraftServer) => open('/l/acme/tasks', answers(said), {}, drafts)
  async function type(page: ShownPage, title = 'Call the bank', due = 'fryday'): Promise<void> {
    if (!page.all('dialog').length) await page.press('Alt+N')
    await page.fill('title', title)
    if (due) await page.fill('due', due)
  }

  it('is a draft two seconds after a letter, and the page says so after a reload', async () => {
    const page = await show()
    await type(page)
    await later(2000)
    expect(page.drafts.row(NAME)).toMatchObject({ texts: { title: 'Call the bank', due: 'fryday' } })
    expect(page.the('dialog', '').textContent).toContain('Kept as its draft')
    close()
    const again = await show(undefined, page.drafts)
    expect(drawn(again)).toMatch(/What you typed for a new task is not saved: “Call the bank” Kept as its draft.*“New task” has it/)
    await again.press('Alt+N')
    expect([value(again, 'title'), value(again, 'due')]).toEqual(['Call the bank', 'fryday'])
    expect(again.the('dialog', '').textContent).toContain('Filled in as you left it.')
    expect(again.all('dialog button').map((one) => one.textContent).join()).not.toMatch(/Start over|Empty the form/) // Discard has an Undo
  })
  it('stays when its form is closed with Esc, or its reader leaves', async () => {
    const page = await show()
    await type(page, 'Call')
    await page.press('Escape')
    expect(page.all('dialog')).toEqual([])
    expect(drawn(page)).toContain('“Call”')
    await type(page, 'Call the bank', '')
    await page.press('Escape')
    await page.click(page.the('nav a', 'Initiatives'))
    await later(100)
    expect(page.drafts.texts(NAME)).toEqual({ title: 'Call the bank', due: 'fryday' })
  })
  it('with a day that is none shows that at its field, with the title and the text still there', async () => {
    const page = await show()
    await type(page)
    await page.press('Alt+O') // the options have the description
    await page.fill('description', 'Ask Ana.')
    await page.press('Ctrl+Enter')
    await later(1000)
    const wrong = page.the('dialog .param.wrong', '')
    expect(wrong.textContent).toContain('due')
    expect(wrong.textContent).toContain('is no day')
    expect(page.all('dialog .param.wrong')).toHaveLength(1)
    expect(page.all('dialog .error')).toEqual([]) // it is said once
    expect(document.activeElement).toBe(wrong.querySelector('input'))
    expect(['title', 'due', 'description'].map((field) => value(page, field))).toEqual(['Call the bank', 'fryday', 'Ask Ana.'])
    await page.fill('due', 'fri')
    expect(page.all('dialog .param.wrong')).toEqual([])
    await later(2000)
    expect(page.drafts.texts(NAME)).toMatchObject({ title: 'Call the bank' })
  })
  it('that was refused is a draft as before: the form says so, keeps what is typed on, and shows what is typed elsewhere', async () => {
    const page = await show()
    await type(page)
    await page.press('Ctrl+Enter')
    await later(1000)
    expect(page.the('dialog', '').textContent).toContain('Kept as its draft')
    page.drafts.other({ title: 'Theirs' }, NAME)
    await later(10_000)
    expect(value(page, 'title')).toBe('Theirs')
    await page.fill('title', 'Mine')
    await later(2000)
    expect(page.drafts.texts(NAME)).toEqual({ title: 'Mine' })
  })
  it('that was made has no draft any more, and its Undo has it again', async () => {
    const page = await show(made())
    await type(page, 'Call the bank', '')
    await later(2000)
    await page.press('Ctrl+Enter')
    await later(1000)
    expect(params(page)).toEqual([{ title: 'Call the bank' }])
    expect([page.all('dialog'), page.all('.draft-line'), page.drafts.texts(NAME)]).toEqual([[], [], null])
    expect(notice.value?.text).toContain('Call the bank')
    await page.press('Alt+Z')
    await later(100)
    expect(page.drafts.texts(NAME)).toEqual({ title: 'Call the bank' })
    expect(drawn(page)).toContain('“Call the bank”')
  })
  it('that was made while another is typed says before its Undo that its text would be kept nowhere, and the next press does it', async () => {
    let gone = 0
    const said = made(() => { gone += 1; return {} })
    const page = await show(said)
    page.answers[`${AT}/changes`] = () => ({ changes: gone ? [] : (said as unknown as ReturnType<typeof undoneBy>).runs_made.map((run) => ({ ...run, about: 'Call the bank' })) })
    await type(page, 'Call the bank', '')
    await page.press('Ctrl+Enter')
    await later(1000)
    await type(page, 'Another', '')
    await later(2000)
    await page.press('Escape')
    await page.press('Ctrl+Z', document.body)
    await later(100)
    expect(notice.value?.text).toContain('Not undone: Added “Call the bank”')
    expect(notice.value?.hint).toMatch(/Something else is typed for a new task by now.*would be kept nowhere\. Copy it first.*Ctrl\+Z again undoes it all the same\./)
    expect([gone, page.drafts.texts(NAME)]).toEqual([0, { title: 'Another' }])
    await page.press('Ctrl+Z', document.body)
    await later(100)
    expect(notice.value?.text).toBe('Undone: Added “Call the bank” (work.create).')
    expect([gone, page.drafts.texts(NAME)]).toEqual([1, { title: 'Another' }])
  })
  it('says to the console which draft its call saves: nothing is left when the page closes at once', async () => {
    const page = await show(made())
    await type(page, 'Call the bank', '')
    await page.press('Ctrl+Enter')
    const [{ body }] = page.of('/start', 'POST') as [Asked]
    expect((body as { draft: object }).draft).toMatchObject({ of: '', base: 0, number: 2, texts: { title: 'Call the bank' }, was: { title: '' } })
    await later(20_000)
    expect(page.drafts.asked).toEqual([])
    expect(page.drafts.row(NAME)).toMatchObject({ texts: null, number: 3 })
  })
  it('that nobody says the end of is asked for: it is no draft when it was made', async () => {
    let is = 'gone'
    const page = await open('/l/acme/tasks', {
      ...answers(), [`${AT}/started/S`]: () => (is === 'gone' ? refused(404, 'STARTED_NOT_FOUND', 'the console was started again', 'Look at Runs and jobs.') : {}),
    })
    page.drafts.fail = 'LEVEL_BUSY'
    await type(page, 'Call the bank', '')
    await page.press('Ctrl+Enter')
    await later(500)
    expect(page.all('dialog')).toHaveLength(1)
    page.drafts.fail = null
    page.drafts.saved(NAME, (page.of('/start', 'POST')[0]?.body as { draft: object }).draft)
    is = ''
    await later(2500)
    expect([page.all('dialog'), page.all('.draft-line'), page.drafts.texts(NAME)]).toEqual([[], [], null])
    expect(notice.value?.text).toBe('work.create ended well after all.')
  })
  it('that nobody says the end of stays a draft when it was not made', async () => {
    const page = await open('/l/acme/tasks', {
      ...answers(), [`${AT}/started/S`]: refused(404, 'STARTED_NOT_FOUND', 'the console was started again', 'Look at Runs and jobs.'),
    })
    await type(page, 'Call the bank', '')
    await page.press('Ctrl+Enter')
    await later(2500)
    expect(value(page, 'title')).toBe('Call the bank')
    expect(page.drafts.texts(NAME)).toEqual({ title: 'Call the bank' })
  })
  it.each(['in the form', 'on the page'])('is thrown away at Discard, %s, and Undo has it again', async (where) => {
    const page = await show()
    await type(page)
    await later(2000)
    if (where === 'on the page') await page.press('Escape')
    if (where === 'in the form') await page.press('Alt+L')
    else await page.click(page.button('Discard'))
    expect([page.all('dialog'), page.all('.draft-line'), page.drafts.texts(NAME)]).toEqual([[], [], null])
    expect(focused()).toContain('New task')
    await page.press('Alt+Z')
    expect(page.drafts.texts(NAME)).toEqual({ title: 'Call the bank', due: 'fryday' })
    await page.press('Alt+N')
    expect(value(page, 'due')).toBe('fryday')
  })
  it('keeps what is typed while it is made', async () => {
    let end = refusal as object
    const page = await open('/l/acme/tasks', { ...answers(), [`${AT}/started/S`]: () => end })
    end = { ...refusal, ended: false, errors: [], status: 'running' }
    await type(page, 'Call the bank', '')
    await page.press('Ctrl+Enter')
    await type(page, 'Call the bank, and the tax office', '')
    end = made()
    await later(3000)
    expect(page.drafts.texts(NAME)).toEqual({ title: 'Call the bank, and the tax office' })
    expect(value(page, 'title')).toBe('Call the bank, and the tax office') // the next one, in the form still
    await page.press('Escape')
    expect(drawn(page)).toContain('and the tax office')
  })
  it('that was typed on elsewhere shows as it is there, and of two its reader chooses', async () => {
    const page = await show()
    await type(page, 'Mine', '')
    await later(2000)
    page.drafts.other({ title: 'Theirs' }, NAME)
    await later(10_000)
    expect(value(page, 'title')).toBe('Theirs')
    await page.fill('title', 'Mine again')
    page.drafts.other({ title: 'Theirs again' }, NAME)
    await later(2000)
    expect(page.the('dialog .unkept', '').textContent).toMatch(/Theirs again/)
    expect(value(page, 'title')).toBe('Mine again')
    await page.press('Alt+N')
    expect([value(page, 'title'), page.all('.unkept')]).toEqual(['Theirs again', []])
  })
  it('typed back to nothing is no draft', async () => {
    const page = await show()
    await type(page, 'Call', '')
    await later(2000)
    await page.fill('title', '')
    await later(2000)
    expect(page.drafts.texts(NAME)).toBeNull()
    await page.press('Escape')
    expect(page.all('.draft-line')).toEqual([])
  })
})

describe('an initiative', () => {
  const one = initiativeOf('moving')
  const NAME = 'work.initiative_update'
  const PLACE = `${NAME}:${one.id}`
  function kept(said: object = ended(NAME, { report: { name: one.name, changed: true }, ...undoneBy() })) {
    const its = { now: one as Whole }
    const answers: Answers = {
      [`${AT}/initiatives/${one.id}`]: () => its.now,
      [`${AT}/commands/${NAME}`]: REAL.initiatives.form.update as Form,
      [`POST ${AT}/commands/${NAME}/start`]: { problems: [], asks: [], started: 'S' },
      [`${AT}/started/S`]: said,
    }
    return { its, answers }
  }
  const show = ({ answers }: ReturnType<typeof kept>, drafts?: DraftServer) => open(`/l/acme/initiatives/${one.id}`, answers, {}, drafts)

  it('has the goal that is typed as its draft, with the one it began from', async () => {
    const its = kept()
    const page = await show(its)
    await page.press('Alt+E')
    await page.fill('goal', 'Another goal')
    await later(2000)
    expect(page.drafts.row(PLACE)).toMatchObject({ texts: { goal: 'Another goal' }, was: { goal: one.goal } })
    close()
    const again = await show(its, page.drafts)
    expect(drawn(again)).toContain('“Another goal”')
    await again.press('Alt+E')
    expect([value(again, 'goal'), value(again, 'name')]).toEqual(['Another goal', one.name])
    await later(600) // no yes for what was not read
    await again.press('Ctrl+Enter')
    await later(1000)
    expect(params(again)).toEqual([{ initiative: one.id, goal: 'Another goal', was: one.goal }])
    expect(again.drafts.texts(PLACE)).toBeNull()
  })
  it('is typed on while it is saved, and stays for that: the rest is over what was saved', async () => {
    let start = 0
    const its = kept()
    its.answers[`POST ${AT}/commands/${NAME}/start`] = async ({ body }: Asked) => {
      its.its.now = { ...one, ...(body as { params: object }).params }
      await new Promise((ok) => setTimeout(ok, 500))
      return { problems: [], asks: [], started: `S${start += 1}` }
    }
    for (const id of ['S1', 'S2']) its.answers[`${AT}/started/${id}`] = its.answers[`${AT}/started/S`] as object
    const page = await show(its)
    await page.press('Alt+E')
    await page.fill('goal', 'Another goal')
    await page.press('Ctrl+Enter')
    await page.fill('goal', 'Another goal, and why')
    await later(3000)
    expect([page.all('dialog').length, value(page, 'goal')]).toEqual([1, 'Another goal, and why'])
    expect(page.the('dialog', '').textContent).not.toContain('was changed since')
    await later(2000)
    expect(page.drafts.row(PLACE)).toMatchObject({ texts: { goal: 'Another goal, and why' }, was: { goal: 'Another goal' } })
    await page.press('Ctrl+Enter')
    await later(3000)
    expect(params(page)).toEqual([{ initiative: one.id, goal: 'Another goal', was: one.goal }, { initiative: one.id, goal: 'Another goal, and why', was: 'Another goal' }])
    expect([page.all('dialog').length, page.drafts.texts(PLACE)]).toEqual([0, null])
  })
  it('whose goal was changed meanwhile says so, and goes on over it only when asked', async () => {
    const its = kept()
    const page = await show(its)
    await page.press('Alt+E')
    await page.fill('goal', 'Mine')
    its.its.now = { ...one, goal: 'Theirs' }
    await later(11_000)
    expect(page.the('dialog', '').textContent).toContain('The goal was changed since you began. It says now: Theirs')
    await page.click(page.button('Go on with mine'))
    expect(page.the('dialog', '').textContent).not.toContain('changed since you began')
    expect(value(page, 'goal')).toBe('Mine')
    await page.press('Ctrl+Enter')
    await later(1000)
    expect(params(page)).toEqual([{ initiative: one.id, goal: 'Mine', was: 'Theirs' }])
  })
  it('that is not there yet has a draft too', async () => {
    const page = await open('/l/acme/initiatives', { [`${AT}/commands/work.initiative_create`]: REAL.initiatives.form.create as Form })
    await page.press('Alt+N')
    await page.fill('name', 'Audit')
    await page.fill('goal', 'Every report has an owner')
    await page.press('Escape')
    await later(2000)
    expect(page.drafts.texts('work.initiative_create')).toEqual({ name: 'Audit', goal: 'Every report has an owner' })
    expect(drawn(page)).toContain('What you typed for a new initiative is not saved: “Audit” Kept')
  })
})

it('a form without a draft asks nothing of one', async () => {
  const page = await open('/l/acme/storage/scopes', { [`${AT}/commands/storage.create`]: ({ path }: Asked) => ({ ...REAL.new_task.form, name: path }) })
  expect(page.draftsAsked).toEqual([])
})
