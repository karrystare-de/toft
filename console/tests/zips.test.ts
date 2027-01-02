// "Get as zip" on Tools: a kit for another computer, on its page and in the list of tools.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { midnight } from '../src/time'
import { formOf, REAL } from './answers'
import { type Answers, close, goTo, later, level, open, refused, settled, START } from './page'
import { aZip, saves, Zips } from './zipping'

const LEVEL = '/api/levels/acme'
const KIT = '/l/acme/commands/toolkit.csvdoctor'
const LIST = '/l/acme/tools?of=kits'
const ARCHIVED = { '/api/start': { ...START, levels: [level('acme', 2, 'blue', { status: 'archived', current: true })] } }
type Page = Awaited<ReturnType<typeof open>>
let got: [address: string, name: string][] = []
let copied: string[] = []
beforeEach(() => {
  got = saves()
  copied = []
  vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText: async (text: string) => void copied.push(text) } })
})
afterEach(() => { close(); vi.restoreAllMocks() })

/** With the form of a real operation: what a kit's own asks for is nothing to these. */
const forms: Answers = Object.fromEntries(['csvdoctor', 'jsonflatten', 'xmltable'].map((kit) => [`${LEVEL}/commands/toolkit.${kit}`, { ...formOf('storage.create'), operation: `toolkit.${kit}` }]))
const all = (zips: Zips, more: Answers = {}): Answers => ({ [`${LEVEL}/tools`]: REAL.tools.list, ...forms, ...zips.answers, ...more })
const show = (zips = new Zips(), address = KIT, more: Answers = {}) => open(address, all(zips, more))
const plain = (one: Element | undefined) => one?.textContent?.replace(/\s+/g, ' ').trim() ?? ''
const card = (page: Page) => page.the('section.card', 'On another computer')
const says = (page: Page) => plain(card(page))
const pick = (page: Page, name: string) => page.click(page.the('[aria-label="What the zip holds"] label', name).querySelector('input') as HTMLElement)
const picked = (page: Page) => page.all<HTMLInputElement>('[aria-label="What the zip holds"] input').filter((one) => one.checked).map((one) => plain(one.labels?.[0]?.querySelector('b') ?? undefined))
const notice = (page: Page) => plain(page.all('.notice')[0])
const heard = (page: Page) => plain(card(page).querySelector('[role=status]') ?? undefined)
const at = () => plain(document.activeElement ?? undefined)
const lineOf = (page: Page, name: string) => page.the('table.tools tbody tr', name)
const kept = (page: Page) => page.all('[data-rows=zips] [data-row]').map(plain)

