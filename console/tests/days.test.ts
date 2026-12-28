// Which day each date word of a call is, above the button that runs it (ticket 128). The server works
// them out; what stands there is what the call has, also when the page is open over midnight.
import { afterEach, describe, expect, it } from 'vitest'
import { formOf, REAL } from './answers'
import { type Answers, type Asked, close, later, open, refused } from './page'

afterEach(close)
const LEVEL = '/api/levels/acme'
const FORM = `${LEVEL}/commands/pipeline.run`
const START = `POST ${FORM}/start`
const BEGUN = { problems: [], asks: [], started: 'S1' }
const NONE = { today: '2026-12-25', now: '2026-12-25', dates: [] }
/** What the server says of `@yesterday` on the `on`th of December, on the `now`th. */
const on = (day: number, now = day) => ({ today: `2026-12-${day}`, now: `2026-12-${now}`, dates: [{ name: 'day', word: '@yesterday', day: `2026-12-${day - 1}` }] })
/** The days as they are said once a word is typed. */
const once = (typed: () => object) => ({ body }: Asked) => (JSON.stringify(body).includes('@yesterday') ? typed() : NONE)
const show = (days: Answers[string], more: Answers = {}) => open('/l/acme/commands/pipeline.run', {
  [FORM]: { ...formOf('storage.create'), name: 'pipeline.run', dated: true, dry_run: true, fields: [{ ...formOf('storage.create').fields[0], name: 'scope' }] },
  [START]: BEGUN, [`${START}/days`]: days, [`${LEVEL}/started/S1`]: REAL.ended.table, ...more,
})
type Page = Awaited<ReturnType<typeof open>>
const said = (page: Page) => page.the('.days-said', '').textContent?.trim()
const starts = (page: Page) => page.of('/start', 'POST').map(({ body }) => body as { params: object; days?: object; once: string })
const asked = (page: Page) => page.of('/start/days', 'POST')
const run = (page: Page) => page.button('RunCtrlEnter')
/** Over the wait until a word is asked about once it is typed. */
const typed = () => later(300)

let hidden = false
Object.defineProperty(document, 'hidden', { configurable: true, get: () => hidden })
afterEach(() => { hidden = false })
/** A server that starts a call with the days that are so, and gives them in place of a start else. */
const strict = (day: () => object) => ({ body }: Asked) =>
  (JSON.stringify((body as { days?: object }).days) === JSON.stringify(day()) ? BEGUN : { problems: [], asks: [], started: null, days: day() })

