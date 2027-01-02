// Screen 25, Notebooks: a level's JupyterLab in the page, started when it is opened, and beside it
// the jobs of the notebook in front. JupyterLab's own page is made up here: what the script in it
// says is in lab.test.ts, and the real one was looked at in a browser (the PR says how).
import { afterEach, describe, expect, it, vi } from 'vitest'
import { show } from '../src/screens/notebooks/frames'
import { REAL } from './answers'
import { type Answers, close, later, open, refused, settled, type ShownPage, START } from './page'
import { widen } from './width'

afterEach(close)
const at = (level = 'acme') => `/api/levels/${level}`
const { running: RUNNING, none: NONE, silent: SILENT, stopped: STOPPED, beside: BESIDE, not_installed: NOT_INSTALLED } = REAL.notebooks
const TURNS = '\u202e' // it would turn round what is written after it
const PORT = { acme: 8701, borealis: 8702 } as Record<string, number>
const begun = (started: string) => ({ problems: [], asks: [], started })
const ended = (operation: string, more = {}) => ({ operation, ended: true, run_id: 'R', status: 'success', report: {}, errors: [], warnings: [], ...more })
const starts = (page: ShownPage, operation: string, level = 'acme') =>
  page.of(`${at(level)}/commands/${operation}/start`, 'POST').map(({ body }) => (body as { params: object }).params)

/** The console with a JupyterLab for each level: `on` are those that run. */
function levels({ on = [] as string[], jobs = {}, more = {} }: { on?: string[]; jobs?: object; more?: Answers } = {}) {
  const run = new Set(on)
  const server = (level: string) => (run.has(level) ? { ...RUNNING, server: { ...RUNNING.server, pid: PORT[level] ?? 1 } } : NONE)
  const answers: Answers = {}
  for (const level of ['acme', 'borealis', 'personal']) {
    Object.assign(answers, {
      [`${at(level)}/notebooks`]: () => server(level),
      [`${at(level)}/notebooks/beside`]: { ...BESIDE, session: null, jobs: [], others: [], ...jobs },
      [`POST ${at(level)}/commands/notebook.start/start`]: () => { run.add(level); return begun('S') },
      [`POST ${at(level)}/commands/notebook.stop/start`]: () => { run.delete(level); return begun('E') },
      [`${at(level)}/started/S`]: ended('notebook.start'),
      [`${at(level)}/started/E`]: ended('notebook.stop'),
    })
  }
  return { run, answers: { ...answers, ...more } }
}
const go = async (address = '/l/acme/notebooks', given = levels({ on: ['acme'] })) => {
  const page = await open(address, given.answers)
  await vi.dynamicImportSettled()
  await settled()
  return page
}

const frames = (page: ShownPage) => page.all<HTMLIFrameElement>('iframe.lab')
const shows = (frame: HTMLIFrameElement | undefined) => !!frame?.classList.contains('is-shown') && !frame.inert
/** JupyterLab's page in the frame of `level`, as this page finds it: what it was told, and `says`. */
/** JupyterLab's own frame, in the console's small page around it. A browser gives it the keyboard
 * when it is not the one with the focus in that page: it still is when the reader went elsewhere. */
function innerFrame(src: string) {
  const one = { src, focused: false, took: 0, contentWindow: { postMessage: vi.fn() }, blur() { one.focused = false }, focus: vi.fn(() => { if (!one.focused) one.took += 1; one.focused = true }) }
  return one
}
function lab(page: ShownPage, level = 'acme') {
  const frame = frames(page).find(({ src }) => src.endsWith(`/lab/${level}`))
  if (!frame) throw new Error(`no JupyterLab for ${level}: ${page.text}`)
  const origin = `http://127.0.0.1:${PORT[level]}`
  const known = frame.contentDocument?.querySelector('iframe') as unknown as ReturnType<typeof innerFrame> | null | undefined
  const inner = known ?? innerFrame(`${origin}/lab`)
  if (!known) Object.defineProperty(frame, 'contentDocument', { configurable: true, value: { querySelector: () => inner } })
  const says = async (said: object | null, from = origin, source: unknown = inner.contentWindow) => {
    const event = new Event('message')
    Object.assign(event, { data: said && { toft: 'lab', ...said }, origin: from, source })
    window.dispatchEvent(event)
    await settled()
  }
  const told = () => inner.contentWindow.postMessage.mock.calls.map(([message, to]) => ({ ...(message as object), to }))
  return { frame, inner, says, told, origin }
}
const card = (page: ShownPage, name: string) => page.the('.beside-lab > .card', name)
const confirm = async (page: ShownPage, keys = 'Enter') => {
  await later(500) // the question takes no key before
  await page.press(keys, page.the('[role=alertdialog]', ''))
}

it('is out of reach under the menu, where that is a drawer: it lies over the page, and is no part of it', async () => {
  widen(800)
  const page = await go()
  const within = () => frames(page)[0]?.closest('[inert]') !== null
  expect([frames(page).length, within()]).toEqual([1, false])
  await page.press('Ctrl+\\')
  expect([page.all('[role=dialog]').length, within()]).toEqual([1, true])
  await page.press('Escape')
  expect(within()).toBe(false)
})

