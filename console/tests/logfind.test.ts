// Finding in a run's log: the server looks through the whole of it, and the page shows the line.
import { afterEach, describe, expect, it } from 'vitest'
import { folded, wordsOf } from '../src/marks'
import { type Answers, type Asked, close, later, open, refused, settled, type ShownPage } from './page'

afterEach(close)
const RUN = '/api/levels/acme/runs/R'
const FIND = `POST ${RUN}/log/find`
const PART = 60 // bytes of the log in one answer
const run = (more = {}) => ({
  run_id: 'R', operation: 'dataset.load', about: 'sales.orders', status: 'success', module: 'dataset', caller: null,
  parent_run_id: null, tenant: 'acme', level: 'tenant', environment: 'prod', runs_in: 'spark',
  session_id: 'S', opened_by: 'notebook', notebook: null, job: false, can_cancel: false,
  started_at: '2026-12-22T14:00:00.000+00:00', finished_at: '2026-12-22T14:00:07.000+00:00',
  duration: '7s', params: {}, result: { report: {}, warnings: [], errors: [], metrics: {} },
  artifacts: [], children: [], warnings: [], asks_for: [], dates: [], ...more,
})
const RUNNING = { status: 'running', job: true, can_cancel: true, result: null, finished_at: null }

/** A console whose run has this log, and reads and finds in it as the server does. */
function served(text: () => string, live: () => boolean = () => false): Answers {
  const log = ({ query }: Asked) => {
    const all = text()
    let [start, end] = [Math.max(0, all.length - PART), all.length]
    if (query.after) { start = Number(query.after); end = Math.min(all.length, start + PART) }
    if (query.before) { end = Number(query.before); start = Math.max(0, end - PART) }
    if (start > 0 && !query.after) start = all.indexOf('\n', start) + 1
    if (end < all.length) end = all.lastIndexOf('\n', end - 1) + 1
    return { run_id: 'R', live: live(), log: all.slice(start, end), start, end, size: all.length, warnings: [] }
  }
  const find = ({ body }: Asked) => {
    const { text: typed, after, before } = body as { text: string; after?: number; before?: number }
    const lines = text().match(/.*\n/g) ?? []
    let at = 0
    const hits = lines.map((line, place) => ({ at, end: (at += line.length), line: place + 1, lines: lines.length }))
      .filter((_, place) => wordsOf(typed).every((word) => folded(lines[place] ?? '').includes(word)))
    const found = (before === undefined ? hits.find((one) => one.at >= (after ?? 0)) : hits.findLast((one) => one.at < before)) ?? null
    return { live: live(), size: at, found, reached: before === undefined ? at : 0, done: !found, warnings: [] }
  }
  return { [`${RUN}/log`]: log, [FIND]: find }
}
const LINES = Array.from({ length: 40 }, (_, at) => (at % 13 === 3 ? `ERROR: row ${at} is bad\n` : `row ${at}: ok\n`)) // lines 4, 17 and 30
const shown = (more: object, answers: Answers = served(() => LINES.join(''))) =>
  open('/l/acme/runs/R', { [RUN]: run(more), ...answers })
const log = (page: ShownPage) => page.the('[role=log]', '')
const said = (page: ShownPage) => page.the('.log-find [role=status]', '').textContent
const lit = (page: ShownPage) => page.all('.log-hit').map((one) => one.textContent)
const marks = (page: ShownPage) => page.all('.log mark').map((one) => one.textContent)
async function finds(page: ShownPage, typed: string): Promise<void> {
  if (!page.all('.log-find').length) { log(page).focus(); await page.press('Ctrl+F') }
  await page.fill('Find in the log', typed)
  await later(200)
}