describe('on the page of a kit', () => {
  it('has the three sizes in sight, each with what it weighs, and with uv for Windows picked', async () => {
    const page = await show()
    expect(page.all('aside h2')[0]?.textContent).toBe('On another computer')
    expect(page.all('[aria-label="What the zip holds"] label').map(plain)).toEqual([
      'The tool alone22.0 KiBuv has to be there. It fetches Python.',
      'With uv24.6 MiBIt fetches Python at its first run.',
      'With everything45.5 MiBRuns with no internet.',
    ])
    expect(picked(page)).toEqual(['With uv'])
    expect(page.the('[aria-label="For which computer"] [aria-current=true]', '').textContent).toContain('Windows')
    expect(says(page)).toContain('downloads 24.5 MiB first')
    expect(page.button('Get as zip').getAttribute('aria-keyshortcuts')).toBe('Alt+B')
  })
  it.each([['Windows NT 10.0; Win64; x64', true], ['X11; Linux x86_64', false]])('says that it is this computer’s system only where it is: %s', async (system, isIt) => {
    vi.stubGlobal('navigator', { ...navigator, userAgent: `Mozilla/5.0 (${system})` })
    expect(says(await show()).includes('as this computer')).toBe(isIt)
  })
  it('says what it weighs where nobody knows all of it, and that its packages come too', async () => {
    const zips = new Zips()
    zips.sizes = zips.sizes.map((one) => (one.size === 'package' ? { ...one, at_least: true, parts: one.parts.map((part) => (part.part === 'wheels' ? { ...part, bytes: null } : part)) } : one))
    const page = await show(zips)
    await pick(page, 'With everything')
    expect(says(page)).toContain('at least 45.5 MiB')
    expect(says(page)).toContain('It fetches Python and its packages at its first run.')
    expect(says(page)).toContain('downloads at least 45.5 MiB first')
  })
  it('makes one, shows what comes, and has the browser save it under its own name', async () => {
    const zips = new Zips()
    const page = await show(zips)
    await page.click(page.button('Get as zip'))
    expect(zips.asked).toEqual([{ kit: 'csvdoctor', size: 'box', system: 'windows' }])
    await zips.comes(5_242_880)
    expect(says(page)).toContain('Being made: with uv, for Windows')
    expect(page.all('.zip-steps li').map(plain)).toEqual(['✓The kit’s own files', '›uv for Windows5.0 MiB of 24.5 MiB', '·The zip and its checksum'])
    expect(says(page)).toContain('It goes on when you leave this page.')
    expect(page.all('[aria-label="What the zip holds"]')).toEqual([])
    await zips.packs()
    expect(page.all('.zip-steps li').map(plain)).toEqual(['✓The kit’s own files', '✓uv for Windows24.5 MiB', '›The zip and its checksum'])
    expect(got).toEqual([])
    await zips.ends()
    expect(got).toEqual([[`${LEVEL}/zips/Z-csvdoctor-box-windows/file`, 'csvdoctor-box-windows.zip']])
    expect(says(page)).toContain('csvdoctor-box-windows.zip is saved by the browser, 24.6 MiB. toft keeps it until Tue 29 Dec.')
    expect(page.the('pre', '').textContent).toBe('tar -xf csvdoctor-box-windows.zip\ncd csvdoctor\n.\\run.cmd --help')
    expect(says(page)).toContain('with names and no values')
    expect(notice(page)).toBe('') // the page says it
  })
  it('knows that toft has it, also of one that was there too fast to be seen', async () => {
    const zips = new Zips()
    const page = await show(zips)
    await pick(page, 'The tool alone')
    await page.press('Alt+B')
    await zips.ends()
    expect(page.button('Save it again').getAttribute('aria-keyshortcuts')).toBe('Alt+B')
    expect(says(page)).toContain('toft still has it, until Tue 29 Dec')
  })
  it('shows that it is there before the list of what toft has comes', async () => {
    const zips = new Zips()
    const page = await show(zips)
    await page.press('Alt+B')
    await zips.comes(9)
    page.answers[`${LEVEL}/zips`] = () => new Promise(() => undefined)
    await zips.ends()
    expect(says(page)).toContain('is saved by the browser')
    expect(says(page)).not.toContain('Being made')
  })
  it('has it there once, also before the sizes say that toft has it', async () => {
    const zips = new Zips()
    zips.sizesNow = () => zips.sizes
    const page = await show(zips)
    await page.press('Alt+B')
    await zips.ends()
    expect(says(page)).toContain('is saved by the browser')
    expect(page.all('aside button').map(plain).filter((one) => one.includes('Save'))).toEqual([])
  })
  it.each([
    ['jsonflatten', 'a kit', 'key'], ['avrodecode', 'a utility', 'key'], ['avrodecode', 'a utility', 'mouse'], ['kafka', 'a kit that has no form yet', 'key'],
  ])('gets %s, %s, by the %s', async (kit, _, how) => {
    const zips = new Zips()
    const page = await show(zips, `/l/acme/commands/toolkit.${kit}`)
    await (how === 'key' ? page.press('Alt+B') : page.click(page.button('Get as zip')))
    expect(zips.asked).toEqual([{ kit, size: 'box', system: 'windows' }])
    await zips.ends()
    expect(got.map(([, name]) => name)).toEqual([`${kit}-box-windows.zip`])
  })
  it('is on no page of an operation that is no kit', async () => {
    const zips = new Zips()
    const page = await show(zips, '/l/acme/commands/storage.create', { [`${LEVEL}/commands/storage.create`]: formOf('storage.create') })
    expect(page.text).not.toContain('On another computer')
    expect(page.of('/zips')).toEqual([])
  })
  it.each([
    ['The tool alone', 'Linux', 'slim', null, 'uv run --no-project python -m zipfile -e csvdoctor-slim.zip .\ncd csvdoctor\nuv run csvdoctor.py --help'],
    ['With everything', 'Linux', 'package', 'linux', 'unzip csvdoctor-package-linux.zip\ncd csvdoctor\n./run.sh --help'],
  ])('says for %s on %s what is typed there, and Alt+Y copies it', async (size, system, which, on, lines) => {
    const zips = new Zips()
    const page = await show(zips)
    await page.click(page.the('[aria-label="For which computer"] button', system))
    await pick(page, size)
    await page.press('Alt+B')
    expect(zips.asked).toEqual([{ kit: 'csvdoctor', size: which, system: on }])
    await zips.ends()
    expect(page.the('pre', '').textContent).toBe(lines)
    await page.press('Alt+Y')
    expect(copied).toEqual([lines])
    expect(notice(page)).toContain('Copied')
  })
  it('says of the tool alone that it is the same for both systems, and downloads nothing', async () => {
    const page = await show()
    await pick(page, 'The tool alone')
    expect(says(page)).toContain('Linux and Windows alike')
    expect(says(page)).toContain('nothing to download')
    expect(page.all('[aria-label="For which computer"]')).toEqual([])
  })
  it('opens with what was picked last, for any kit and after the browser was closed', async () => {
    const page = await show()
    await pick(page, 'With everything')
    await page.click(page.the('[aria-label="For which computer"] button', 'Linux'))
    await later(1000)
    expect(page.left.get('/api/levels/personal/screens/everywhere')).toMatchObject({ 'zip-size': 'package', 'zip-system': 'linux' })
    const { left } = page
    close()
    got = saves()
    const zips = new Zips()
    const again = open('/l/acme/runs', all(zips, { [`${LEVEL}/screens/menu`]: () => ({ kept: {}, everywhere: left.get('/api/levels/personal/screens/everywhere') }) }))
    const next = await again
    await goTo('/l/acme/commands/toolkit.jsonflatten')
    expect(picked(next)).toEqual(['With everything'])
    expect(next.the('[aria-label="For which computer"] [aria-current=true]', '').textContent).toContain('Linux')
    await next.press('Alt+B')
    expect(zips.asked).toEqual([{ kit: 'jsonflatten', size: 'package', system: 'linux' }])
  })
  it('goes by with uv for Windows where a word that was kept is none of these', async () => {
    const page = await show(new Zips(), KIT, { [`${LEVEL}/screens/menu`]: { kept: {}, everywhere: { 'zip-size': 'huge', 'zip-system': 'os2' } } })
    expect(picked(page)).toEqual(['With uv'])
  })
  it('gives the one that toft has of the kit as it is, and says that nothing was made anew', async () => {
    const page = await show(new Zips(aZip()))
    expect(says(page)).toContain('toft still has it, until Tue 29 Dec')
    await page.click(page.button('Save it again'))
    await later(3000)
    expect(got).toHaveLength(1)
    expect(says(page)).toContain('Nothing was made anew: toft still had it, until Tue 29 Dec.')
  })
  it('lists the others that toft has of the kit, each with its size and last day, and one click gives one again', async () => {
    const others = [aZip({ size: 'slim', system: null, bytes: 22_528, last_day: '2026-12-23' }), aZip({ size: 'package', last_day: '2026-12-22' })]
    const page = await show(new Zips(aZip(), ...others, aZip({ kit: 'jsonflatten' })))
    expect(page.all('.zip-others li').map(plain)).toEqual([
      expect.stringMatching(/^The tool alone ?22\.0 KiB, made today \d\d:\d\d, until tomorrow/),
      expect.stringMatching(/^With everything, for Windows ?24\.6 MiB, made today \d\d:\d\d, until tonight/),
    ])
    await page.click(page.the('.zip-others button', 'With everything'))
    expect(got).toEqual([[`${LEVEL}/zips/Z-csvdoctor-package-windows/file`, 'csvdoctor-package-windows.zip']])
    expect(page.of('/zips', 'POST')).toEqual([]) // none was made for it
    expect(says(page)).toContain('csvdoctor-package-windows.zip is saved by the browser')
  })
  it('says of one that was made before the kit changed that it is of then, and makes a new one', async () => {
    const zips = new Zips(aZip({ id: 'OLD1' }))
    const page = await show(zips)
    expect(says(page)).toMatch(/With uv, for Windows ?24\.6 MiB, made today \d\d:\d\d, before the kit changed, until Tue 29 Dec/)
    expect(says(page)).toContain('downloads 24.5 MiB first')
    await page.press('Alt+B')
    await zips.ends()
    expect(got.map(([address]) => address)).toEqual([`${LEVEL}/zips/Z-csvdoctor-box-windows/file`])
  })
  it('does not send the browser for one that is gone meanwhile, and shows what there is', async () => {
    const zips = new Zips(aZip({ size: 'slim', system: null }))
    const page = await show(zips)
    zips.zips = []
    await page.click(page.the('.zip-others button', 'The tool alone'))
    expect(got).toEqual([])
    expect(notice(page)).toContain('toft keeps no such zip')
    expect(page.all('.zip-others li')).toEqual([])
  })
  it('stops it with Alt+C, at once, and says that what came whole stays', async () => {
    const zips = new Zips()
    const page = await show(zips)
    page.button('Get as zip').focus()
    await page.press('Alt+B')
    await zips.comes(9)
    expect(at()).toContain('Stop')
    await page.press('Alt+C')
    await zips.goOn()
    expect(zips.stopped).toEqual(['R1'])
    expect(notice(page)).toContain('Stopped. No zip was made. What was downloaded whole stays for the next one.')
    expect(got).toEqual([])
    expect(at()).toContain('Get as zip')
  })
  it('moves the focus on with what shows: from Get to Stop, and to what is typed there', async () => {
    const zips = new Zips()
    const page = await show(zips)
    page.button('Get as zip').focus()
    await page.click(page.button('Get as zip'))
    expect(at()).toContain('Get as zip') // until there is something to stop
    await zips.comes(9)
    expect(at()).toContain('Stop')
    await zips.ends()
    expect(document.activeElement?.tagName).toBe('PRE')
  })
  it('leaves the focus where its reader went meanwhile', async () => {
    const zips = new Zips()
    const page = await show(zips)
    await page.click(page.button('Get as zip'))
    await zips.comes(9)
    const field = page.all<HTMLInputElement>('.operation input')[0]
    field?.focus()
    await zips.ends()
    expect(document.activeElement).toBe(field)
  })
  it('is heard as its parts change, and not each second', async () => {
    const zips = new Zips()
    const page = await show(zips)
    const told: string[] = []
    const seen = new MutationObserver(() => told.push(heard(page)))
    seen.observe(card(page).querySelector('[role=status]') as Node, { childList: true, characterData: true, subtree: true })
    await page.press('Alt+B')
    for (const bytes of [1000, 2000, 5_000_000]) await zips.comes(bytes)
    await zips.packs()
    await zips.ends()
    seen.disconnect()
    expect(told.filter((one, nth) => one !== told[nth - 1])).toEqual([
      'Being made: with uv, for Windows. uv for Windows is being downloaded.',
      'Being made: with uv, for Windows. The zip is being written.',
      'csvdoctor-box-windows.zip is saved by the browser.',
    ])
  })
})