// -- a notebook that a page has made ----------------------------------------------------------------

describe('a notebook that was made for its reader', () => {
  const opens = (page: ShownPage) => lab(page).told().filter((said) => 'open' in said).map((said) => (said as { open?: string }).open)
  const make = (level = 'acme') => { show(level, 'orders.ipynb') }

  it('is opened as soon as JupyterLab’s page is there, and again when that loads anew before it said so', async () => {
    const page = await go()
    make()
    expect(opens(page)).toEqual([])
    await lab(page).says({ unsaved: [], notebook: null })
    await lab(page).says({ unsaved: [], notebook: null })
    expect(opens(page)).toEqual(['orders.ipynb', 'orders.ipynb'])
    await lab(page).says({ opened: 'orders.ipynb' })
    await lab(page).says({ unsaved: [], notebook: 'orders.ipynb' })
    expect(opens(page)).toHaveLength(2)
    make()
    expect(opens(page)).toHaveLength(3) // it is there by now
  })
  it('starts one that is not running, also one that was stopped, and says what opens in it', async () => {
    let done: (value: object) => void = () => undefined
    const { run, answers } = levels({ more: { [`${at()}/started/S`]: () => new Promise<object>((ok) => { done = ok }) } })
    const page = await open('/l/acme/storage', { ...answers, [`${at()}/notebooks`]: () => (run.has('acme') ? RUNNING : STOPPED) })
    make()
    await page.click(page.the('nav a', 'Notebooks'))
    await vi.dynamicImportSettled()
    await settled()
    expect(starts(page, 'notebook.start')).toEqual([{}])
    expect(page.text).toContain('It takes some seconds, and opens here, with orders.ipynb.')
    done(ended('notebook.start'))
    await later(100)
    await lab(page).says({ unsaved: [], notebook: null })
    expect(opens(page)).toEqual(['orders.ipynb'])
  })
  it('that JupyterLab did not open is said, with where it is', async () => {
    const page = await go()
    make()
    await lab(page).says({ unsaved: [], notebook: null })
    await lab(page).says({ notOpened: 'another.ipynb' }) // what runs in there may say anything
    expect(page.text).not.toContain('did not open')
    await lab(page).says({ notOpened: 'orders.ipynb' })
    expect(page.the('.lab-ended', '').textContent).toContain('JupyterLab did not open orders.ipynb')
    make()
    await settled()
    expect(page.all('.lab-ended')).toEqual([])
  })
  it('is there without JupyterLab, and the page says so', async () => {
    const page = await open('/l/acme/storage', { ...levels().answers, [`${at()}/notebooks`]: refused(503, 'NOT_INSTALLED', NOT_INSTALLED.error.message, NOT_INSTALLED.error.hint ?? '') })
    make()
    await page.click(page.the('nav a', 'Notebooks'))
    await vi.dynamicImportSettled()
    await settled()
    expect(page.the('.error', 'NOT_INSTALLED').textContent).toContain('notebooks/orders.ipynb is made, and opens here then.')
    expect(starts(page, 'notebook.start')).toEqual([])
  })
})

// -- it starts, and is reused ------------------------------------------------------------------------

