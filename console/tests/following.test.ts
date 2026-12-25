// The calls that were started here, followed to their end from any page: what the notice and the
// tab's title say of them, and how rarely the console is asked.
import { afterEach, describe, expect, it } from 'vitest'
import { type Call, pace } from '../src/following'
import { tell } from '../src/notices'
import { follow } from '../src/screens/search/started'
import { type Answers, callOf, callsTold, close, later, open, refused, settled, type ShownPage } from './page'
import { formOf, REAL } from './answers'

let hidden = false
Object.defineProperty(document, 'hidden', { configurable: true, get: () => hidden })
afterEach(() => { hidden = false; close() })
async function look(away: boolean): Promise<void> {
  hidden = away
  document.dispatchEvent(new Event('visibilitychange'))
  await settled()
}

const call = callOf
const failed = (id: string, more: Partial<Call> = {}) => call(id, { status: 'failed', error: { code: 'DISK_FULL' }, ...more })
/** Its run, which alone has the words. */
const full = { ...REAL.run.failed, result: { errors: [{ code: 'DISK_FULL', message: 'the disk is full', hint: 'Make room.' }] } }
/** The console with these calls, and with the runs of those that failed. */
function console_(first: Call[] = []) {
  const told = callsTold(...first)
  const runs = Object.fromEntries(['1', '2', 'f1', 'f2', 'a', 'b', 'c', 'd', 'e'].map((id) => [`/api/levels/acme/runs/R${id}`, full]))
  return { ...told, answers: { ...runs, ...told.answers } }
}
const said = (page: ShownPage) => page.all('.notice').map((one) => one.textContent?.replace(/\s+/g, ' ').trim()).join()
const questions = (page: ShownPage) => page.asked.filter(({ path }) => path.startsWith('/api/calls') || path.includes('/started/'))
/** How many of them the busiest second had. */
async function busiest(page: ShownPage, seconds: number): Promise<number> {
  let most = 0
  for (let second = 0; second < seconds; second += 1) {
    const before = questions(page).length
    await later(1000)
    most = Math.max(most, questions(page).length - before)
  }
  return most
}
const at = () => location.pathname

