import { afterEach, describe, expect, it, vi } from 'vitest'
import { changed, NAMES_NOTHING } from '../src/notices'
import { inPage } from '../src/undos'
import { GLOBAL, GROUPS } from '../src/screens'
import { type Asked, close, counts, goTo, later, level, open, refused, row, settled, START } from './page'

afterEach(close)
const at = () => location.pathname + location.search

describe('the navigation', () => {
  it('has every screen of the design, 1 to 34, once', () => {
    const numbers = [...GROUPS.flatMap((g) => g.screens), GLOBAL].map((s) => s.number)
    expect(numbers).toEqual(Array.from({ length: 34 }, (_, i) => i + 1))
    const paths = GROUPS.flatMap((g) => g.screens).map((s) => s.path)
    expect(new Set(paths).size).toBe(paths.length)
  })
  it('shows a link to each, and says which one is open and which are not built', async () => {
    const page = await open('/l/acme/runs')
    const nav = page.the('nav', 'toft')
    expect(nav.querySelectorAll('.menu-group a[href^="/l/acme/"]').length).toBe(33)
    expect(page.link('Runs and jobs').getAttribute('aria-current')).toBe('page')
    const dictionaries = page.link('Dictionaries')
    expect(dictionaries.getAttribute('aria-current')).toBe(null)
    expect(dictionaries.textContent).toContain('not built yet')
    expect(page.link('Runs and jobs').textContent).not.toContain('not built yet')
  })
  it('says what a screen that is not built will be for, and where to go from there', async () => {
    const page = await open('/l/acme/runs')
    await page.click(page.link('Dictionaries'))
    expect(at()).toBe('/l/acme/dictionaries')
    expect(page.the('main', '').textContent).toMatch(/Screen 23.*Dictionaries.*is not built yet/s)
    expect(document.title).toBe('Dictionaries · acme · toft')
    await page.press('Alt+ArrowLeft')
    expect(at()).toBe('/l/acme/runs')
  })
})

describe('back and forward', () => {
  it('go where the browser went, and say when there is nowhere to go', async () => {
    const page = await open('/l/acme/runs')
    expect(page.button('Back').getAttribute('aria-disabled')).toBe('true')
    await page.click(page.link('Open sessions'))
    expect(page.button('Back').getAttribute('aria-disabled')).toBe(null)
    await page.click(page.button('Back'))
    expect(at()).toBe('/l/acme/runs')
    expect(page.button('Forward').getAttribute('aria-disabled')).toBe(null)
    await page.press('Alt+ArrowRight')
    expect(at()).toBe('/l/acme/sessions')
    expect(page.button('Forward').getAttribute('aria-disabled')).toBe('true')
  })
})

it('lets the keyboard skip the navigation, with no step in the history', async () => {
  const page = await open('/l/acme/runs')
  await page.click(page.link('Skip to the page'))
  expect(document.activeElement?.id).toBe('main')
  expect(location.hash).toBe('')
})