describe('opening it', () => {
  it('starts the level’s JupyterLab when none runs, once, and shows it', async () => {
    let done: (value: object) => void = () => undefined
    const { answers } = levels({ more: { [`${at()}/started/S`]: () => new Promise<object>((ok) => { done = ok }) } })
    const page = await go('/l/acme/notebooks', { run: new Set(), answers })
    expect(starts(page, 'notebook.start')).toEqual([{}])
    expect(page.text).toContain('Starting JupyterLab for acme')
    await later(6000) // asked again meanwhile
    expect(starts(page, 'notebook.start')).toHaveLength(1)
    done(ended('notebook.start'))
    await settled()
    expect(frames(page).map(({ src }) => new URL(src).pathname)).toEqual(['/lab/acme'])
    expect(shows(frames(page)[0])).toBe(true)
    expect(page.text).toContain('rooted at the notebooks scope')
    expect(page.text).toContain('locked to acme')
  })
  it('is not started twice when it is left and opened again meanwhile', async () => {
    let done: (value: object) => void = () => undefined
    const { answers } = levels({ more: { [`${at()}/notebooks`]: NONE, [`${at()}/started/S`]: () => new Promise<object>((ok) => { done = ok }) } })
    const page = await go('/l/acme/notebooks', { run: new Set(), answers })
    await page.click(page.the('nav a', 'Runs and jobs'))
    await page.click(page.the('nav a', 'Notebooks'))
    await vi.dynamicImportSettled()
    await settled()
    expect(page.text).toContain('Starting JupyterLab for acme')
    page.answers[`${at()}/notebooks`] = RUNNING
    done(ended('notebook.start'))
    await settled()
    expect(starts(page, 'notebook.start')).toHaveLength(1)
    expect(frames(page)).toHaveLength(1)
  })
  it('uses the one that runs, and says since when', async () => {
    const page = await go()
    expect(starts(page, 'notebook.start')).toEqual([])
    expect(frames(page)).toHaveLength(1)
    expect(page.text).toMatch(/JupyterLab for acme · running since today \d\d:12/)
  })
  it('starts none that was stopped, however often it is opened, until the reader says so', async () => {
    const { answers } = levels({ more: { [`${at()}/notebooks`]: STOPPED } })
    const page = await go('/l/acme/notebooks', { run: new Set(), answers })
    expect(page.text).toContain('JupyterLab is not running for acme')
    await later(6000)
    expect(starts(page, 'notebook.start')).toEqual([])
    page.answers[`${at()}/notebooks`] = RUNNING
    await page.press('Alt+S')
    await settled()
    expect(starts(page, 'notebook.start')).toHaveLength(1)
    expect(frames(page)).toHaveLength(1)
  })
  it('of a tenant that is archived starts nothing, and says why', async () => {
    const { answers } = levels()
    const archived = { ...START, levels: START.levels.map((one) => (one.name === 'acme' ? { ...one, status: 'archived' } : one)) }
    const page = await go('/l/acme/notebooks', { run: new Set(), answers: { ...answers, '/api/start': archived } })
    expect(starts(page, 'notebook.start')).toEqual([])
    expect(page.button('Start JupyterLab').textContent).toContain('toft tenant unarchive acme')
    await page.press('Alt+S')
    expect(starts(page, 'notebook.start')).toEqual([])
  })
  it('without JupyterLab says so, with the command that installs it, and starts nothing', async () => {
    const page = await go('/l/acme/notebooks', levels({ more: { [`${at()}/notebooks`]: refused(422, 'NOT_INSTALLED', NOT_INSTALLED.error.message, NOT_INSTALLED.error.hint ?? '') } }))
    expect(page.the('[role=alert]', '').textContent).toMatch(/NOT_INSTALLED.*uv sync --all-packages --extra all/s)
    expect(page.all('[role=alert]')).toHaveLength(1)
    expect(starts(page, 'notebook.start')).toEqual([])
    expect(frames(page)).toEqual([])
  })
  it('that fails says why, and tries again only when it is asked to', async () => {
    const slow = { [`${at()}/started/S`]: ended('notebook.start', { status: 'failed', errors: [{ code: 'NOTEBOOK_SLOW', message: 'it did not answer', hint: 'Try again.', field: null }] }) }
    const { answers } = levels({ more: { ...slow, [`${at()}/notebooks`]: NONE } })
    const page = await go('/l/acme/notebooks', { run: new Set(), answers })
    expect(page.the('[role=alert]', '').textContent).toContain('NOTEBOOK_SLOW')
    await later(20_000)
    expect(starts(page, 'notebook.start')).toHaveLength(1)
    page.answers[`${at()}/started/S`] = ended('notebook.start')
    page.answers[`${at()}/notebooks`] = RUNNING
    await page.press('Alt+S')
    await settled()
    expect(starts(page, 'notebook.start')).toHaveLength(2)
    expect(page.all('[role=alert]')).toEqual([])
    expect(frames(page)).toHaveLength(1)
  })
})

// -- it ends -----------------------------------------------------------------------------------------

