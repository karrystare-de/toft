// A text that is typed for something (`TextForm.vue`), as a task's page has it: nothing of it is
// lost, whatever becomes of the page, and it goes over no other text unseen.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { notice } from '../src/notices'
import type { Whole } from '../src/screens/tasks/tasks'
import { REAL, taskOf } from './answers'
import { type Answers, type Asked, close, focused, later, open, refused, type ShownPage, undoneBy } from './page'
import type { DraftServer } from './typing'

afterEach(close)
const task = { ...taskOf('waiting'), title: 'Call the bank', description: 'Ask Ana.' }
const AT = `/api/levels/acme/tasks/${task.id}`
const PLACE = `work.update:${task.id}`

/** The task, whose description is kept as the server keeps it. */
function kept() {
  const now: Whole = { ...task }
  const answers: Answers = {
    [AT]: () => ({ ...now }),
    [`POST ${AT}/update`]: ({ body }: Asked) => {
      const { description, was } = body as { description: string; was: string }
      if (was !== now.description) return refused(409, 'DESCRIPTION_CHANGED', 'it has another description by now', 'Read it again.')
      const before = now.description
      now.description = description.trim()
      return { ...REAL.tasks.renamed, ...undoneBy(() => { now.description = before; return {} }) }
    },
  }
  return { now, answers }
}
const show = ({ answers }: ReturnType<typeof kept>, drafts?: DraftServer) => open(`/l/acme/tasks/${task.id}`, answers, {}, drafts)
const field = (page: ShownPage) => page.the('textarea', 'Description') as HTMLTextAreaElement
const saves = (page: ShownPage) => page.of('/update', 'POST').map(({ body }) => ({ ...body as object, draft: undefined }))
const line = (page: ShownPage) => page.all('.draft-line').map((one) => one.textContent).join()
/** Type a text in the form, opened at `Edit`. */
async function write(page: ShownPage, text: string): Promise<void> {
  if (!page.all('textarea').length) await page.press('Alt+E')
  await page.fill('Description', text)
}

describe('a text that is typed', () => {
  it('is on the server two seconds after a letter, and there again after a reload', async () => {
    const its = kept()
    const page = await show(its)
    await write(page, 'Ask Ana twice')
    expect(page.text).toContain('It is being kept…')
    await later(2000)
    expect(page.drafts.row(PLACE)).toMatchObject({ texts: { description: 'Ask Ana twice' }, was: { description: 'Ask Ana.' } })
    expect(page.text).toContain('Kept as its draft')
    close() // the console and the browser may both be gone
    const again = await show(its, page.drafts)
    expect(line(again)).toMatch(/What you typed for the description of Call the bank is not saved: “Ask Ana twice” Kept as its draft.*“Edit” has it/)
    expect(again.text).toContain('Ask Ana.') // what is saved shows too
    await again.press('Alt+E')
    expect(field(again).value).toBe('Ask Ana twice')
    expect(line(again)).toBe('')
  })
  it('stays when its form is closed with Esc, and when its reader leaves at once', async () => {
    const page = await show(kept())
    await write(page, 'Half a')
    await page.press('Escape')
    expect(page.all('textarea')).toEqual([])
    expect(focused()).toContain('Edit')
    expect(line(page)).toContain('“Half a”')
    await write(page, 'Half a sentence')
    await page.click(page.the('.crumbs a', 'Tasks'))
    expect(page.drafts.texts(PLACE)).toEqual({ description: 'Half a sentence' }) // it did not wait
  })
  it('that the server does not have is on the page only, and the form says so', async () => {
    const page = await show(kept())
    await write(page, 'Ask Bo.')
    expect(page.text).toContain('Esc keeps what you typed')
    page.drafts.fail = 'down'
    await write(page, 'Ask Bo twice.')
    await later(2000)
    expect(page.text).toContain('Not kept. Esc closes this, and what you typed stays on this page.')
    expect(page.text).not.toContain('Esc keeps')
  })
  it('typed back to what is saved is none', async () => {
    const page = await show(kept())
    await write(page, 'Ask Ana. Twice')
    await later(2000)
    await write(page, 'Ask Ana.')
    expect(page.all('textarea')).toHaveLength(1)
    await page.press('Escape')
    expect(line(page)).toBe('')
    await later(2000)
    expect(page.drafts.texts(PLACE)).toBeNull()
  })
  it.each(['in the form', 'on the page'])('is thrown away at Discard, %s, and Undo has it again', async (where) => {
    const page = await show(kept())
    await write(page, 'Half a')
    await later(2000)
    if (where === 'on the page') await page.press('Escape')
    await page.click(page.button('Discard'))
    expect([page.all('textarea'), line(page), page.drafts.texts(PLACE)]).toEqual([[], '', null])
    expect(focused()).toContain('Edit')
    expect(notice.value?.text).toBe('Discarded what was typed for the description of Call the bank')
    await page.press('Alt+Z')
    expect(field(page).value).toBe('Half a')
    expect(page.drafts.texts(PLACE)).toEqual({ description: 'Half a' })
  })
  it('that holds a password is kept without its line, and the form says so', async () => {
    const page = await show(kept())
    await write(page, 'Ask Ana\npassword=x')
    await later(2000)
    expect(page.drafts.texts(PLACE)).toEqual({ description: 'Ask Ana' })
    expect(page.text).toContain('a line holds a password')
    expect(field(page).value).toBe('Ask Ana\npassword=x')
  })
  it('whose thing is gone is copied: on its page, and on any other once its reader left', async () => {
    const copied: string[] = []
    vi.stubGlobal('navigator', { clipboard: { writeText: (text: string) => { copied.push(text); return Promise.resolve() } } })
    const page = await show(kept())
    await write(page, 'Ask Ana twice')
    page.drafts.fail = 'ARTIFACT_NOT_FOUND' // a backup that is older than the task was restored
    page.answers[AT] = refused(404, 'TASK_NOT_FOUND', 'no task has that title or id', 'See: toft work list')
    await later(12_000)
    expect(page.text).toContain('This task is not here any more')
    await page.press('Alt+Y')
    expect(notice.value?.text).toBe('Copied what you typed for the description of Call the bank.')
    await page.click(page.link('See the tasks of'))
    await later(100)
    expect(page.text).toContain('What you typed for the description of Call the bank is on this page only.')
    await page.click(page.button('Copy it'))
    expect(copied).toEqual(['Ask Ana twice', 'Ask Ana twice'])
    await page.click(page.button('Let it go'))
    expect([page.text.includes('is on this page only'), page.all('.not-answered')]).toEqual([false, []])
    await page.press('Alt+Z')
    await later(100)
    expect(page.text).toContain('What you typed for the description of Call the bank is on this page only.')
    await page.click(page.button('Let it go'))
  })
  it('is not asked for where nothing can be typed', async () => {
    const theirs = { ...task, id: `personal:${task.id}`, level: 'personal', read_only: true }
    const page = await open(`/l/acme/tasks/${encodeURIComponent(theirs.id)}`, { [`/api/levels/acme/tasks/${encodeURIComponent(theirs.id)}`]: theirs })
    expect(page.text).toContain('read-only in acme')
    expect(page.asked.filter(({ path }) => path.includes('/drafts/'))).toEqual([])
  })
})