describe('finding in a run’s log', () => {
  it('finds a line anywhere in it by its words, lights it up, and says which one it is', async () => {
    const page = await shown({})
    expect(log(page).textContent).not.toContain('row 3 ')
    await finds(page, 'bad error')
    expect(lit(page)).toEqual(['ERROR: row 3 is bad'])
    expect(marks(page)).toEqual(['ERROR', 'bad'])
    expect(log(page).textContent).toMatch(/row 2: ok\s+ERROR: row 3 is bad\s+row 4: ok/) // with what is around it
    expect(said(page)).toBe('Line 4 of 40.')
    expect(document.activeElement?.getAttribute('aria-label')).toBe('Find in the log') // to go on
  })
  it('goes to the next and the one before, round the ends, and says so', async () => {
    const page = await shown({})
    await finds(page, 'error')
    await page.press('Enter')
    expect([lit(page), said(page)]).toEqual([['ERROR: row 16 is bad'], 'Line 17 of 40.'])
    await page.press('Enter')
    await page.press('Enter')
    expect([lit(page), said(page)]).toEqual([['ERROR: row 3 is bad'], 'Line 4 of 40, from the top again.'])
    await page.press('Shift+Enter')
    expect([lit(page), said(page)]).toEqual([['ERROR: row 29 is bad'], 'Line 30 of 40, from the end again.'])
    await page.click(page.button('Previous'))
    expect(lit(page)).toEqual(['ERROR: row 16 is bad'])
  })
  it('says when no line has them, and when only this one does', async () => {
    const page = await shown({})
    await finds(page, 'nowhere')
    expect([lit(page), said(page)]).toEqual([[], 'No line has that.'])
    await finds(page, 'row 5')
    await finds(page, 'row 25')
    expect(said(page)).toBe('Line 26 of 40.')
    await page.press('Enter')
    expect(said(page)).toBe('Line 26 of 40: no other line has them.')
    await finds(page, '25 26')
    expect([lit(page), said(page)]).toEqual([[], 'No line has all of these words.'])
    await finds(page, ' ')
    expect(said(page)).toBe('')
  })
  it('stays at the line while more letters are typed that it has', async () => {
    const page = await shown({})
    await finds(page, 'err')
    await page.press('Enter')
    await finds(page, 'error 16')
    expect(said(page)).toBe('Line 17 of 40.')
  })
  it('shows marks and terminal codes as the text that they are', async () => {
    const page = await shown({}, served(() => `one\nsaid <img src=x onerror=alert(1)> \x1b[31mred\x1b[0m\ntwo\n`))
    await finds(page, '<img RED')
    expect(lit(page)).toEqual(['said <img src=x onerror=alert(1)> ^[[31mred^[[0m'])
    expect(page.all('.log img')).toEqual([])
  })
  it('asks once for what is typed in one go, not once a letter', async () => {
    const page = await shown({})
    await finds(page, 'ro')
    const looked = () => page.asked.filter(({ method, path }) => `${method} ${path}` === FIND).map(({ body }) => (body as { text: string }).text)
    expect(looked()).toEqual(['ro'])
    for (const typed of ['row', 'row 1', 'row 16']) { await page.fill('Find in the log', typed); await later(50) }
    await later(200)
    expect(looked()).toEqual(['ro', 'row 16'])
  })
  it('sends the words in no address, and keeps them nowhere', async () => {
    const page = await shown({})
    const kept = () => JSON.stringify([{ ...localStorage }, { ...sessionStorage }, history.state, location.href, document.cookie])
    await finds(page, 'error')
    expect(kept()).not.toContain('error')
    await page.press('Enter')
    expect(page.of('/log/find', 'POST').map(({ body }) => body)).toEqual([{ text: 'error', after: 0 }, { text: 'error', after: LINES.slice(0, 4).join('').length }])
    expect(JSON.stringify(page.asked.map(({ path, query }) => [path, query]))).not.toContain('error')
    expect(kept()).not.toContain('error')
    await page.press('Escape')
    expect(kept()).not.toContain('error')
  })
  it('asks once for a next one that is on its way, and anew for the one before', async () => {
    const real = served(() => LINES.join(''))
    const page = await shown({}, { ...real, [FIND]: async (asked: Asked) => {
      await new Promise((over) => setTimeout(over, 300))
      return (real[FIND] as (asked: Asked) => object)(asked)
    } })
    await finds(page, 'error')
    await later(300)
    const asked = () => page.of('/log/find', 'POST').length
    expect([asked(), said(page)]).toEqual([1, 'Line 4 of 40.'])
    await page.press('Enter')
    await page.press('Enter')
    await page.press('Enter')
    expect(asked()).toBe(2)
    await page.press('Shift+Enter')
    expect(asked()).toBe(3)
    await later(1000)
    expect(said(page)).toBe('Line 30 of 40, from the end again.')
  })
  it('of a long log goes on part by part, says how far, and Esc stops it', async () => {
    let looked = 0
    const page = await shown({}, {
      ...served(() => LINES.join('')),
      [FIND]: async () => {
        looked += 1
        await new Promise((over) => setTimeout(over, 500))
        return { live: false, size: 1000, found: null, reached: looked * 100, done: false, warnings: [] }
      },
    })
    await finds(page, 'needle')
    await later(500)
    expect(said(page)).toBe('Looked through 10% of the log. Esc stops it.')
    await later(500)
    expect(said(page)).toContain('20%')
    expect(page.of('/log/find', 'POST').map(({ body }) => (body as { after: number }).after)).toEqual([0, 100, 200])
    await page.press('Escape')
    await later(3000)
    expect(looked).toBe(3)
    expect(page.all('.log-find')).toEqual([])
    expect(document.activeElement?.getAttribute('aria-label')).toBe('Run log')
  })
  it('of a log that goes round stops where it began', async () => {
    const asked: object[] = []
    const line = { at: 50, end: 60, line: 5, lines: 9 }
    let there = true
    const page = await shown({}, {
      ...served(() => LINES.join('')),
      [FIND]: ({ body }: Asked) => {
        asked.push(body as object)
        const { after } = body as { after: number }
        if (there && after <= 50) return { live: false, size: 90, found: line, reached: 60, done: false }
        return { live: false, size: 90, found: null, reached: Math.min(90, after + 30), done: after + 30 >= 90 }
      },
    })
    await finds(page, 'row')
    there = false // as in a log that lets its start go
    await page.press('Enter')
    expect(asked.map((one) => (one as { after: number }).after)).toEqual([0, 60, 0, 30])
    expect(said(page)).toBe('No line has that.')
  })
  it('says why it could not look, and looks again', async () => {
    let ok = false
    const real = served(() => LINES.join(''))
    const page = await shown({}, { ...real, [FIND]: (asked: Asked) => (ok ? (real[FIND] as (asked: Asked) => object)(asked) : refused(409, 'LEVEL_BUSY', 'the level is being restored', 'Wait until it is.')) })
    await finds(page, 'error')
    expect(page.the('.log-card .error', '').textContent).toContain('the level is being restored')
    ok = true
    await page.press('Enter')
    expect(page.all('.log-card .error')).toEqual([])
    expect([lit(page), said(page)]).toEqual([['ERROR: row 3 is bad'], 'Line 4 of 40.'])
    ok = false
    await page.press('Enter')
    expect(page.all('.log-card .error')).toHaveLength(1)
    expect([lit(page), said(page)]).toEqual([[], '']) // beside why, no line of the look before
  })
  it('leaves Ctrl+F to the browser outside the log, and in one with nothing in it', async () => {
    const page = await shown({}, { [`${RUN}/log`]: { run_id: 'R', live: false, log: null, note: 'pruned', warnings: [] } })
    const pressed = (at: Element, more = {}) => at.dispatchEvent(new KeyboardEvent('keydown', { key: 'f', ctrlKey: true, bubbles: true, cancelable: true, ...more }))
    expect(pressed(document.body)).toBe(true)
    expect(pressed(log(page))).toBe(true)
    expect(page.button('Find').getAttribute('aria-disabled')).toBe('true')
    close()
    const full = await shown({})
    expect(pressed(document.body)).toBe(true)
    expect(pressed(log(full), { shiftKey: true })).toBe(true) // that is another key of the browser's
    expect(full.all('.log-find')).toEqual([])
    expect(pressed(log(full))).toBe(false)
  })
})