describe('stopping it', () => {
  it('asks first, stops it, and starts no other by itself', async () => {
    const page = await go()
    await page.press('Alt+P')
    expect(page.the('[role=alertdialog]', '').textContent).toMatch(/Stop JupyterLab for acme\?.*kernel/s)
    expect(starts(page, 'notebook.stop')).toEqual([])
    await confirm(page)
    await settled()
    expect(starts(page, 'notebook.stop')).toEqual([{}])
    expect(frames(page)).toEqual([])
    expect(page.text).toContain('JupyterLab is not running for acme')
    expect(document.activeElement?.textContent).toBe('Notebooks') // the button that had it is gone
    await later(20_000)
    expect(starts(page, 'notebook.start')).toEqual([])
    page.button('Start JupyterLab').focus()
    await page.press('Alt+S', page.button('Start JupyterLab'))
    await settled()
    expect(document.activeElement?.textContent).toBe('Notebooks')
    expect(starts(page, 'notebook.start')).toHaveLength(1)
    expect(frames(page)).toHaveLength(1)
  })
  it('has it save first, and names what it can’t before it is lost', async () => {
    const page = await go()
    const { says, told, origin } = lab(page)
    await says({ notebook: 'a.ipynb', unsaved: ['a.ipynb', 'q3/b.ipynb'] })
    await page.press('Alt+P')
    expect(page.the('[role=alertdialog]', '').textContent).toMatch(/a\.ipynb.*q3\/b\.ipynb/s)
    await confirm(page)
    expect(starts(page, 'notebook.stop')).toEqual([])
    const [asked] = told()
    expect(asked).toMatchObject({ toft: 'console', to: origin })
    await says({ saved: (asked as unknown as { save: number }).save, left: ['q3/b.ipynb'] })
    const question = page.the('[role=alertdialog]', '').textContent ?? ''
    expect(question).toContain('q3/b.ipynb')
    expect(question).not.toContain('a.ipynb,')
    await confirm(page, 'Enter') // the second yes is another key
    expect(starts(page, 'notebook.stop')).toEqual([])
    await page.press('Alt+Y', page.the('[role=alertdialog]', ''))
    await settled()
    expect(starts(page, 'notebook.stop')).toEqual([{}])
    expect(frames(page)).toEqual([]) // it was said that it is lost
    expect(page.text).not.toContain('JupyterLab has ended')
  })
  it('goes on when all is saved, and asks again when JupyterLab says nothing for a while', async () => {
    const page = await go()
    const { says, told } = lab(page)
    await says({ notebook: 'a.ipynb', unsaved: ['a.ipynb'] })
    await page.press('Alt+P')
    await confirm(page)
    await later(11_000)
    expect(page.the('[role=alertdialog]', '').textContent).toContain('a.ipynb')
    await page.press('Escape', page.the('[role=alertdialog]', ''))
    await page.press('Alt+P')
    await confirm(page)
    await says({ saved: (told().at(-1) as unknown as { save: number }).save, left: [] })
    await settled()
    expect(starts(page, 'notebook.stop')).toEqual([{}])
  })
  it('says why it could not, and what it left', async () => {
    const refusal = { code: 'NOTEBOOK_SILENT', message: 'JupyterLab runs for acme (process 77) and does not answer now', hint: 'Wait a moment.', field: null }
    const page = await go('/l/acme/notebooks', levels({ on: ['acme'], more: { [`${at()}/notebooks`]: RUNNING, [`${at()}/started/E`]: ended('notebook.stop', { status: 'failed', errors: [refusal] }) } }))
    await page.press('Alt+P')
    await confirm(page)
    await settled()
    expect(page.the('[role=alert]', '').textContent).toMatch(/NOTEBOOK_SILENT.*process 77.*Wait a moment\./s)
    page.answers[`${at()}/started/E`] = ended('notebook.stop', { report: { note: 'its temp folder is in use' } })
    await page.press('Alt+P')
    await confirm(page)
    await settled()
    expect(page.all('[role=alert]')).toEqual([])
    expect(page.the('.notice', 'Stopped JupyterLab').textContent).toContain('its temp folder is in use')
  })
  it('gives the focus back when it is not done', async () => {
    const page = await go()
    ;(document.activeElement as HTMLElement | null)?.blur()
    await page.press('Alt+P')
    await later(500)
    await page.press('Escape', page.the('[role=alertdialog]', ''))
    expect(document.activeElement).toBe(page.button('Stop'))
  })
})

describe('one that gives no answer now', () => {
  it('keeps its page, says so, and is not started again: it goes on once it answers', async () => {
    const page = await go()
    const { frame } = lab(page)
    page.answers[`${at()}/notebooks`] = { ...SILENT, server: { ...SILENT.server, pid: PORT.acme } }
    await later(6000)
    expect(page.the('[role=status]', 'does not answer').textContent).toMatch(/JupyterLab for acme does not answer now.*process 8701/)
    expect(frames(page)).toEqual([frame])
    expect(shows(frame)).toBe(true)
    page.answers[`${at()}/notebooks`] = { ...RUNNING, server: { ...RUNNING.server, pid: PORT.acme } }
    await later(6000)
    expect(page.text).not.toContain('does not answer now')
    expect(frames(page)).toEqual([frame])
    expect(starts(page, 'notebook.start')).toEqual([])
  })
  it('is found so when the screen is opened, and can be stopped', async () => {
    const page = await go('/l/acme/notebooks', levels({ on: ['acme'], more: { [`${at()}/notebooks`]: SILENT } }))
    expect(page.text).toContain('does not answer now')
    expect(starts(page, 'notebook.start')).toEqual([])
    await page.press('Alt+P')
    await confirm(page)
    await settled()
    expect(starts(page, 'notebook.stop')).toEqual([{}])
  })
})
describe('without the console', () => {
  const gone = () => { throw new TypeError('Failed to fetch') }
  it('it says that what is not saved can’t be saved now, and stays in this tab', async () => {
    const page = await go()
    const { frame, says } = lab(page)
    await says({ notebook: 'a.ipynb', unsaved: ['a.ipynb'] })
    page.answers[`${at()}/notebooks`] = gone
    await later(6000)
    const said = page.the('.lab-ended', '').textContent
    expect(said).toMatch(/has stopped.*can’t be saved.*a\.ipynb.*stays in this tab/s)
    expect(frames(page)).toEqual([frame])
    page.answers[`${at()}/notebooks`] = { ...RUNNING, server: { ...RUNNING.server, pid: PORT.acme } }
    await later(16_000)
    expect(page.all('.lab-ended')).toEqual([])
  })
  it('and once it was started again, JupyterLab’s page shows anew, but for one with something not saved', async () => {
    const page = await go()
    const { frame, says } = lab(page)
    const again = (console: string) => ({ ...RUNNING, server: { ...RUNNING.server, pid: PORT.acme }, console })
    page.answers[`${at()}/notebooks`] = again('later')
    await later(6000)
    expect(frames(page)).toHaveLength(1)
    expect(frames(page)[0]).not.toBe(frame) // its address is gone
    const now = lab(page)
    await now.says({ notebook: 'a.ipynb', unsaved: ['a.ipynb'] })
    page.answers[`${at()}/notebooks`] = again('later still')
    await later(12_000)
    expect(frames(page)).toEqual([now.frame])
    expect(page.the('.lab-ended', '').textContent).toMatch(/was started again.*can’t be saved.*a\.ipynb.*Copy it.*reload this tab/s)
    await says({ notebook: 'a.ipynb', unsaved: [] }) // of the frame that is gone
    expect(frames(page)).toEqual([now.frame])
  })
  it('it says nothing of that when all is saved', async () => {
    const page = await go()
    page.answers[`${at()}/notebooks`] = gone
    await later(6000)
    expect(page.all('.lab-ended')).toEqual([])
  })
})