describe('the level switcher', () => {
  it('opens on the level that was asked for', async () => {
    const page = await open('/')
    expect(at()).toBe('/l/acme/today')
    expect(page.button('acme').getAttribute('aria-current')).toBe('true')
    expect(document.title).toBe('Today · acme · toft')
  })
  it('opens on the level its shell is in, or on personal, when none was', async () => {
    await open('/', { '/api/start': { ...START, selected: null } })
    expect(at()).toBe('/l/personal/today')
    close()
    const levels = START.levels.map((l) => ({ ...l, current: l.name === 'borealis' }))
    await open('/', { '/api/start': { levels, selected: null, version: '1' } })
    expect(at()).toBe('/l/borealis/today')
  })
  it('changes which level is asked, on the same screen, and shows none of the other', async () => {
    let borealis: (said: object) => void = () => {}
    const page = await open('/l/acme/runs?status=failed', {
      '/api/levels/acme/runs': { runs: [row('A', { about: 'acme-only' })], more: false },
      '/api/levels/borealis/runs': () => new Promise((said) => { borealis = said }),
    })
    expect(page.text).toContain('acme-only')
    page.asked.length = 0
    await page.press('Alt+3')
    expect(at()).toBe('/l/borealis/runs')
    expect(page.text).not.toContain('acme-only')
    await later(20_000)
    expect(page.asked.every((a) => a.path === '/api/calls' || a.path.startsWith('/api/levels/borealis/'))).toBe(true)
    borealis({ runs: [row('B', { about: 'borealis-only' })], more: false })
    await settled()
    expect(page.text).toContain('borealis-only')
  })
  it('drops an answer of the level that was left', async () => {
    let acme: (said: object) => void = () => {}
    const page = await open('/l/acme/runs', {
      '/api/levels/acme/runs': () => new Promise((said) => { acme = said }),
    })
    await page.click(page.button('Personal'))
    acme({ runs: [row('A', { about: 'acme-only' })], more: false })
    await later(10_000)
    expect(page.text).not.toContain('acme-only')
  })
  it('says so for a level that does not exist, with the ones that do', async () => {
    const page = await open('/l/nowhere/runs')
    expect(page.the('main', '').textContent).toContain('There is no level nowhere')
    // how its screen and its menu were left, and what is pinned there, is asked for before anybody knows which levels there
    // are, and nothing else is
    expect(page.asked.map((a) => a.path)).toEqual(['/api/levels/nowhere/screens/menu', '/api/levels/nowhere/screens/runs', '/api/levels/nowhere/pages', '/api/start'])
    await page.click(page.the('main a', 'borealis'))
    expect(at()).toBe('/l/borealis/today')
  })
  it('marks an archived tenant', async () => { // the others: tests/levels.test.ts
    const levels = [...START.levels, level('old', 4, 'teal', { display_name: 'Old Co', status: 'archived' })]
    const page = await open('/l/old/runs', { '/api/start': { ...START, levels } })
    expect(page.the('[aria-label=Level] button', 'old').textContent).toContain('archived')
  })
})

describe('global', () => {
  it('shows counts only, and each level to go to', async () => {
    const page = await open('/l/acme/runs', {
      '/api/levels/acme/runs/counts': counts(9, ['status', 'failed', 2], ['status', 'running', 1]),
      '/api/levels/borealis/runs/counts': refused(500, 'CATALOG_CORRUPT', 'broken', 'Restore it.'),
    })
    await goTo('/global/runs')
    page.asked.length = 0
    await later(10_000)
    const main = page.the('main', '')
    expect(main.textContent).toContain('Pick a level')
    expect(page.the('main a', 'acme').textContent).toMatch(/9 runs today.*2 failed.*1 running/)
    expect(page.the('main a', 'Personal').textContent).toMatch(/0 runs today/)
    expect(page.the('main a', 'borealis').textContent).toContain('can’t say now: its page says why') // the server's own words may name what it holds
    expect(main.textContent).not.toContain('broken')
    expect(page.asked.every((a) => a.path === '/api/calls' || a.path.endsWith('/runs/counts'))).toBe(true)
    await page.click(page.the('main a', 'borealis'))
    expect(at()).toBe('/l/borealis/runs')
  })
})

it('a screen of the levels does not wait in Global for one that is busy', async () => {
  const page = await open('/global/runs', {
    '/api/levels/acme/runs/counts': () => new Promise(() => undefined),
    '/api/levels/borealis/runs/counts': counts(4),
  })
  expect(page.the('main a', 'acme').textContent).toContain('…')
  expect(page.the('main a', 'borealis').textContent).toContain('4 runs today')
})

describe('the running jobs in the header', () => {
  it('counts what runs in the level, and leads to it', async () => {
    let running = 2
    const page = await open('/l/acme/vault', {
      '/api/levels/acme/runs/counts': () => counts(running),
    })
    expect(page.link('running in acme').textContent).toContain('2 running in acme')
    running = 0
    await later(10_000)
    expect(page.link('running in acme').textContent).toContain('Nothing running in acme')
    await page.click(page.link('running in acme'))
    expect(at()).toBe('/l/acme/runs?status=running')
  })
})

