// Forms that are much alike, and one component that is opened in two ways: what is typed in one is never in
// the other, and no sentence says of what was typed before that it is the run's or the file's own.
// `pressed.test.ts` holds every small form of the console to the same, by what its reader reads on it.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp } from 'vue'
import type { Pipeline } from '../src/screens/pipelines/shapes'
import RunForm from '../src/screens/search/RunForm.vue'
import { unsavedNow } from '../src/unsaved'
import { SAMPLES } from './addresses'
import { formOf, madeOf, REAL } from './answers'
import { type Answers, goTo, later, open, refused, settled, type ShownPage } from './page'
import { leave } from './states'

afterEach(leave)
const LEVEL = '/api/levels/acme'
const box = (page: ShownPage) => (page.all('dialog')[0]?.textContent ?? '').replace(/\s+/g, ' ')
const until = (is: () => unknown) => vi.waitFor(async () => { await settled(); if (!is()) throw new Error('not yet') }, { timeout: 5000 })

describe('a run made again, as it was and with a value changed', () => {
  const run = REAL.run.succeeded
  const RERUN = `${LEVEL}/runs/01/rerun`
  const made = madeOf('asks')
  const [name = ''] = made.fields.filter(({ kind, name: one }) => kind === 'text' && !made.again.some(({ field }) => field === one)).map(({ name: one }) => one)
  const value = (page: ShownPage) => page.the('dialog .param', name).querySelector<HTMLInputElement>('input')?.value
  const show = (more: Answers = {}) => open('/l/acme/runs/01', { [`${LEVEL}/runs/01`]: { ...run, run_id: '01' }, [RERUN]: made, ...more })
  async function opens(page: ShownPage, button: string): Promise<void> {
    await later(1000) // two quick presses are one
    await page.click(page.button(button))
    await until(() => page.all('dialog .param').length)
  }
  const again = (page: ShownPage) => opens(page, 'Re-run')
  const change = (page: ShownPage) => opens(page, 'Change and run again')

  it('are two forms: neither has what was typed in the other', async () => {
    const page = await show()
    await change(page)
    await page.fill(name, 'changed')
    await page.press('Escape')
    await again(page)
    expect([value(page), box(page).includes('Filled in as you left it')]).toEqual([made.values[name], false])
    expect(box(page)).toContain('The saved params are filled in.')
    await page.fill(name, 'as it was')
    await page.press('Escape')
    await change(page)
    expect(value(page)).toBe('changed')
    await page.press('Escape')
    await again(page)
    expect(value(page)).toBe('as it was')
  })
  it('says of what was typed before that it is that, and of the run only what it has', async () => {
    const page = await show()
    await change(page)
    expect(box(page)).toContain('What it ran with is filled in')
    await page.fill(name, 'changed')
    await page.press('Escape')
    await change(page)
    expect(box(page)).not.toContain('What it ran with is filled in')
    expect(box(page).match(/you typed here before|as you left it/g)).toHaveLength(1) // it is said once
    expect(box(page)).toContain('What it ran with is not filled in here: Start over has that.')
    await page.click(page.the('dialog button', 'Start over'))
    expect(value(page)).toBe(made.values[name])
    expect(box(page)).toContain('What it ran with is filled in')
    await page.press('Escape')
    await again(page)
    await page.fill(name, 'as it was')
    await page.press('Escape')
    await again(page)
    expect(box(page)).not.toContain('The saved params are filled in')
  })
  it('marks what the operation no longer takes, but not a value that was put right and left', async () => {
    const [one = '', two = ''] = made.fields.map((field) => field.name)
    const problems = [one, two].map((field) => ({ field, message: `${field} is another thing now`, hint: null }))
    const page = await show({ [RERUN]: { ...made, again: [] }, [`POST ${RERUN}`]: { problems, asks: [], started: null } })
    await again(page)
    await until(() => box(page).includes(`${two} is another thing now`))
    expect(box(page)).toContain('put right what is marked')
    await page.fill(one, 'put right')
    await page.press('Escape')
    await again(page)
    await until(() => box(page).includes(`${two} is another thing now`))
    expect(box(page)).not.toContain(`${one} is another thing now`)
  })
})