it('one that ended by itself is not started again unasked, and its page goes', async () => {
  const given = levels({ on: ['acme'] })
  const page = await go('/l/acme/notebooks', given)
  given.run.clear()
  await later(6000)
  expect(frames(page)).toEqual([])
  expect(page.text).toContain('JupyterLab is not running for acme')
  expect(starts(page, 'notebook.start')).toEqual([])
})
it('one that ended with something not saved keeps its page, which goes on with the next', async () => {
  const given = levels({ on: ['acme'] })
  const page = await go('/l/acme/notebooks', given)
  const { frame, says } = lab(page)
  await says({ notebook: 'a.ipynb', unsaved: ['a.ipynb'] })
  given.run.clear()
  await later(6000)
  expect(frames(page)).toEqual([frame])
  expect(page.text).toMatch(/JupyterLab has ended.*a\.ipynb/)
  expect(page.text).toMatch(/Start it again.*save it there/)
  page.answers[`${at()}/notebooks`] = { ...RUNNING, server: { ...RUNNING.server, pid: 999 } }
  await page.press('Alt+S')
  await settled()
  expect(starts(page, 'notebook.start')).toHaveLength(1)
  expect(frames(page)).toEqual([frame])
  expect(page.text).not.toContain('JupyterLab has ended')
})
it('another one that was started meanwhile gets a page of its own', async () => {
  const page = await go()
  const { frame } = lab(page)
  page.answers[`${at()}/notebooks`] = { ...RUNNING, server: { ...RUNNING.server, pid: 999 } }
  await later(6000)
  expect(frames(page)).toHaveLength(1)
  expect(frames(page)[0]).not.toBe(frame)
})

// -- a level's is its own ----------------------------------------------------------------------------

it('each level shows its own, and one that is left stays as it is, out of sight and reach', async () => {
  const given = levels({ on: ['acme', 'borealis'] })
  const page = await go('/l/acme/notebooks', given)
  const { frame: acme } = lab(page)
  await page.press('Alt+3')
  const { frame: borealis } = lab(page, 'borealis')
  expect(page.text).toContain('locked to borealis')
  expect([shows(acme), shows(borealis)]).toEqual([false, true])
  expect([acme.inert, borealis.inert]).toEqual([true, false])
  await page.click(page.the('nav a', 'Runs and jobs'))
  expect([shows(acme), shows(borealis)]).toEqual([false, false])
  expect(acme.isConnected).toBe(true)
  await page.press('Alt+2')
  await page.click(page.the('nav a', 'Notebooks'))
  await vi.dynamicImportSettled()
  await settled()
  expect([shows(acme), shows(borealis)]).toEqual([true, false])
  expect(frames(page)).toEqual([acme, borealis]) // neither was loaded anew
})
it('lies where its place is, also once that moves, and is not looked for in every picture', async () => {
  const page = await go()
  const { frame } = lab(page)
  expect(frame.getAttribute('referrerpolicy')).toBe('no-referrer')
  expect(frame.getAttribute('tabindex')).toBe('-1') // its place is in the order of Tab
  const place = page.the('.lab-place', '')
  let [top, asked] = [100, 0]
  place.getBoundingClientRect = () => { asked += 1; return new DOMRect(20, top, 640, 480) }
  await later(1000)
  expect([frame.style.left, frame.style.top, frame.style.width, frame.style.height]).toEqual(['20px', '100px', '640px', '480px'])
  expect(asked).toBeLessThanOrEqual(5)
  top = 160 // something came above it
  await later(300)
  expect(frame.style.top).toBe('160px')
  top = 130
  place.dispatchEvent(new Event('scroll')) // at once: the reader sees it move
  expect(frame.style.top).toBe('130px')
  await page.click(page.the('nav a', 'Runs and jobs'))
  asked = 0
  await later(1000)
  window.dispatchEvent(new Event('scroll'))
  expect(asked).toBe(0)
})
it('names what is not saved as they are written, and no more than a page can say', async () => {
  const page = await go()
  await lab(page).says({ notebook: null, unsaved: [`${TURNS}a.ipynb`, 'x'.repeat(5000), ...Array.from({ length: 500 }, (_, n) => `n${n}.ipynb`)] })
  await page.press('Alt+P')
  const said = page.the('[role=alertdialog]', '').textContent ?? ''
  expect(said).not.toContain(TURNS)
  expect(said).toContain('n197.ipynb')
  expect(said).not.toContain('n198.ipynb')
  expect(said).toContain('x'.repeat(1000))
  expect(said).not.toContain('x'.repeat(1001))
})
it('beside itself it shows on one side, and on the other when that is asked', async () => {
  const page = await go()
  const { frame } = lab(page)
  await page.press('Alt+J')
  await settled()
  const [side] = page.all('.beside-page')
  expect(side?.textContent).toContain('JupyterLab shows on the other side')
  await page.click(page.button('Show it here'))
  expect(page.the('main', '').textContent).toContain('JupyterLab shows on the other side')
  expect(side?.textContent).not.toContain('JupyterLab shows on the other side')
  await page.click(page.button('Close this side'))
  expect(page.text).not.toContain('JupyterLab shows on the other side')
  expect(frames(page)).toEqual([frame])
  expect(shows(frame)).toBe(true)
})
it('the browser asks before the page goes with something not saved, in any level', async () => {
  const page = await go('/l/acme/notebooks', levels({ on: ['acme', 'borealis'] }))
  const goes = () => { const event = new Event('beforeunload', { cancelable: true }); window.dispatchEvent(event); return !event.defaultPrevented }
  const { says } = lab(page)
  expect(goes()).toBe(true)
  await says({ notebook: null, unsaved: ['a.ipynb'] })
  await page.press('Alt+3')
  expect(goes()).toBe(false)
  await says({ notebook: null, unsaved: [] })
  expect(goes()).toBe(true)
})