it('the navigation says how many runs are running, beside the screen that has them', async () => {
  let running = 2
  const page = await open('/l/acme/runs', {
    '/api/levels/acme/runs/counts': ({ query }: Asked) => counts(query.status === 'running' ? running : 9),
  })
  const badge = () => page.the('nav a', 'Runs and jobs').querySelector('.badge')?.textContent?.trim()
  expect(badge()).toBe('2 running')
  running = 0
  await later(5000)
  expect(badge()).toBeUndefined()
})

describe('every button', () => {
  it('shows it in the button also when it can’t be pressed', async () => {
    const page = await open('/l/acme/runs/A', { '/api/levels/acme/runs/A': { operation: 'x.y', status: 'success', params: {}, children: [], artifacts: [], asks_for: [], dates: [] } })
    for (const [name, keys] of [['Search and commands', 'CtrlK'], ['Copy as command', 'AltG']] as const) {
      expect(page.button(name).querySelector(':scope > .keys')?.textContent).toBe(keys)
    }
  })
  it('says why it can’t be pressed when it can’t, and does nothing', async () => {
    const page = await open('/l/acme/runs')
    const forward = page.button('Forward')
    expect(forward.getAttribute('aria-disabled')).toBe('true')
    expect(forward.textContent).toContain('Nothing to go forward to')
    const before = page.text
    await page.press('Alt+ArrowRight')
    await page.click(forward)
    expect(page.text).toBe(before)
  })
})

describe('a notice', () => {
  it('offers Undo for what can be undone, by its key too, then goes away', async () => {
    const page = await open('/l/acme/runs')
    const undo = vi.fn(async () => {})
    changed('Moved to raw', inPage('acme', 'something in the page was changed', undo))
    await settled()
    expect(page.the('.notice', '').textContent).toContain('Moved to raw')
    await page.press('Alt+Z')
    expect(undo).toHaveBeenCalledTimes(1)
    expect(page.text).toContain('Undone: Moved to raw')
    await later(7000)
    expect(page.text).not.toContain('Undone: Moved to raw')
  })
  it('says so when a change can’t be undone', async () => {
    const page = await open('/l/acme/runs')
    changed('Finished session T', undefined, { on: NAMES_NOTHING })
    await settled()
    expect(page.the('.notice', '').textContent).toContain('This can\'t be undone')
    expect(page.all('.notice button').length).toBe(1) // to close it
    await page.press('Alt+H')
    expect(page.text).not.toContain('Finished session')
  })
})

describe('when the console does not answer', () => {
  it('says so and how to fix it, and goes on when it does', async () => {
    let up = false
    const page = await open('/l/acme/runs', {
      '/api/start': () => (up ? START : Promise.reject(new TypeError('failed to fetch'))),
    })
    expect(page.the('[role=alert]', '').textContent).toMatch(/does not answer.*Start it again/s)
    up = true
    await page.click(page.button('Try again'))
    expect(page.the('h1', 'Runs and jobs')).toBeTruthy()
  })
  it('shows a refusal with its hint, never as a blank page', async () => {
    const page = await open('/', {
      '/api/start': refused(403, 'TOKEN_MISSING', 'no token', 'Open the link the console printed.'),
    })
    expect(page.the('[role=alert]', '').textContent).toContain('Open the link the console printed.')
  })
})

describe('a command the page names', () => {
  const toft = 'D:\\"my toft"\\run.bat --' // what the server says when a run script started it
  it('is typed as it works where the console was started', async () => {
    const page = await open('/', { '/api/start': { ...START, levels: [], selected: null, toft } })
    expect(page.the('main .card', 'There is no level to open').textContent).toContain(`${toft} tenant create NAME`)
    expect(page.text).toContain('in the folder you started the console in')
    close()
    const none = await open('/l/acme/runs', { '/api/start': { ...START, toft } })
    expect(none.text).toContain(`${toft} --tenant acme storage list`)
  })
  it('is plain where toft was typed plain', async () => {
    const page = await open('/', { '/api/start': { ...START, levels: [], selected: null } })
    expect(page.text).toContain('toft tenant create NAME')
    expect(page.text).not.toContain('in the folder')
  })
})