describe('the days above Run', () => {
  it('say what each word is, and go with the start', async () => {
    const page = await show(once(() => on(25)))
    expect(said(page)).toBe('')
    await page.fill('scope', '@yesterday')
    await typed()
    expect(said(page)).toBe('@yesterday is 24 Dec.')
    expect(asked(page).at(-1)?.body).toEqual({ params: { scope: '@yesterday' } })
    await page.click(run(page))
    expect(starts(page).map(({ days, params }) => ({ days, params }))).toEqual([{ days: on(25), params: { scope: '@yesterday' } }])
  })
  it('do not show while they are of what was typed before', async () => {
    const page = await show(({ body }) => (JSON.stringify(body).includes('@yesterday') ? on(25) : { ...on(25), dates: [{ name: 'day', word: '@month', day: '2026-12-01' }] }))
    await page.fill('scope', '@yesterday')
    await typed()
    const shows = () => page.all('.days-said p:not(.is-old)').map((line) => line.textContent?.trim())
    expect(shows()).toEqual(['@yesterday is 24 Dec.'])
    await page.fill('scope', '@month')
    expect(shows()).toEqual([])
    await typed()
    expect(shows()).toEqual(['@month is 1 Dec.'])
  })
  it('are the new ones a while after midnight, though nobody touched the page', async () => {
    let day = 25
    const page = await show(once(() => on(day)))
    await page.fill('scope', '@yesterday')
    await typed()
    day = 26
    await later(31_000)
    expect(said(page)).toBe('@yesterday is 25 Dec.')
    await page.click(run(page))
    expect(starts(page).at(-1)?.days).toEqual(on(26))
  })
  it('are asked for once more by the server: at a press that comes before the page knew, nothing starts', async () => {
    let day = 25
    const page = await show(once(() => on(day)), { [START]: strict(() => on(day)) })
    await page.fill('scope', '@yesterday')
    await typed()
    day = 26
    await page.click(run(page))
    expect(said(page)).toBe('@yesterday is 25 Dec.')
    expect(page.the('[role=alert]', 'Nothing was started').textContent).toContain('The days above are new: read them, then press Run again.')
    expect(page.of('/started/S1')).toEqual([])
    await page.click(run(page)) // the second click of two: nobody has read them yet
    expect(starts(page)).toHaveLength(1)
    await later(800)
    await page.click(run(page))
    expect(starts(page).at(-1)?.days).toEqual(on(26))
    expect(page.text).not.toContain('Nothing was started')
    expect(page.of('/started/S1')).not.toEqual([])
  })
  it('are said to be new until something else is typed', async () => {
    let day = 25
    const page = await show(once(() => on(day)), { [START]: strict(() => on(day)) })
    await page.fill('scope', '@yesterday')
    await typed()
    day = 26
    await page.click(run(page))
    expect(page.text).toContain('Nothing was started')
    await page.fill('scope', 'x@yesterday')
    expect(page.text).not.toContain('Nothing was started')
  })
  it('are asked for once more as the page is shown again, which may be on another day', async () => {
    let day = 25
    const page = await show(once(() => on(day)))
    await page.fill('scope', '@yesterday')
    await typed()
    hidden = true
    day = 26
    await later(65_000)
    expect(said(page)).toBe('@yesterday is 24 Dec.') // nobody looks
    hidden = false
    document.dispatchEvent(new Event('visibilitychange'))
    await typed()
    expect(said(page)).toBe('@yesterday is 25 Dec.')
  })
  it('are asked for at once when the page is shown again before it was time', async () => {
    let day = 25
    const page = await show(once(() => on(day)))
    await page.fill('scope', '@yesterday')
    await typed()
    day = 26
    document.dispatchEvent(new Event('visibilitychange'))
    await typed()
    expect(said(page)).toBe('@yesterday is 25 Dec.')
  })
  it('make another call of a press on another day, also when the answer to the one before got lost', async () => {
    let day = 25
    const page = await show(once(() => on(day)), { [START]: refused(500, 'NO_ANSWER', 'It got lost.', '') })
    await page.fill('scope', '@yesterday')
    await typed()
    await page.click(run(page))
    await page.click(run(page)) // the same call, asked for again: it starts nothing twice
    day = 26
    await later(31_000)
    await page.click(run(page))
    const [first, second, third] = starts(page).map((sent) => sent.once)
    expect([second === first, third === first]).toEqual([true, false])
  })
  it('are asked for first at a press that follows the last letter at once', async () => {
    const page = await show(once(() => on(25)))
    await page.fill('scope', '@yesterday')
    await page.press('Ctrl+Enter')
    expect(starts(page).map(({ days }) => days)).toEqual([on(25)])
    expect(said(page)).toBe('@yesterday is 24 Dec.')
  })
  it('are of a dry run the same', async () => {
    const page = await show(once(() => on(25)))
    await page.fill('scope', '@yesterday')
    await typed()
    const before = asked(page).length
    await page.press('Ctrl+Shift+Enter')
    if (!starts(page).length) await page.click(page.button('Dry run'))
    expect(starts(page)[0]).toMatchObject({ days: on(25), params: { dry_run: true } })
    expect(asked(page)).toHaveLength(before)
  })
  it('say from which day they are counted, when it is another than this one', async () => {
    const page = await show(once(() => on(20, 25)))
    await page.fill('scope', '@yesterday')
    await typed()
    expect(said(page)).toBe('@yesterday is 19 Dec. Counted from 20 Dec, the today that this call is given; it is 25 Dec now.')
  })
  it('are each said once, with the year of another one', async () => {
    const dates = [['a', '@today', '2026-01-02'], ['b', '@last-month', '2025-12-01'], ['c', '@today', '2026-01-02'], ['s2', '{date}', '2026-01-02']]
    const page = await show({ today: '2026-01-02', now: '2026-01-02', dates: dates.map(([name, word, day]) => ({ name, word, day })) })
    expect(said(page)).toBe('@today is 2 Jan, @last-month is 1 Dec 2025, {date} is 2 Jan.')
  })
  it('that can not be read are said to be so, and a press starts nothing with a day that nobody saw', async () => {
    let busy = true
    const page = await show((asked: Asked) => (busy ? refused(500, 'LEVEL_BUSY', 'the level is busy', 'Try again.') : once(() => on(25))(asked)), { [START]: strict(() => on(25)) })
    await page.fill('scope', '@yesterday')
    await typed()
    expect(said(page)).toBe('The days of its date words can’t be read now: the level is busy. Try again. It starts once they stand here.')
    expect(page.all('.not-answered .error')).toEqual([]) // said once, where the reader is
    await page.press('Ctrl+Enter')
    expect(starts(page).map(({ days }) => days)).toEqual([undefined])
    expect(page.of('/started/S1')).toEqual([])
    expect(said(page)).toBe('@yesterday is 24 Dec.')
    expect(page.the('[role=alert]', 'Nothing was started').textContent).toContain('The days above are new: read them, then press Run again.')
    busy = false
    await later(800)
    await page.press('Ctrl+Enter')
    expect(starts(page).at(-1)?.days).toEqual(on(25))
    expect(page.of('/started/S1')).not.toEqual([])
  })
  it('are asked for again a while after they could not be read', async () => {
    let busy = true
    const page = await show((asked: Asked) => (busy ? refused(500, 'LEVEL_BUSY', 'the level is busy', '') : once(() => on(25))(asked)))
    await page.fill('scope', '@yesterday')
    await typed()
    busy = false
    await later(6000)
    expect(said(page)).toBe('@yesterday is 24 Dec.')
  })
  it('leave what is typed in a draft as it is typed, and the draft there when nothing started', async () => {
    let [day, wait] = [25, Promise.resolve()]
    const NAME = 'work.create'
    const AT = `${LEVEL}/commands/${NAME}`
    const page = await open('/l/acme/tasks', {
      [AT]: { ...REAL.new_task.form, dated: true }, [`${LEVEL}/started/S1`]: { ...REAL.new_task.refused },
      [`POST ${AT}/start/days`]: async (asked: Asked) => { await wait; return once(() => on(day))(asked) },
      [`POST ${AT}/start`]: ({ body }: Asked) => (JSON.stringify((body as { days: object }).days) === JSON.stringify(on(day)) ? BEGUN : { problems: [], asks: [], started: null, days: on(day) }),
    })
    await page.press('Alt+N')
    await page.fill('title', '@yesterday')
    await later(2000)
    expect(said(page)).toBe('@yesterday is 24 Dec.')
    expect(page.drafts.texts(NAME)).toEqual({ title: '@yesterday' })
    day = 26
    await page.press('Ctrl+Enter')
    expect(page.the('[role=alert]', 'Nothing was started').textContent).toContain('then press Make it again.') // the button as it is called here
    await later(2000)
    expect(page.drafts.texts(NAME)).toEqual({ title: '@yesterday' })
    // what is typed while a press asks for the days is none of what it saves
    let answer = () => {}
    wait = new Promise((done) => { answer = done })
    await page.fill('title', '@yesterday, one')
    await page.press('Ctrl+Enter')
    await page.fill('title', '@yesterday, two')
    answer()
    await later(10)
    const { draft, params } = page.of('/start', 'POST').at(-1)?.body as { draft: { texts: object }; params: object }
    expect([params, draft.texts]).toEqual([{ title: '@yesterday, one' }, { title: '@yesterday, one' }])
  })
  it('are asked for by no form of another operation, and not again while no word is in it', async () => {
    const page = await show(NONE)
    expect(asked(page)).toHaveLength(1)
    await later(65_000)
    expect(asked(page)).toHaveLength(1)
    close()
    const other = await open('/l/acme/commands/storage.create', { [`${LEVEL}/commands/storage.create`]: formOf('storage.create') })
    await other.fill('scope', '@yesterday')
    await typed()
    expect(asked(other)).toEqual([])
    expect(other.all('.days-said')).toEqual([])
  })
})