// -- the keyboard ------------------------------------------------------------------------------------

describe('the keyboard', () => {
  it('goes into JupyterLab with Alt+E, and out of it to its jobs', async () => {
    const page = await go()
    const { inner, says, told } = lab(page)
    await page.press('Alt+E')
    expect(inner.focus).toHaveBeenCalledTimes(1)
    expect(told()).toEqual([expect.objectContaining({ toft: 'console', focus: true })])
    await says({ keys: 'Alt+E' })
    expect(document.activeElement?.textContent).toContain('Jobs')
    expect(inner.focus).toHaveBeenCalledTimes(1)
    await page.press('Alt+E')
    expect(inner.took).toBe(2)
  })
  it('has the console’s keys in there too: Ctrl+K searches, and the notebook has the focus again after it', async () => {
    const page = await go()
    const { inner, says } = lab(page)
    await says({ keys: 'Ctrl+K' })
    expect(page.all('dialog.palette')).toHaveLength(1)
    expect(inner.focus).not.toHaveBeenCalled()
    await page.press('Escape')
    expect(page.all('dialog.palette')).toEqual([])
    expect(inner.focus).toHaveBeenCalledTimes(1)
  })
  it('F1 in there shows its own keys and the console’s that work in it, and the notebook goes on after', async () => {
    const page = await go()
    const { inner, says } = lab(page)
    page.all('iframe')[0]?.focus()
    await says({ keys: 'F1' })
    expect(page.all('.key-sheet li').map((line) => line.textContent)).toEqual([
      'In and out of JupyterLabAltE', 'JupyterLab’s own keysCtrlShiftH', 'Search and commandsCtrlK', 'CaptureCtrlShiftSpace', 'Change the levelAlt1to3', 'These keysF1',
    ])
    await page.press('F1')
    expect(page.all('dialog')).toEqual([])
    expect(inner.focus).toHaveBeenCalledTimes(1)
  })
  it('Alt+3 goes to the third level; a key that does nothing now leaves the notebook the focus', async () => {
    const page = await go('/l/acme/notebooks', levels({ on: ['acme', 'borealis'] }))
    const { inner, says } = lab(page)
    await says({ keys: 'Alt+7' }) // there are three
    expect(inner.focus).toHaveBeenCalledTimes(1)
    await says({ keys: 'Alt+3' })
    expect(window.location.pathname).toBe('/l/borealis/notebooks')
  })
  it('takes no other key from a notebook, and nothing from another page', async () => {
    const page = await go()
    const { inner, says } = lab(page)
    for (const keys of ['Alt+P', 'Alt+S', 'Escape', 'Enter', 'constructor', '__proto__', 7]) await says({ keys })
    await says({ keys: 'Ctrl+K' }, 'http://127.0.0.1:8702')
    await says({ keys: 'Ctrl+K' }, undefined, {})
    await says(null)
    await says({ unsaved: 'a.ipynb', notebook: 7 })
    await says({ unsaved: [7, null], notebook: {} })
    expect(page.all('dialog')).toEqual([])
    expect(inner.focus).not.toHaveBeenCalled()
    expect(page.of('/notebooks/beside').every(({ query }) => !query.notebook)).toBe(true)
    expect(page.threw()).toBeNull()
  })
})