describe('a call that ended', () => {
  it('is said on any page, with the way to its run, and once', async () => {
    const { now, seen, answers } = console_([call('1')])
    const page = await open('/l/acme/tools', answers)
    await later(5000)
    expect(said(page)).toBe('')
    now.calls = [call('1', { status: 'success' })]
    await later(5000)
    expect(said(page)).toContain('dataset.write ended well. Open its run')
    expect(page.the('[aria-live=polite]', '').textContent).toBe('dataset.write ended well. Alt+D: Open its run.')
    await later(1000)
    expect(seen).toEqual(['1'])
    await page.press('Alt+D')
    expect(at()).toBe('/l/acme/runs/R1')
    await later(20_000)
    expect(said(page)).toBe('')
    expect(seen).toEqual(['1'])
  })
  it('while the page was loaded anew is said by the one that came', async () => {
    const page = await open('/l/acme/runs', console_([call('1', { status: 'success' })]).answers)
    await later(4000)
    expect(said(page)).toContain('dataset.write ended well.')
    await later(7000)
    expect(said(page)).toBe('') // in its time
  })
  it('that failed says why, and stays until it is hidden', async () => {
    const { seen, answers } = console_([failed('1')])
    const page = await open('/l/acme/runs', answers)
    await later(60_000)
    expect(said(page)).toContain('dataset.write failed: the disk is full Make room.Open its run')
    expect(page.all('.notice.failed')).toHaveLength(1)
    expect(seen).toEqual([])
    await page.press('Alt+H')
    await later(5000)
    expect(said(page)).toBe('')
    expect(seen).toEqual(['1'])
  })
  it.each<[string, Partial<Call>, string]>([
    ['cancelled', { status: 'cancelled', error: { code: 'JOB_CANCELLED', message: 'x', hint: 'y' } }, 'dataset.write was cancelled. Open its run'],
    ['in part', { status: 'partial', error: null }, 'dataset.write ended, but not all of it was done. Its run says what was not.Open its run'],
    ['of a dry run', { status: 'success', dry_run: true }, 'The dry run of dataset.write ended. Open its run'],
    ['of another level', { status: 'success', level: 'borealis' }, 'dataset.write in borealis ended well. Open its run'],
    ['of Personal', { status: 'success', level: 'personal' }, 'dataset.write in Personal ended well. Open its run'],
    ['refused before history had a run', { ...failed('1'), run_id: null }, 'dataset.write failed (DISK_FULL). Hide'],
    ['of a dry run that failed', failed('1', { dry_run: true }), 'The dry run of dataset.write failed: the disk is full Make room.Open its run'],
    ['whose run can’t be read', failed('9'), 'dataset.write failed. Its run says why.Open its run'],
  ])('says so: %s', async (_, how, words) => {
    const page = await open('/l/acme/runs', console_([call('1', how)]).answers)
    await later(4000)
    expect(said(page)).toContain(words)
  })
  it('is said in Global too, and leads to its level, which alone tells why', async () => {
    const page = await open('/global/runs', console_([failed('1')]).answers)
    await later(4000)
    expect(said(page)).toContain('dataset.write in acme failed. Its run says why.Open its run')
    expect(page.shown).not.toContain('the disk is full')
    expect(page.of('/runs/R1')).toEqual([]) // it is not even asked for
    await page.press('Alt+D')
    expect(at()).toBe('/l/acme/runs/R1')
  })
  it('with others at once is one notice, which counts them', async () => {
    const all = [...Array.from({ length: 6 }, (_, nth) => call(`w${nth}`, { status: 'success' })), failed('f1'), failed('f2', { operation: 'pipeline.run' }), call('c', { status: 'cancelled' }), call('p', { status: 'partial' })]
    const { now, seen, answers } = console_(all.map((one) => ({ ...one, status: 'running' })))
    const page = await open('/l/acme/tools', answers)
    await later(3000)
    now.calls = all
    await later(4000)
    expect(said(page)).toContain('10 runs ended: 6 well, 1 in part, 1 cancelled, 2 failed. dataset.write failed: the disk is full. pipeline.run failed: the disk is full. dataset.write ended, but not all of it was done.See them')
    await page.press('Alt+D')
    expect(at()).toBe('/l/acme/runs')
    await later(3000)
    expect(seen).toHaveLength(10)
  })
  it('with more failed ones than a notice has room for names three', async () => {
    const page = await open('/l/acme/tools', console_(['a', 'b', 'c', 'd', 'e'].map((id) => failed(id, { operation: `${id}.write` }))).answers)
    await later(4000)
    expect(said(page)).toContain('5 runs ended: 5 failed. a.write failed: the disk is full. b.write failed: the disk is full. c.write failed: the disk is full. And 2 more.See them')
  })
  it('joins the one that is still shown, and that of several levels leads to the first that failed', async () => {
    const { now, answers } = console_([failed('1')])
    const page = await open('/l/acme/tools', answers)
    await later(4000)
    now.calls = [failed('1'), failed('2', { level: 'borealis', error: { code: 'X' } })]
    await later(14_000)
    expect(said(page)).toContain('2 runs ended: 2 failed. dataset.write failed: the disk is full. dataset.write in borealis failed.Open the run that failed')
    expect(page.asked.filter(({ path }) => path.includes('borealis'))).toEqual([])
  })
  it('waits for the notice that is there, and one that failed comes back after it without a word', async () => {
    const { answers } = console_([failed('1')])
    const page = await open('/l/acme/runs', answers)
    tell('Copied.')
    await later(5000)
    expect(said(page)).toContain('Copied.')
    await later(4000)
    expect(said(page)).toContain('failed: the disk is full')
    expect(page.the('[aria-live=assertive]', '').textContent).toContain('failed: the disk is full')
    tell('Copied again.')
    await later(9000)
    expect(said(page)).toContain('failed: the disk is full')
    expect(page.the('[aria-live=assertive]', '').textContent).toBe('')
  })
  it('is said in Global by its operation and level alone, once its reader goes there', async () => {
    const page = await open('/l/acme/runs', console_([failed('1')]).answers)
    await later(4000)
    expect(said(page)).toContain('the disk is full')
    window.history.pushState(null, '', '/global/runs')
    window.dispatchEvent(new PopStateEvent('popstate'))
    await later(500)
    expect(said(page)).toContain('dataset.write in acme failed. Its run says why.')
    expect(page.shown).not.toContain('the disk is full')
  })
  it('that failed is still there to be read after Ctrl+Z took something back', async () => {
    const { seen, answers } = console_([failed('1')])
    const page = await open('/l/acme/runs', { ...answers, '/api/levels/acme/changes': { changes: [{ run_id: 'T', operation: 'artifacts.tag', about: null, at: new Date('2026-12-22T14:59:00Z').toISOString(), undoable: true }] }, 'POST /api/levels/acme/changes/T/undo': {} })
    await later(4000)
    expect(said(page)).toContain('the disk is full')
    await page.press('Ctrl+Z')
    expect(said(page)).toContain('Undone: artifacts.tag')
    await later(12_000)
    expect(said(page)).toContain('dataset.write failed: the disk is full')
    expect(seen).toEqual([]) // no other tab takes it for read either
  })
  it('refused before history had a run is said in Global by its code, and leads nowhere', async () => {
    const page = await open('/global/runs', console_([failed('1', { run_id: null })]).answers)
    await later(4000)
    expect(said(page)).toMatch(/dataset\.write in acme failed \(DISK_FULL\)\. Hide/)
  })
  it('that another tab says first is not said here', async () => {
    const { now, answers } = console_([call('1')])
    const page = await open('/l/acme/runs', answers)
    now.calls = [call('1', { status: 'success' })]
    await later(2000)
    expect(said(page)).toBe('') // that tab has its time to say it
    now.calls = []
    await later(1500)
    expect(said(page)).toBe('')
    await later(3500)
    expect(said(page)).toBe('')
  })
  it('that failed goes from this tab once it was read in another', async () => {
    const { now, answers } = console_([failed('1')])
    const page = await open('/l/acme/runs', answers)
    await later(4000)
    now.calls = []
    await later(12_000)
    expect(said(page)).toBe('')
  })
  it('while nobody sees the page is there when its reader comes back', async () => {
    const { now, seen, answers } = console_([call('1')])
    const page = await open('/l/acme/runs', answers)
    await later(3000)
    await look(true)
    now.calls = [call('1', { status: 'success' })]
    await later(120_000)
    window.dispatchEvent(new Event('pagehide'))
    expect(seen).toEqual([])
    await look(false)
    expect(said(page)).toContain('dataset.write ended well.')
    await later(2000)
    expect(seen).toEqual(['1'])
  })
  it('is not said on the page of its run, which shows it', async () => {
    const { now, seen, answers } = console_([call('1', { run_id: 'R1' })])
    const page = await open('/l/acme/runs/R1', answers)
    now.calls = [failed('1')]
    await later(6000)
    expect(said(page)).toBe('')
    expect(seen).toEqual(['1'])
    expect(document.title).not.toContain('failed')
  })
})