describe('two forms of one operation', () => {
  it('a dialog has none of what was typed for a call that goes with something else', () => {
    /** What the form of a call says first, once `types` is typed there. */
    const says = (sent: Record<string, string>, types?: string) => {
      const at = document.body.appendChild(document.createElement('div'))
      const form = createApp(RunForm, { level: 'acme', form: formOf('storage.create'), at: ['commands', 'storage.create', 'start'], inBox: true, sent })
      form.mount(at)
      const first = at.querySelector('input[type=text]') as HTMLInputElement
      const { value } = first
      if (types) {
        first.value = types
        first.dispatchEvent(new Event('input'))
      }
      form.unmount()
      at.remove()
      return value
    }
    expect([says({ kind: 'lake' }, 'sales'), says({ kind: 'plain' }), says({ kind: 'lake' })]).toEqual(['', '', 'sales'])
  })
  it('New scope and New project have each its own', async () => {
    const page = await open('/l/acme/storage', { ...SAMPLES.storage?.answers, ...SAMPLES.projects?.answers, [`${LEVEL}/commands/storage.create`]: { ...formOf('storage.create'), dry_run: false }, [`${LEVEL}/projects/form`]: REAL.projects.form })
    await page.press('Alt+N')
    await until(() => page.all('dialog .param').length)
    await page.fill('scope', 'orders')
    await page.press('Escape')
    await goTo('/l/acme/projects')
    await page.press('Alt+N')
    await until(() => page.all('dialog .param').length)
    const inBox = () => page.all<HTMLInputElement>('dialog input[type=text]').map((input) => input.value).join('')
    expect(inBox()).not.toContain('orders')
    await page.press('Escape')
    await goTo('/l/acme/storage')
    await page.press('Alt+N')
    await until(() => page.all('dialog .param').length)
    expect(inBox()).toBe('orders')
  })
  it('a pipeline’s run that was refused after it was left is in no other pipeline’s form', async () => {
    const { by_region: ONE } = REAL.pipelines.one
    const TWO: Pipeline = { ...ONE, name: 'by_shop', id: 'ANOTHER' }
    const pathOf = (each: Pipeline) => `${LEVEL}/pipelines/pipeline/${each.name}`
    const page = await open(`/l/acme/pipelines/${ONE.name}`, {
      ...Object.fromEntries([ONE, TWO].flatMap((each) => [[pathOf(each), each], [`${pathOf(each)}/runs`, { ...REAL.pipelines.runs.by_region, runs: [] }], [`${pathOf(each)}/revisions`, REAL.pipelines.revisions], [`${pathOf(each)}/sql`, REAL.pipelines.sql]])),
      [`POST ${LEVEL}/commands/pipeline.run/start/days`]: { today: '2026-12-22', now: '2026-12-22', dates: [] },
      [`POST ${LEVEL}/commands/pipeline.run/start`]: async () => {
        await new Promise((ok) => setTimeout(ok, 1000))
        return refused(503, 'LEVEL_BUSY', 'the level is busy', 'Try again.')
      },
    })
    const variable = ONE.variables[0]?.name ?? ''
    const typed = () => page.the('dialog .param', variable).querySelector<HTMLInputElement>('input')?.value
    await page.press('Alt+R')
    await until(() => page.all('dialog .param').length)
    await page.fill(variable, '77')
    await page.fill('since', '2026-12-01')
    await page.press('Ctrl+Enter')
    await later(300)
    await page.press('Escape')
    await goTo(`/l/acme/pipelines/${TWO.name}`)
    await page.press('Alt+R')
    await until(() => page.all('dialog .param').length)
    await later(3000)
    expect([typed(), box(page).includes('LEVEL_BUSY')]).toEqual(['', false])
    await page.press('Escape')
    await goTo(`/l/acme/pipelines/${ONE.name}`)
    await page.press('Alt+R')
    await until(() => page.all('dialog .param').length)
    expect(typed()).toBe('77')
  })
})

describe('another title, and the one that something comes back under', () => {
  it('of a document are two', async () => {
    const { trashed } = REAL.documents
    let now: object = { ...trashed, status: 'active', read_only: false, restore_by: null }
    const page = await open(`/l/acme/documents/${trashed.id}`, { ...SAMPLES['documents/:id']?.answers, [`${LEVEL}/documents/${trashed.id}`]: () => now, [`${LEVEL}/documents/${trashed.id}/versions`]: REAL.documents.versions })
    await page.click(page.button('Rename'))
    await page.fill('Its title', 'Half a na')
    await page.press('Escape')
    now = trashed
    await goTo('/l/acme/runs')
    await goTo(`/l/acme/documents/${trashed.id}`)
    await page.click(page.button('Restore under another title'))
    expect([(page.the('input', 'Another title for it') as HTMLInputElement).value, page.text.includes('Filled in as you left it')]).toEqual([trashed.title, false])
  })
  it('of a file in the library are two', async () => {
    const { page: files, plan } = REAL.library
    const AT = `${LEVEL}/library`
    let now: object = { ...files.trashed, status: 'active', restore_by: null }
    const page = await open(`/l/acme/library/${files.trashed.id}`, {
      ...SAMPLES['library/:id']?.answers, [`${AT}/${files.trashed.id}`]: () => now, [`POST ${AT}/plan`]: { ...plan, files: [{ ...plan.files[0], free: 'free.csv' }] },
      [`POST ${AT}/${files.trashed.id}/restore`]: refused(400, 'LIBRARY_FILE_EXISTS', 'another library file has that title', 'Name another.'),
    })
    await page.click(page.button('Rename'))
    await page.fill('Title', 'Half a na')
    await page.press('Escape')
    now = files.trashed
    await goTo('/l/acme/runs')
    await goTo(`/l/acme/library/${files.trashed.id}`)
    await page.press('Alt+W')
    expect([(page.the('input', 'Title') as HTMLInputElement).value, page.text.includes('Filled in as you left it')]).toEqual([files.trashed.title, false])
  })
  it('a view of Artifacts and one of Knowledge are two', async () => {
    const page = await open('/l/acme/artifacts?type=query', { ...SAMPLES.artifacts?.answers, ...SAMPLES.knowledge?.answers })
    await page.click(page.button('Save current view'))
    await page.fill('The view’s name', 'queries of mine')
    await page.press('Escape')
    await goTo('/l/acme/knowledge?kind=decision')
    await page.click(page.button('Save current view'))
    expect((page.the('input', 'The view’s name') as HTMLInputElement).value).toBe('')
    expect(unsavedNow.size).toBeGreaterThan(0)
  })
})