describe('what goes wrong', () => {
  const NO_NET = ['DOWNLOAD_FAILED', 'could not download uv: github.com does not answer', 'Check the network and the proxy (HTTPS_PROXY).'] as const
  it('names the part with no network, and offers the size that needs none', async () => {
    const zips = new Zips()
    const page = await show(zips)
    page.button('Get as zip').focus()
    await page.press('Alt+B')
    await zips.comes(9)
    await zips.fails(...NO_NET)
    expect(plain(page.the('.error', ''))).toMatch(/DOWNLOAD_FAILED.*No zip, as uv for Windows did not come: could not download uv: github.com does not answer.*HTTPS_PROXY/)
    expect(at()).toContain('Try again')
    await page.click(page.button('The tool alone, no download'))
    expect(zips.asked.at(-1)).toEqual({ kit: 'csvdoctor', size: 'slim', system: null })
    expect(picked(page)).toEqual(['With uv']) // it was for this once
    await zips.ends()
    expect(got.map(([, name]) => name)).toEqual(['csvdoctor-slim.zip'])
    expect(page.all('.error')).toEqual([])
  })
  it('tries the same one again with Alt+T', async () => {
    const zips = new Zips()
    const page = await show(zips)
    await page.press('Alt+B')
    await zips.fails(...NO_NET)
    await page.press('Alt+T')
    expect(zips.asked).toHaveLength(2)
    expect(zips.asked[1]).toEqual(zips.asked[0])
    await zips.ends()
    expect(got).toHaveLength(1)
  })
  it('says what to do about a value in the settings file, and offers no other size for that', async () => {
    const zips = new Zips()
    const page = await show(zips)
    await page.press('Alt+B')
    await zips.fails('ENV_NOT_PLACEHOLDER', '.env has a value for KAFKA_PASSWORD', 'Take the value out of the file.')
    expect(plain(page.the('.error', ''))).toMatch(/No zip was made: \.env has a value for KAFKA_PASSWORD.*Take the value out/)
    expect(page.text).not.toContain('The tool alone, no download')
    expect(page.button('Try again')).toBeTruthy()
  })
  it('shows a program’s own words, which no run keeps', async () => {
    const zips = new Zips()
    const page = await show(zips)
    await page.press('Alt+B')
    await zips.fails('COMMAND_FAILED', 'uv did not get the packages', 'Look at its words.', { said: 'error: no such index' })
    expect(plain(page.the('.error details', ''))).toContain('error: no such index')
  })
  it('goes as another is picked', async () => {
    const zips = new Zips()
    const page = await show(zips)
    await page.press('Alt+B')
    await zips.fails(...NO_NET)
    await pick(page, 'The tool alone')
    expect(page.all('.error')).toEqual([])
  })
  it('says that it was refused where it was asked for', async () => {
    const page = await show(new Zips(), KIT, { [`POST ${LEVEL}/zips`]: refused(503, 'CONSOLE_BUSY', 'too many calls go on', 'Wait for one to end.') })
    await page.press('Alt+B')
    expect(plain(page.the('.error', ''))).toMatch(/No zip was made: too many calls go on.*Wait for one/)
  })
  it('keeps the page whole when the sizes are not known', async () => {
    const page = await show(new Zips(), KIT, { [`${LEVEL}/kits/csvdoctor/sizes`]: refused(503, 'LEVEL_BUSY', 'acme is busy', 'Wait.') })
    expect(page.all('[aria-label="What the zip holds"] label')).toHaveLength(3)
    expect(page.button('Get as zip').getAttribute('aria-disabled')).toBeNull()
    expect(page.text).not.toMatch(/NaN|undefined|null/)
  })
})