describe('a call whose page is there, but not seen', () => {
  it('counts as seen once its reader is back, while another still runs', async () => {
    const { now, seen, answers } = console_([call('1'), call('2')])
    await open('/l/acme/runs/R1', answers)
    await later(1000)
    await look(true)
    now.calls = [failed('1'), call('2')]
    await later(20_000)
    expect(seen).toEqual([])
    expect(document.title).toMatch(/^1 running, 1 failed · /)
    await look(false)
    await later(1000)
    expect(seen).toEqual(['1'])
    expect(document.title).toMatch(/^1 running · /)
  })
})

describe('a call that this page started', () => {
  const LEVEL = '/api/levels/acme'
  const [RUNNING, WELL] = [{ ...REAL.ended.table, ended: false, status: undefined, report: null }, REAL.ended.table]
  const form = (answers: Answers): Answers => ({
    ...answers,
    [`${LEVEL}/commands/storage.create`]: formOf('storage.create'),
    [`POST ${LEVEL}/commands/storage.create/start`]: { problems: [], asks: [], started: '1' },
    [`${LEVEL}/started/1`]: RUNNING,
  })
  const run = WELL.run_id ?? ''
  const its = (more: Partial<Call> = {}) => call('1', { operation: 'storage.create', run_id: run, ...more })
  async function begun(): Promise<ReturnType<typeof console_> & { page: ShownPage }> {
    const it = console_([its({ began_at: new Date('2026-12-22T15:00:00Z').toISOString() })]) // as `open` begins
    const page = await open('/l/acme/commands/storage.create', form(it.answers))
    await page.fill('scope', 'raw')
    await page.press('Ctrl+Enter')
    await later(3000)
    return { ...it, page }
  }
  it('is shown by its form, so no notice says how it ended, in no tab', async () => {
    const { now, seen, page } = await begun()
    expect(document.title).toMatch(/^1 running · /)
    now.calls = [its({ status: 'success' })]
    page.answers[`${LEVEL}/started/1`] = WELL
    await later(3000)
    expect(page.the('[aria-label=Result]', '').textContent).toContain('succeeded')
    expect(seen).toEqual(['1'])
    expect(document.title).not.toContain('running')
    await later(20_000)
    expect(said(page)).toBe('')
  })
  it('says how long it usually takes, which is asked once of one that takes a while', async () => {
    const asked = (page: ShownPage) => page.of(`/runs/${run}`).length
    const { page } = await begun() // its first seconds are over
    expect(page.the('[aria-label=Result]', '').textContent).not.toContain('usually')
    expect(asked(page)).toBe(1)
    page.answers[`${LEVEL}/runs/${run}`] = { usually_takes: '8m02s' }
    await page.press('Alt+0')
    window.history.back()
    await later(3000)
    expect(page.the('[aria-label=Result]', '').textContent).toContain('It usually takes 8m02s.')
    await later(30_000)
    expect(asked(page)).toBe(2)
    page.answers[`${LEVEL}/started/1`] = WELL
    await later(3000)
    expect(page.the('[aria-label=Result]', '').textContent).not.toContain('usually')
  })
  it.each([['at once', 0], ['after a while', 20_000]])('is still in the title while nobody sees its form, which asks for nothing then: it fails %s', async (_, ms) => {
    const { now, seen, page } = await begun()
    await look(true)
    await later(ms)
    expect(document.title).toMatch(/^1 running · /)
    now.calls = [failed('1', { operation: 'storage.create', run_id: run })]
    await later(6000)
    expect(document.title).toMatch(/^1 failed · /)
    expect(seen).toEqual([])
    expect(said(page)).toBe('')
  })
  it('is not said again by the page that comes when its form is loaded anew at once', async () => {
    const { now, seen, page } = await begun()
    now.calls = [its({ status: 'success' })]
    page.answers[`${LEVEL}/started/1`] = WELL
    for (let nth = 0; nth < 60 && !page.the('[aria-label=Result]', '').textContent?.includes('succeeded'); nth += 1) await later(50)
    expect(seen).toEqual([]) // its turn to tell the console comes within a second
    window.dispatchEvent(new Event('pagehide'))
    expect(page.of('/api/calls/seen', 'POST').map(({ body }) => body)).toEqual([{ ids: ['1'] }])
  })
  it('is told by a notice once its form was left', async () => {
    const { now, page } = await begun()
    await page.press('Alt+0')
    expect(at()).not.toContain('commands')
    now.calls = [failed('1', { operation: 'storage.create', run_id: run })]
    await later(5000)
    expect(said(page)).toContain('storage.create in acme failed. Its run says why.')
    await page.press('Alt+D')
    expect(at()).toBe(`/l/acme/runs/${run}`)
  })
  it('is told by a notice once whoever waited for its run alone knows it, and by none when that said how it ended', async () => {
    for (const [enough, words] of [[({ run_id }: { run_id: string | null }) => run_id, 'ended well'], [({ ended }: { ended: boolean }) => ended, '']] as const) {
      const { now, seen, answers } = console_([its({ run_id: null })])
      const page = await open('/l/acme/runs', { ...form(answers), [`${LEVEL}/started/1`]: { ...RUNNING, run_id: null } })
      const heard: (string | null)[] = []
      const over = follow('acme', '1', enough, ({ run_id }) => heard.push(run_id))
      await later(3000)
      expect(heard).toEqual([null, null]) // by itself, and by the question about all of them: no more until there is news
      now.calls = [its()]
      await later(1000)
      expect(heard).toEqual([null, null, run])
      page.answers[`${LEVEL}/started/1`] = WELL
      now.calls = [its({ status: 'success' })]
      await later(5000)
      await over
      expect(said(page)).toContain(words)
      expect(page.all('.notice')).toHaveLength(words ? 1 : 0)
      await later(2000)
      expect(seen).toEqual(['1'])
      close()
    }
  })
  it('is said by no notice while the page that waits for it is still told how it ended', async () => {
    for (const aside of [false, true]) { // `aside`: whoever started it says so, and that may be a form that is gone
      const { now, seen, answers } = console_([its()])
      const page = await open('/l/acme/runs', { ...form(answers), [`${LEVEL}/started/1`]: RUNNING })
      const over = follow('acme', '1', ({ ended }) => ended, undefined, aside)
      await later(2000)
      let tell: (how: unknown) => void = () => undefined
      page.answers[`${LEVEL}/started/1`] = () => new Promise((done) => { tell = done })
      now.calls = [its({ status: 'success' })]
      await later(8000)
      expect(said(page)).toContain(aside ? 'storage.create ended well.' : '')
      expect(page.all('.notice')).toHaveLength(aside ? 1 : 0)
      tell(WELL)
      await over
      await later(8000)
      expect(page.all('.notice')).toHaveLength(0)
      expect(seen).toEqual(['1'])
      close()
    }
  })
  it('is said by no notice once its page has shown it while nobody looked', async () => {
    const { now, seen, answers } = console_([its()])
    const page = await open('/l/acme/runs', { ...form(answers), [`${LEVEL}/started/1`]: RUNNING })
    const over = follow('acme', '1', ({ ended }) => ended)
    await later(1000)
    await look(true)
    page.answers[`${LEVEL}/started/1`] = WELL
    now.calls = [its({ status: 'success' })]
    await later(20_000)
    await over
    expect([said(page), seen]).toEqual(['', []])
    await look(false)
    await later(5000)
    expect([said(page), seen]).toEqual(['', ['1']])
  })
  it('is asked about a moment after it began, as many have ended by then', async () => {
    const page = await open('/l/acme/runs', form({ [`${LEVEL}/started/1`]: WELL }))
    pace.first = 250
    void follow('acme', '1', ({ ended }) => ended)
    await later(200)
    expect(questions(page)).toEqual([])
    await later(100)
    expect(questions(page)).toHaveLength(1)
  })
  it('asks once a second at most while its form and nine others wait', async () => {
    const { now, page } = await begun()
    now.calls = [its(), ...Array.from({ length: 9 }, (_, nth) => call(`o${nth}`))]
    expect(await busiest(page, 30)).toBe(1)
  })
})