describe('a save of it', () => {
  it('drops the draft, and its Undo has it again', async () => {
    const its = kept()
    const page = await show(its)
    await write(page, 'Ask Ana twice')
    await later(2000)
    await page.press('Ctrl+Enter')
    expect(saves(page)).toEqual([{ description: 'Ask Ana twice', was: 'Ask Ana.' }])
    expect([page.all('textarea'), line(page), page.drafts.texts(PLACE)]).toEqual([[], '', null])
    expect(page.text).toContain('Ask Ana twice')
    await page.press('Alt+Z')
    expect(its.now.description).toBe('Ask Ana.')
    expect(page.drafts.row(PLACE)).toMatchObject({ texts: { description: 'Ask Ana twice' }, was: { description: 'Ask Ana.' } })
    expect(line(page)).toContain('“Ask Ana twice”')
  })
  it('says which draft it is of, so the console drops that also when the page is closed by then', async () => {
    const page = await show(kept())
    await write(page, 'Ask Ana twice')
    await page.press('Ctrl+Enter')
    expect(page.of('/update', 'POST')[0]?.body).toMatchObject({
      draft: { of: task.id, base: 0, number: 2, texts: { description: 'Ask Ana twice' }, was: { description: 'Ask Ana.' } },
    })
    await later(20_000)
    expect(page.drafts.asked).toEqual([]) // the page has no word to add
    expect(page.drafts.row(PLACE)).toMatchObject({ texts: null, number: 3 })
  })
  it('whose answer was lost is asked for, and the form closes when it was saved', async () => {
    const its = kept()
    const saved = its.answers[`POST ${AT}/update`] as (asked: Asked) => object
    const page = await show(its)
    page.answers[`POST ${AT}/update`] = (asked: Asked) => {
      page.drafts.after(asked, saved(asked)) // it is saved, and nobody hears of it
      return refused(503, 'CONSOLE_STOPPING', 'the console is stopping', 'Start it again.')
    }
    await write(page, 'Ask Ana twice')
    await page.press('Ctrl+Enter')
    await later(100)
    expect([page.all('textarea'), line(page), page.all('.error')]).toEqual([[], '', []])
    expect(notice.value?.text).toBe('The description was saved after all.')
  })
  it('that is refused says why at the form, which keeps the text', async () => {
    const its = kept()
    its.answers[`POST ${AT}/update`] = refused(409, 'LEVEL_BUSY', 'another process writes', 'Try again.')
    const page = await show(its)
    await write(page, 'Ask Ana twice')
    await page.press('Ctrl+Enter')
    expect(page.the('.text-form .error', '').textContent).toContain('another process writes')
    expect(field(page).value).toBe('Ask Ana twice')
    await later(2000)
    expect(page.drafts.texts(PLACE)).toEqual({ description: 'Ask Ana twice' })
  })
  it('goes over no text that was saved since it was begun, unless its reader says so', async () => {
    const its = kept()
    const page = await show(its)
    await write(page, 'Ask Ana twice')
    its.now.description = 'Ask Bo.' // and the page has not seen it yet
    await page.press('Ctrl+Enter')
    expect(its.now.description).toBe('Ask Bo.')
    expect(page.text).toContain('The description was changed since you began. It says now: Ask Bo.')
    await later(1000)
    await page.press('Ctrl+Enter')
    expect(saves(page)).toHaveLength(1) // it is not asked for what it would refuse
    expect(notice.value?.text).toBe('The description was changed since you began')
    await later(1000)
    await page.press('Alt+Y')
    expect(its.now.description).toBe('Ask Ana twice')
    await page.press('Alt+Z')
    expect(its.now.description).toBe('Ask Bo.')
  })
  it('leaves what is typed meanwhile, as an edit of what it saved', async () => {
    const its = kept()
    const save = its.answers[`POST ${AT}/update`] as (asked: Asked) => object
    let go = () => {}
    its.answers[`POST ${AT}/update`] = async (asked: Asked) => { await new Promise<void>((then) => { go = then }); return save(asked) }
    const page = await show(its)
    await write(page, 'Ask Ana twice')
    await page.press('Ctrl+Enter')
    await write(page, 'Ask Ana twice, or Bo')
    go()
    await later(2000)
    expect([its.now.description, field(page).value]).toEqual(['Ask Ana twice', 'Ask Ana twice, or Bo'])
    expect(page.drafts.row(PLACE)).toMatchObject({ texts: { description: 'Ask Ana twice, or Bo' }, was: { description: 'Ask Ana twice' } })
    expect(page.text).not.toContain('changed since you began')
  })
  it('of what is saved already says so', async () => {
    const page = await show(kept())
    await write(page, 'Ask Ana. ')
    await page.press('Ctrl+Enter')
    expect(saves(page)).toEqual([])
    expect(notice.value?.text).toBe('Nothing changed: the description says so already.')
    await later(2000)
    expect([page.all('textarea'), page.drafts.texts(PLACE)]).toEqual([[], null])
  })
})