describe('while its page is left', () => {
  it('goes on, and a notice says that it is there and leads to how it starts', async () => {
    const zips = new Zips()
    const page = await show(zips)
    await page.press('Alt+B')
    await zips.comes(9)
    await goTo('/l/acme/runs')
    await zips.ends()
    expect(got.map(([, name]) => name)).toEqual(['csvdoctor-box-windows.zip'])
    expect(notice(page)).toContain('csvdoctor-box-windows.zip is saved by the browser. toft keeps it, until Tue 29 Dec.')
    await page.click(page.the('.notice button', 'How it starts there'))
    expect(location.pathname).toBe(KIT)
    expect(page.the('pre', '').textContent).toContain('tar -xf')
  })
  it('says in a notice why there is none', async () => {
    const zips = new Zips()
    const page = await show(zips)
    await page.press('Alt+B')
    await goTo('/l/acme/runs')
    await zips.fails('DISK_FULL', 'the disk is full', 'Make room.')
    expect(notice(page)).toContain('No zip of csvdoctor was made: the disk is full Make room.')
    await page.click(page.the('.notice button', 'To its page'))
    expect(plain(page.the('.error', ''))).toContain('the disk is full')
  })
  it('does not say that there is none where the answer was lost', async () => {
    const page = await show(new Zips(), LIST)
    page.answers[`POST ${LEVEL}/zips`] = () => { throw new TypeError('Failed to fetch') }
    page.the('table.tools a', 'toolkit.csvdoctor').focus()
    await page.press('Alt+B')
    expect(notice(page)).toContain('A zip of csvdoctor may be made or not: ')
  })
  it('shows it again to who comes back while it is made, and saves it once', async () => {
    const zips = new Zips()
    const page = await show(zips)
    await page.press('Alt+B')
    await zips.comes(9)
    await goTo('/l/acme/runs')
    await goTo(KIT)
    await zips.goOn()
    expect(says(page)).toContain('Being made')
    await zips.ends()
    expect(got).toHaveLength(1)
  })
  it('forgets what came of it once its page was left: what toft has stands there', async () => {
    const zips = new Zips()
    const page = await show(zips)
    await page.press('Alt+B')
    await zips.ends()
    await goTo('/l/acme/runs')
    await goTo(KIT)
    expect(page.all('pre')).toEqual([])
    expect(says(page)).toContain('toft still has it')
  })
  it('of a tab that is gone, another one tells that there is one, and where', async () => {
    const zips = new Zips()
    zips.asked.push({ kit: 'csvdoctor', size: 'box', system: 'windows' }) // by a page that was closed
    const page = await show(zips, '/l/acme/runs')
    zips.end()
    await later(5000)
    expect(got).toEqual([])
    expect(notice(page)).toContain('A zip of a kit is made. toft keeps it for 7 days: Tools has it, under its list.')
    await page.click(page.the('.notice button', 'To the zips'))
    expect(location.pathname).toBe('/l/acme/tools')
  })
})