describe('the title of the tab', () => {
  it('says how many run, once they take a while, and how many failed until that was seen', async () => {
    const { now, answers } = console_([])
    const page = await open('/l/acme/runs', answers)
    expect(document.title).toBe('Runs and jobs · acme · toft')
    now.calls = [call('1'), call('2'), call('3', { began_at: new Date().toISOString() })]
    await later(1000)
    expect(document.title).toBe('2 running · Runs and jobs · acme · toft')
    await later(3000)
    expect(document.title).toBe('3 running · Runs and jobs · acme · toft')
    now.calls = [call('1'), failed('2')]
    await later(1000)
    expect(document.title).toBe('1 running, 1 failed · Runs and jobs · acme · toft')
    await later(5000)
    await page.press('Alt+H')
    expect(document.title).toBe('1 running · Runs and jobs · acme · toft')
    now.calls = []
    await later(1000)
    expect(document.title).toBe('Runs and jobs · acme · toft')
  })
  it('counts every level’s, and names one that the page is not in', async () => {
    const { now, answers } = console_([call('1'), call('2')])
    const page = await open('/global/runs', answers)
    await later(1000)
    expect(document.title).toMatch(/^2 running in acme · /)
    now.calls = [call('1'), call('2', { level: 'borealis' })]
    await later(1000)
    expect(document.title).toMatch(/^2 running · /)
    await page.click(page.the('main a', 'acme'))
    now.calls = [call('2', { level: 'borealis' })]
    await later(1000)
    expect(document.title).toMatch(/^1 running in borealis · .*acme/)
  })
  it('is kept while nobody sees the page', async () => {
    const { now, answers } = console_([call('1')])
    await open('/l/acme/runs', answers)
    await later(1000)
    await look(true)
    now.calls = [failed('1')]
    await later(6000)
    expect(document.title).toMatch(/^1 failed · /)
  })
})