describe('a text that was typed elsewhere', () => {
  it('shows here, and a text that it takes the place of can be had again', async () => {
    const page = await show(kept())
    await write(page, 'Mine')
    await later(2000)
    page.drafts.other({ description: 'Theirs' }, PLACE, { description: 'Ask Ana.' })
    await later(10_000)
    expect(field(page).value).toBe('Theirs')
    expect(notice.value?.text).toBe('Another text was typed elsewhere for the description of Call the bank, and shows now')
    expect(notice.value?.hint).toBe('Undo has back what was here, for as long as this shows.')
    await later(60_000) // no other press comes to it, so it waits for its reader
    await page.press('Alt+Z')
    expect(field(page).value).toBe('Mine')
  })
  it('at the same time is shown beside this one, and its reader says which goes on', async () => {
    const page = await show(kept())
    await write(page, 'Mine')
    page.drafts.other({ description: 'Theirs' }, PLACE, { description: 'Ask Ana.' })
    await later(2000)
    expect(page.the('.unkept', '').textContent).toMatch(/was typed on elsewhere too.*Theirs.*Go on with mine/s)
    expect([field(page).value, page.drafts.texts(PLACE)]).toEqual(['Mine', { description: 'Theirs' }])
    await page.click(page.button('Go on with mine'))
    expect(page.drafts.texts(PLACE)).toEqual({ description: 'Mine' })
    expect(page.all('.unkept')).toEqual([])
  })
  it('and saved there is no draft here any more', async () => {
    const its = kept()
    const page = await show(its)
    await write(page, 'Ask Bo.')
    await later(2000)
    await page.press('Escape')
    its.now.description = 'Ask Bo.' // by a page that was closed before it dropped the draft
    await later(12_000)
    expect([line(page), page.drafts.texts(PLACE)]).toEqual(['', null])
  })
})