describe('one that somebody else makes', () => {
  const theirs = { kit: 'kafka', size: 'box', system: 'linux', run_id: 'RX', step: 'downloading', can_cancel: false, parts: [{ part: 'uv', system: 'linux', bytes: 26_296_576, state: 'coming', got: 1_048_576 }] } as const
  it('shows on every kit’s page and in the list, and is stopped where it was started', async () => {
    const zips = new Zips()
    zips.making = { ...theirs, parts: [...theirs.parts] }
    const page = await show(zips)
    expect(says(page)).toContain('The zip of kafka is being made, with uv, for Linux: uv for Linux')
    expect(says(page)).toContain('1.0 MiB of 25.1 MiB')
    await page.press('Alt+C')
    expect(page.of('/cancel', 'POST')).toEqual([])
    expect(page.the('[role=alert]', '').textContent).toContain('It was started in a terminal or a notebook: stop it there')
    await goTo(LIST)
    expect(plain(page.the('.zip-going', ''))).toContain('The zip of kafka is being made')
    zips.making = null
    zips.zips = [aZip({ kit: 'kafka', system: 'linux' })]
    await zips.goOn()
    expect(page.all('.zip-going')).toEqual([])
    expect(kept(page)).toHaveLength(1)
    expect(got).toEqual([]) // who asked for it has it
  })
  it('keeps another with a download waiting, and not the tool alone', async () => {
    const zips = new Zips()
    zips.making = { ...theirs, parts: [...theirs.parts] }
    const page = await show(zips)
    await page.press('Alt+B')
    expect(zips.asked).toEqual([])
    expect(notice(page)).toContain('The zip of kafka is being made. One at a time')
    await pick(page, 'The tool alone')
    await page.press('Alt+B')
    expect(zips.asked).toHaveLength(1)
  })
  it('that another tab asked for can be stopped here too', async () => {
    const zips = new Zips()
    zips.making = { ...theirs, parts: [...theirs.parts], can_cancel: true, run_id: 'R9' }
    const page = await show(zips)
    await page.press('Alt+C')
    expect(zips.stopped).toEqual(['R9'])
    expect(notice(page)).toContain('Stopped. No zip was made.')
  })
})