it('an address with nothing at it leads back', async () => {
  const page = await open('/l/acme/nonsense')
  expect(page.the('main', '').textContent).toContain('Nothing is at this address')
  await page.click(page.the('main a', 'Today'))
  expect(at()).toBe('/l/acme/today')
})

describe('an error in the page itself', () => {
  const RUNS = '/api/levels/acme/runs'
  const broken = [row('A', { operation: null })] // what no server answers: the row can't be drawn

  it('is shown, with what to do, and goes once another page opens', async () => {
    const page = await open('/l/acme/runs', { [RUNS]: { runs: broken, more: false } })
    const said = page.the('[role=alert]', 'PAGE_FAILED').textContent
    expect(said).toMatch(/How to fix:.*Reload the page/)
    await page.click(page.link('Vault'))
    expect(page.all('[role=alert]')).toEqual([])
    expect(page.threw()).toBeNull()
  })
  it('that comes with a later answer is not passed over either', async () => {
    let runs = [row('A')]
    const page = await open('/l/acme/runs', { [RUNS]: () => ({ runs, more: false }) })
    expect(page.all('[role=alert]')).toEqual([])
    runs = broken
    await later(5000)
    expect(page.the('[role=alert]', '').textContent).toContain('PAGE_FAILED')
    expect(page.threw()).toBeInstanceOf(TypeError)
  })
  it('outside its drawing is shown too', async () => {
    const page = await open('/l/acme/runs')
    window.dispatchEvent(new ErrorEvent('error', { error: new RangeError('x') }))
    await settled()
    expect(page.the('[role=alert]', '').textContent).toContain('PAGE_FAILED')
    expect(page.threw()).toBeInstanceOf(RangeError)
  })
})

describe('what could not be asked', () => {
  const RUNS = '/api/levels/acme/runs'
  const busy = refused(503, 'LEVEL_BUSY', 'acme is busy', 'Wait for its call to end.')

  it('is said once, with one way to ask it all again', async () => {
    let answer: unknown = busy
    const page = await open('/l/acme/runs', {
      [RUNS]: () => answer ?? { runs: [row('A')], more: false },
      [`${RUNS}/counts`]: () => answer ?? counts(1),
    })
    expect(page.all('[role=alert]')).toHaveLength(1)
    expect(page.all('button').filter((b) => b.textContent?.includes('Try again'))).toHaveLength(1)
    answer = null
    page.asked.length = 0
    await page.press('Alt+T')
    expect(page.of('/acme/runs')).toHaveLength(1)
    expect(page.of('/acme/runs/counts')).toHaveLength(2) // the header's, and the filters'
    expect(page.all('[role=alert]')).toEqual([])
  })
  it('is asked again soon when the level was busy, however long that took to say', async () => {
    let free = false
    const page = await open('/l/acme/runs', {
      [RUNS]: async () => {
        if (free) return { runs: [row('A')], more: false }
        await new Promise((done) => setTimeout(done, 30_000))
        return busy
      },
    })
    await later(30_000)
    expect(page.the('[role=alert]', 'acme is busy')).toBeTruthy()
    free = true
    await later(5000)
    expect(page.all('[role=alert]')).toEqual([])
    expect(page.link('db.query')).toBeTruthy()
  })
  it('is never old for long, though its last answer waited behind another call', async () => {
    let wait = 25_000
    const page = await open('/l/acme/runs', {
      [RUNS]: async () => {
        await new Promise((done) => setTimeout(done, wait))
        return { runs: [], more: false }
      },
    })
    await later(wait)
    wait = 0
    expect(page.of('/acme/runs')).toHaveLength(1)
    await later(15_000)
    expect(page.of('/acme/runs')).toHaveLength(2)
  })
  it('is said also when only the numbers beside a list are missing', async () => {
    const page = await open('/l/acme/runs', { [`${RUNS}/counts`]: refused(500, 'X', 'no counts', 'Look.') })
    expect(page.the('[role=alert]', 'no counts').textContent).toContain('Look.')
  })
})