// -- beside it ---------------------------------------------------------------------------------------

describe('beside it', () => {
  const [RUN, CANCELLED] = BESIDE.jobs as [typeof BESIDE.jobs[0], typeof BESIDE.jobs[0]]
  const jobs = { ...BESIDE, jobs: [{ ...RUN, about: `${TURNS}sales.<b>orders</b>`, started_at: '2026-12-22T14:58:55+00:00' }, CANCELLED] }

  it('are the jobs of the notebook in front, as they run, and the level’s other open sessions', async () => {
    const page = await go('/l/acme/notebooks', levels({ on: ['acme'], jobs: { ...jobs, more_others: 3 } }))
    await lab(page).says({ notebook: 'q3/orders.ipynb', unsaved: [] })
    expect(page.of('/notebooks/beside').at(-1)?.query).toEqual({ notebook: 'q3/orders.ipynb' })
    const [first, second] = page.all('.job')
    expect(first?.textContent).toMatch(/echo\.register.*running.*1m05s.*sales\.<b>orders<\/b>/s)
    expect(first?.textContent).not.toContain(TURNS)
    expect(second?.textContent).toMatch(/cancelled.*7s/s)
    await later(3000)
    expect(page.all('.job')[0]?.textContent).toContain('1m08s')
    expect(page.all('.job a').map((link) => link.getAttribute('href'))).toEqual([RUN, CANCELLED].map(({ run_id }) => `/l/acme/runs/${run_id}`))
    const others = card(page, 'Other open sessions in acme').textContent ?? ''
    expect(others).toContain('load <b>2.ipynb')
    expect(others).toContain('3 more')
    expect(page.link('All sessions and jobs').getAttribute('href')).toBe('/l/acme/sessions')
    expect(page.asked.filter(({ method }) => method === 'POST').map(({ path }) => path)).toEqual(['/api/levels/acme/pages/visit']) // that it was open, which is no run
  })
  it('one that runs is cancelled once that is confirmed', async () => {
    const page = await go('/l/acme/notebooks', levels({ on: ['acme'], jobs, more: { [`POST ${at()}/runs/${RUN.run_id}/cancel`]: { run_id: RUN.run_id, operation: RUN.operation, status: 'cancelled' } } }))
    await lab(page).says({ notebook: 'q3/orders.ipynb', unsaved: [] })
    await page.press('Alt+C')
    expect(page.the('[role=alertdialog]', '').textContent).toContain('Cancel echo.register?')
    expect(page.of('/cancel', 'POST')).toEqual([])
    await confirm(page)
    expect(page.of('/cancel', 'POST')).toHaveLength(1)
    expect(page.the('.notice', '').textContent).toContain('Cancelled echo.register')
    expect(document.activeElement?.textContent).toBe('Open the run and its log') // the button may be gone
  })
  it('one that is not cancelled after all has the focus where it was', async () => {
    const page = await go('/l/acme/notebooks', levels({ on: ['acme'], jobs }))
    await lab(page).says({ notebook: 'q3/orders.ipynb', unsaved: [] })
    const cancel = page.the('.job button', 'Cancel')
    cancel.focus()
    await page.click(cancel)
    await later(500)
    await page.press('Escape', page.the('[role=alertdialog]', ''))
    expect(document.activeElement).toBe(page.the('.job button', 'Cancel'))
  })
  it('of two that run the first has the key, and the question goes when its job has ended', async () => {
    const second = { ...RUN, run_id: 'SECOND' }
    const { answers } = levels({ on: ['acme'], jobs: { ...jobs, jobs: [RUN, second] } })
    const page = await go('/l/acme/notebooks', { run: new Set(), answers })
    await lab(page).says({ notebook: 'q3/orders.ipynb', unsaved: [] })
    expect(page.all('.job [aria-keyshortcuts="Alt+C"]')).toHaveLength(1)
    await page.press('Alt+C')
    const asked = page.of('/notebooks/beside').length
    page.answers[`${at()}/notebooks/beside`] = { ...jobs, jobs: [{ ...RUN, status: 'success', finished_at: RUN.started_at }, second] }
    await later(4200) // while one runs it is asked every two seconds
    expect(page.of('/notebooks/beside').length - asked).toBe(2)
    expect(page.all('[role=alertdialog]')).toEqual([])
    expect(document.activeElement?.textContent).toContain('Jobs') // not nowhere
  })
  it('its clock stops when the screen is left', async () => {
    const page = await go('/l/acme/runs')
    const [made, cleared] = [vi.spyOn(window, 'setInterval'), vi.spyOn(window, 'clearInterval')]
    await page.click(page.the('nav a', 'Notebooks'))
    await settled()
    const clocks = made.mock.results.flatMap(({ value }, n) => (made.mock.calls[n]?.[1] === 1000 ? [value as unknown] : []))
    expect(clocks).toHaveLength(1)
    await page.click(page.the('nav a', 'Runs and jobs'))
    expect(cleared.mock.calls.map(([one]) => one as unknown)).toEqual(expect.arrayContaining(clocks))
  })
  it('says what opens a session, or that no notebook is open, and nothing of either before the answer', async () => {
    let answer: (value: object) => void = () => undefined
    const page = await go('/l/acme/notebooks', levels({ on: ['acme'], more: { [`${at()}/notebooks/beside`]: () => new Promise<object>((ok) => { answer = ok }) } }))
    const said = () => card(page, 'Jobs of this notebook').textContent
    expect(said()).toContain('Asking')
    answer({ ...BESIDE, session: null, jobs: [], others: [] })
    await settled()
    expect(said()).toContain('Open a notebook: its session and jobs show here.')
    await lab(page).says({ notebook: 'new.ipynb', unsaved: [] })
    expect(said()).toContain('Asking')
    answer({ ...BESIDE, session: null, jobs: [], others: [] })
    await settled()
    expect(said()).toMatch(/new\.ipynb has no session yet.*toft\.init\(\)/s)
  })
  it('a session with no job says what starts one, and is finished as on Runs and jobs', async () => {
    const token = BESIDE.session?.token
    const page = await go('/l/acme/notebooks', levels({ on: ['acme'], jobs: { ...BESIDE, jobs: [] }, more: { [`POST ${at()}/sessions/${token}/finish`]: refused(409, 'SESSION_LIVE', 'it is open in a live process', 'Close it where it runs.') } }))
    await lab(page).says({ notebook: 'q3/orders.ipynb', unsaved: [] })
    expect(card(page, 'Jobs of this notebook').textContent).toMatch(/dev.*No jobs yet\./s)
    expect(card(page, 'Jobs of this notebook').textContent).toMatch(/Expires(today|tomorrow) \d\d:00, 11h00m left/)
    await page.click(page.button('Finish session now'))
    const { textContent: asks } = page.the('[role=alertdialog]', '')
    expect(asks).toContain('Only a session whose process is gone is finished')
    expect(asks).toContain(BESIDE.session?.jobs.length ? 'Its running jobs go on' : 'It has no running job')
    await confirm(page)
    expect(page.of(`/sessions/${token}/finish`, 'POST')).toHaveLength(1)
    expect(page.the('.notice', '').textContent).toContain('Close it where it runs.')
  })
  it('an answer for the notebook that was in front before is dropped', async () => {
    const waits: Record<string, (value: object) => void> = {}
    const page = await go('/l/acme/notebooks', levels({ on: ['acme'], more: { [`${at()}/notebooks/beside`]: ({ query }: { query: Record<string, string> }) => new Promise<object>((ok) => { waits[query.notebook ?? ''] = ok }) } }))
    await lab(page).says({ notebook: 'a.ipynb', unsaved: [] })
    await lab(page).says({ notebook: 'b.ipynb', unsaved: [] })
    waits['b.ipynb']?.({ ...BESIDE, session: null, jobs: [], others: [] })
    waits['a.ipynb']?.(BESIDE)
    await settled()
    expect(card(page, 'Jobs of this notebook').textContent).toContain('b.ipynb has no session yet')
    expect(page.all('.job')).toEqual([])
  })
})