describe('in the list of tools', () => {
  const focus = (page: Page, name: string) => lineOf(page, name).querySelector('a')?.focus()
  it('has a menu on each line, which Alt+U opens on the one that has the focus', async () => {
    const page = await show(new Zips(), LIST)
    expect(page.all('table.tools tbody tr').every((tr) => !!tr.querySelector('button[aria-label^="Menu of toolkit."]'))).toBe(true)
    focus(page, 'toolkit.csvdoctor')
    await page.press('Alt+U')
    expect(page.all('.pop-list button').map(plain)).toEqual([
      'OpenEnter', 'Get as zip with uv, for WindowsAltB', 'Another size, another system…Enter', 'Copy how to call itAltG', 'Pin it in the menuAltP',
    ])
    await page.press('Escape')
    expect(page.all('.pop-list')).toEqual([])
    expect(document.activeElement?.getAttribute('aria-label')).toBe('Menu of toolkit.csvdoctor')
  })
  it('gets the kit of a line as the last one was, by the menu or by Alt+B alone, and stays in the list', async () => {
    const zips = new Zips()
    const page = await show(zips, LIST)
    focus(page, 'toolkit.csvdoctor')
    await page.press('Alt+B')
    await zips.comes(5_242_880)
    expect(plain(page.the('.zip-going', ''))).toMatch(/The zip of csvdoctor is being made, with uv, for Windows: uv for Windows ?5\.0 MiB of 24\.5 MiB/)
    expect(at()).toBe('toolkit.csvdoctor')
    await zips.ends()
    expect(got.map(([, name]) => name)).toEqual(['csvdoctor-box-windows.zip'])
    expect(notice(page)).toContain('csvdoctor-box-windows.zip is saved by the browser.')
    expect(kept(page)).toHaveLength(1)
    await page.click(lineOf(page, 'toolkit.jsonflatten').querySelector('button') as HTMLElement)
    await page.click(page.the('.pop-list button', 'Get as zip'))
    expect(zips.asked.at(-1)?.kit).toBe('jsonflatten')
    expect(page.all('.pop-list')).toEqual([])
  })
  it('leads to the sizes on the page of the kit', async () => {
    const page = await show(new Zips(), LIST)
    await page.click(lineOf(page, 'toolkit.csvdoctor').querySelector('button') as HTMLElement)
    await page.click(page.the('.pop-list button', 'Another size'))
    await settled()
    expect(location.pathname).toBe(KIT)
    expect(document.activeElement?.matches('[aria-label="What the zip holds"] input:checked')).toBe(true)
  })
  it('copies how a tool is called, and pins its page, with a way back', async () => {
    const pages: unknown[] = []
    const page = await show(new Zips(), LIST, { [`POST ${LEVEL}/pages/pin`]: ({ body }) => { pages.push(body); return { runs_made: [] } } })
    focus(page, 'toolkit.csvdoctor')
    await page.press('Alt+G')
    expect(copied).toEqual(['toft --tenant acme toolkit csvdoctor'])
    await page.press('Alt+U')
    await page.press('Alt+P')
    expect(pages).toEqual([{ page: 'commands/toolkit.csvdoctor', title: 'toolkit.csvdoctor' }])
    expect(notice(page)).toContain('Pinned toolkit.csvdoctor')
  })
  it('has no zip of what is no kit, and says so', async () => {
    const zips = new Zips()
    const page = await show(zips, '/l/acme/tools?of=storage')
    const name = plain(page.all('table.tools tbody a')[0])
    focus(page, name)
    await page.press('Alt+B')
    expect(notice(page)).toContain(`${name} is no kit. Only a kit runs without toft.`)
    await page.press('Alt+U')
    expect(page.all('.pop-list button').map(plain)).toEqual(['OpenEnter', 'Copy how to call itAltG', 'Pin it in the menuAltP'])
    expect(zips.asked).toEqual([])
  })
  it('has the zips that toft still has under it, each with its last day', async () => {
    const page = await show(new Zips(aZip({ last_day: '2026-12-23' }), aZip({ kit: 'kafka', system: 'linux', bytes: 1_048_576 })), '/l/acme/tools')
    expect(plain(page.the('[data-rows=zips]', ''))).toContain('Each for 7 days, 25.6 MiB together')
    expect(kept(page)).toEqual([
      expect.stringMatching(/^csvdoctor-box-windows\.zip ?24\.6 MiB, made today \d\d:\d\d, until tomorrow/), expect.stringMatching(/^kafka-box-linux\.zip ?1\.0 MiB, made today \d\d:\d\d, until Tue 29 Dec/),
    ])
    await page.click(page.the('[data-rows=zips] button', 'Save kafka-box-linux.zip again'))
    expect(got).toEqual([[`${LEVEL}/zips/Z-kafka-box-linux/file`, 'kafka-box-linux.zip']])
    expect(notice(page)).toContain('toft still had it, until Tue 29 Dec.')
  })
  it('deletes one after a question, as nothing has it back', async () => {
    const zips = new Zips(aZip(), aZip({ kit: 'kafka' }))
    const page = await show(zips, '/l/acme/tools')
    page.the('[data-rows=zips] a', 'csvdoctor-box').focus()
    await page.press('Delete')
    expect(page.the('dialog', 'Delete csvdoctor-box-windows.zip?')).toBeTruthy()
    await page.press('Escape')
    expect(zips.zips).toHaveLength(2)
    await page.press('Delete')
    await later(1000)
    await page.press('Enter')
    expect(kept(page)).toHaveLength(1)
    expect(notice(page)).toContain('csvdoctor-box-windows.zip is deleted. toft can make it again.')
    expect(at()).toBe('kafka-box-windows.zip')
  })
  it('asks nothing of zips where there are no kits, and asks once where none is made', async () => {
    const page = await show(new Zips(), '/l/acme/tools', { [`${LEVEL}/tools`]: { operations: REAL.tools.list.operations.filter(({ kit }) => !kit) } })
    expect(page.of('/zips')).toEqual([])
    close()
    const more = await show(new Zips(), '/l/acme/tools')
    await later(60_000)
    expect(more.of('/zips')).toHaveLength(1)
    expect(more.all('[data-rows=zips]')).toEqual([]) // nothing is there, and nothing is said
  })
})

it('makes and deletes none in an archived level, and gives the ones that are there', async () => {
  const zips = new Zips(aZip())
  const page = await show(zips, KIT, ARCHIVED)
  await page.click(page.button('Save it again'))
  await settled()
  expect(got).toHaveLength(1)
  expect(zips.asked).toEqual([])
  await pick(page, 'The tool alone')
  expect(page.button('Get as zip').getAttribute('aria-disabled')).toBe('true')
  await goTo(LIST)
  expect(page.the('[data-rows=zips] button', 'Delete').getAttribute('aria-disabled')).toBe('true')
  lineOf(page, 'toolkit.jsonflatten').querySelector('a')?.focus()
  await page.press('Alt+B')
  expect(notice(page)).toContain('acme is archived')
  expect(zips.asked).toEqual([])
})

it('counts its days as they pass', async () => {
  const zips = new Zips(aZip({ last_day: '2026-12-23' }))
  const page = await show(zips, '/l/acme/tools')
  expect(kept(page)[0]).toContain('until tomorrow')
  vi.setSystemTime(new Date('2026-12-23T15:00:00Z'))
  await later(10_000)
  expect(midnight()).toBe('2026-12-23')
  expect(kept(page)[0]).toContain('until tonight')
})