describe('finding in a log that grows', () => {
  /** The two ways out of the field, which a letter of the page is heard after at once (`letters.ts`). */
  const LEAVES = {
    Tab: async (page: ShownPage) => { await page.press('Tab'); log(page).focus() }, // as the browser does with it
    Esc: (page: ShownPage) => page.press('Escape'),
  }
  it.each(['Tab', 'Esc'] as const)('pauses it at the line, counts what is written so far, and after %s Follow goes on', async (way) => {
    let written = 20
    const page = await shown(RUNNING, served(() => LINES.slice(0, written).join(''), () => true))
    await finds(page, 'error')
    expect(said(page)).toBe('Line 4 of 20 so far.')
    expect(page.text).toContain('paused: the run goes on')
    written = 40
    await later(5000)
    expect(lit(page)).toEqual(['ERROR: row 3 is bad'])
    await page.press('Shift+Enter')
    expect(said(page)).toBe('Line 30 of 40 so far, from the end again.')
    await LEAVES[way](page)
    expect(document.activeElement).toBe(log(page))
    await page.press('F')
    await later(1000)
    expect(log(page).textContent).toContain('row 39')
  })
  it('looks for the line again in what is kept once the run ends', async () => {
    let state: object = run(RUNNING)
    let text = LINES.join('')
    const live = () => (state as { status: string }).status === 'running'
    const page = await open('/l/acme/runs/R', { [RUN]: () => state, ...served(() => text, live) })
    await finds(page, 'error 16')
    state = run()
    text = `3 lines were cut\n${LINES.slice(3).join('')}`
    await later(3000)
    await settled()
    expect(lit(page)).toEqual(['ERROR: row 16 is bad'])
    expect(said(page)).toMatch(/^Line 15 of 38/)
  })
})