// -- VS Code, and Global -----------------------------------------------------------------------------

it('opens the folder in VS Code, and says NOT_INSTALLED with its fix without the `code` command', async () => {
  const open_ = `POST ${at()}/commands/notebook.open/start`
  const none = ended('notebook.open', { status: 'failed', errors: [{ code: 'NOT_INSTALLED', message: 'VS Code’s `code` command is not installed in main', hint: 'Install VS Code', field: null }] })
  const page = await go('/l/acme/notebooks', levels({ on: ['acme'], more: { [open_]: begun('V'), [`${at()}/started/V`]: none } }))
  await page.press('Alt+O')
  await settled()
  expect(starts(page, 'notebook.open')).toEqual([{ vscode: true }])
  expect(page.the('[role=alert]', '').textContent).toMatch(/NOT_INSTALLED.*Install VS Code/s)
  page.answers[`${at()}/started/V`] = ended('notebook.open', { warnings: [{ code: 'NO_KERNEL', message: 'VS Code asks for a kernel', hint: null, field: null }] })
  await page.press('Alt+O')
  await settled()
  expect(page.all('[role=alert]')).toEqual([])
  expect(page.text).toContain('notebooks scope opens in VS Code')
  expect(page.text).toContain('VS Code asks for a kernel')
})
it('Global has none: it says what each level’s does, and leads there', async () => {
  const page = await go('/global/notebooks', levels({ on: ['acme'] }))
  expect(page.text).toContain('Notebooks run in one level')
  expect(page.the('main a', 'acme').textContent).toContain('running since')
  expect(page.the('main a', 'borealis').textContent).toContain('not running')
  expect(page.the('main a', 'acme').getAttribute('href')).toBe('/l/acme/notebooks')
  expect(page.asked.filter(({ method }) => method === 'POST')).toEqual([])
})