describe('the console', () => {
  it('is asked once a second for ten jobs, by nothing that is kept, and rarely for none', async () => {
    const { now, answers } = console_(Array.from({ length: 10 }, (_, nth) => call(`${nth}`)))
    const page = await open('/l/acme/tools', answers)
    expect(await busiest(page, 30)).toBe(1)
    expect(questions(page).every(({ method, path }) => method === 'GET' && path === '/api/calls')).toBe(true)
    now.calls = []
    await later(2000)
    page.asked.length = 0
    await later(60_000)
    expect(questions(page).length).toBeLessThanOrEqual(6)
    await look(true)
    await later(10_000)
    page.asked.length = 0
    await later(60_000)
    expect(questions(page)).toEqual([])
  })
  it('is asked every five seconds of what runs while nobody sees the page, or while it gives no answer', async () => {
    const page = await open('/l/acme/tools', console_([call('1')]).answers)
    await later(1000)
    await look(true)
    await later(10_000)
    page.asked.length = 0
    await later(60_000)
    expect(questions(page)).toHaveLength(12)
    await look(false)
    page.answers['/api/calls'] = refused(503, 'CONSOLE_STOPPED', 'the console was stopped', 'Start it.')
    await later(10_000)
    page.asked.length = 0
    await later(60_000)
    expect(questions(page)).toHaveLength(12)
  })
})
