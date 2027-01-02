// "Get as zip" on Tools: a kit for another computer, on its page and in the list of tools.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { watch } from 'vue'
import { notice as shownNotice } from '../src/notices'
import { pick as pickLast } from '../src/screens/tools/zips'
import { visible } from '../src/text'
import { midnight } from '../src/time'
import { formOf, REAL } from './answers'
import { type Answers, callOf, close, goTo, later, level, open, refused, settled, START } from './page'
import { Level } from './pinned'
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
    expect(page.all('.zip-steps li').map(plain)).toEqual(['✓Done: The kit’s own files', '›Now: uv for Windows5.0 MiB of 24.5 MiB', '·Still to come: The zip and its checksum'])
    expect(says(page)).toContain('It goes on when you leave this page.')
    expect(page.all('[aria-label="What the zip holds"]')).toEqual([])
    await zips.packs()
    expect(page.all('.zip-steps li').map(plain)).toEqual(['✓Done: The kit’s own files', '✓Done: uv for Windows24.5 MiB', '›Now: The zip and its checksum'])
    expect(got).toEqual([])
    await zips.ends()
    expect(got).toEqual([[`${LEVEL}/zips/Z-csvdoctor-box-windows/file`, 'csvdoctor-box-windows.zip']])
    expect(says(page)).toContain('csvdoctor-box-windows.zip is saved by the browser, 24.6 MiB. toft keeps it until Tue 29 Dec.')
    expect(page.the('pre', '').textContent).toBe('tar -xf csvdoctor-box-windows.zip\ncd csvdoctor\n.\\run.cmd --help')
    expect(says(page)).toContain('If that folder had one of this name already, the browser called this one csvdoctor-box-windows (1).zip: type that name, in quotes.')
    expect(says(page)).toContain('with names and no values')
    expect(notice(page)).toBe('') // the page says it
  })
  it('knows that toft has it, also of one that was there too fast to be seen', async () => {
    const zips = new Zips()
    const page = await show(zips)
    await pick(page, 'The tool alone')
    await page.press('Alt+B')
    expect(page.button('Get as zip').getAttribute('aria-disabled')).toBe('true')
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
    expect(plain(page.the('.error', ''))).toMatch(/DOWNLOAD_FAILED.*No zip, as uv for Windows did not come: could not download uv: github.com does not answer.*Behind a proxy: HTTPS_PROXY has to be set where the console was started\./)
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
    expect(page.all('.error')).toEqual([]) // that was the one before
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
    expect(page.text).not.toContain('proxy')
    expect(page.button('Try again')).toBeTruthy()
  })
  it('shows a program’s own words, which no run keeps', async () => {
    const zips = new Zips()
    const page = await show(zips)
    await page.press('Alt+B')
    await zips.fails('COMMAND_FAILED', 'uv did not get the packages', 'Look at its words.', { said: 'error: no such index \u202Egpj.exe' })
    expect(plain(page.the('.error details', ''))).toContain(`error: no such index ${visible('\u202E')}gpj.exe`)
    expect(page.text).not.toContain('\u202E')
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
  /** A page in `address` after the one that asked for the zip is gone, as the zip is made. */
  async function afterwards(address: string, more: Answers = {}, zips = new Zips()): Promise<Page> {
    zips.asked.push({ kit: 'csvdoctor', size: 'box', system: 'windows' })
    const page = await show(zips, address, more)
    zips.end()
    await later(5000)
    expect(got).toEqual([])
    return page
  }
  it('of a tab that is gone, or was loaded again, a notice names the kit and saves the zip with its one click', async () => {
    const page = await afterwards('/l/acme/runs')
    expect(notice(page)).toContain('The zip of csvdoctor is there, with uv, for Windows. toft keeps it, until Tue 29 Dec.')
    await page.click(page.the('.notice button', 'Save it'))
    expect(got).toEqual([[`${LEVEL}/zips/Z-csvdoctor-box-windows/file`, 'csvdoctor-box-windows.zip']])
    expect(location.pathname).toBe('/l/acme/runs')
    expect(notice(page)).toContain('csvdoctor-box-windows.zip is saved by the browser. toft keeps it, until Tue 29 Dec.')
    await page.click(page.the('.notice button', 'How it starts there'))
    expect(location.pathname).toBe(KIT)
    expect(page.the('pre', '').textContent).toContain('tar -xf')
  })
  it('tells it in another level too, and saves it from its own', async () => {
    const two = { '/api/start': { ...START, levels: [level('acme', 2, 'blue', { current: true }), level('beta', 3, 'green')] } }
    const page = await afterwards('/l/beta/runs', two)
    expect(notice(page)).toContain('The zip of csvdoctor is there in acme, with uv, for Windows.')
    await page.click(page.the('.notice button', 'Save it'))
    expect(got.map(([address]) => address)).toEqual([`${LEVEL}/zips/Z-csvdoctor-box-windows/file`])
  })
  it('is no notice on the page of that kit, which has it there, nor on any page after it', async () => {
    const zips = new Zips()
    const page = await afterwards(KIT, {}, zips)
    expect(notice(page)).toBe('')
    expect(page.button('Save it again')).toBeTruthy()
    await later(2000)
    expect(zips.seen).toEqual(['S1'])
    await goTo('/l/acme/runs')
    await later(12_000)
    expect(notice(page)).toBe('')
  })
  it('is one on the page of another kit', async () => {
    expect(notice(await afterwards('/l/acme/commands/toolkit.jsonflatten'))).toContain('The zip of csvdoctor is there')
  })
  it('sends nobody for one that is deleted by then', async () => {
    const zips = new Zips(aZip())
    const page = await afterwards('/l/acme/runs', {}, zips)
    zips.zips = []
    await page.click(page.the('.notice button', 'Save it'))
    expect(got).toEqual([])
    expect(notice(page)).toContain('toft keeps no such zip')
  })
  it('leads to the zips where nobody can tell any more which one it is', async () => {
    const page = await afterwards('/l/acme/runs', { [`${LEVEL}/started/S1`]: refused(404, 'NOT_STARTED', 'no such call', '') })
    expect(notice(page)).toContain('A zip of a kit is made. toft keeps it for 7 days: Tools has it, under its list.')
    await page.click(page.the('.notice button', 'To the zips'))
    expect(location.pathname).toBe('/l/acme/tools')
  })
  it('is told once it is known which one it is, and not before', async () => {
    const zips = new Zips()
    const calls = zips.answers['/api/calls'] as () => { calls: unknown[] }
    const its = zips.answers[`${LEVEL}/started/S1`] as () => unknown
    const page = await afterwards('/l/acme/runs', { // another call runs, so that the page asks each second
      '/api/calls': () => ({ calls: [...calls().calls, callOf('other')] }),
      [`${LEVEL}/started/S1`]: () => new Promise((over) => { setTimeout(() => over(its()), 4000) }),
    }, zips)
    expect(notice(page)).toBe('')
    await later(4000)
    expect(notice(page)).toContain('The zip of csvdoctor is there')
  })
  it('is named among others that ended too', async () => {
    const zips = new Zips()
    const { answers } = zips
    const calls = answers['/api/calls'] as () => { calls: unknown[] }
    const more = { '/api/calls': () => ({ calls: [...calls().calls, callOf('other', { status: 'success' })] }) }
    const page = await afterwards('/l/acme/runs', more, zips)
    expect(notice(page)).toContain('2 runs ended: 2 well. Tools has the zip of csvdoctor.')
  })
  it('follows it on once the console answers again', async () => {
    const zips = new Zips()
    const page = await show(zips)
    await page.press('Alt+B')
    await zips.comes(9)
    const { answers } = zips
    const away = () => { throw new TypeError('Failed to fetch') }
    for (const path of ['/api/calls', `${LEVEL}/zips`, `${LEVEL}/started/S1`]) page.answers[path] = away
    await later(10_000)
    expect(says(page)).toContain('Being made')
    expect(got).toEqual([])
    Object.assign(page.answers, answers)
    zips.end()
    await later(15_000)
    expect(got).toHaveLength(1)
    expect(says(page)).toContain('is saved by the browser')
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
    expect(notice(page)).toContain('The zip of kafka is being made in a terminal or a notebook. One at a time. Wait until it is there, or stop it where it was started. The tool alone needs no wait.')
    await pick(page, 'The tool alone')
    await page.press('Alt+B')
    expect(zips.asked).toHaveLength(1)
  })
  it('of this tab lets the tool alone of another kit go beside it, and each is saved', async () => {
    const zips = new Zips()
    const page = await show(zips)
    await page.press('Alt+B')
    await zips.comes(5_242_880)
    await goTo('/l/acme/commands/toolkit.jsonflatten')
    await pick(page, 'The tool alone')
    await page.press('Alt+B')
    expect(zips.asked.map(({ kit }) => kit)).toEqual(['csvdoctor', 'jsonflatten'])
    await zips.ends({}, {}, 2)
    expect(got.map(([, name]) => name)).toEqual(['jsonflatten-slim.zip'])
    expect(says(page)).toContain('jsonflatten-slim.zip is saved by the browser')
    expect(says(page)).toContain('The zip of csvdoctor is being made, with uv, for Windows: uv for Windows5.0 MiB of 24.5 MiB')
    await zips.ends({}, {}, 1)
    expect(got.map(([, name]) => name)).toEqual(['jsonflatten-slim.zip', 'csvdoctor-box-windows.zip'])
    expect(notice(page)).toContain('csvdoctor-box-windows.zip is saved by the browser.')
    expect(says(page)).toContain('jsonflatten-slim.zip is saved by the browser') // this page's own stays
  })
  it('of this tab says so in a notice where the tool alone of its own kit has no room on the page', async () => {
    const zips = new Zips()
    const page = await show(zips, LIST)
    const line = () => page.the('table.tools a', 'toolkit.csvdoctor')
    line().focus()
    await page.press('Alt+B')
    await zips.comes(9)
    pickLast({ size: 'slim' })
    await page.press('Alt+B')
    await goTo(KIT)
    await zips.ends({}, {}, 2)
    expect(says(page)).toContain('Being made: with uv, for Windows')
    expect(notice(page)).toContain('csvdoctor-slim.zip is saved by the browser.')
  })
  it('that has not begun yet leaves the page to the tool alone of the same kit', async () => {
    const zips = new Zips()
    const page = await show(zips)
    await page.press('Alt+B')
    await pick(page, 'The tool alone')
    await page.press('Alt+B')
    await zips.ends({}, {}, 2)
    expect(zips.asked.map(({ size }) => size)).toEqual(['box', 'slim'])
    expect(says(page)).toContain('csvdoctor-slim.zip is saved by the browser')
    expect(notice(page)).toBe('')
  })
  it('of this tab makes another with a download wait, and says what stops it', async () => {
    const zips = new Zips()
    const page = await show(zips, LIST)
    page.the('table.tools a', 'toolkit.csvdoctor').focus()
    await page.press('Alt+B')
    page.the('table.tools a', 'toolkit.jsonflatten').focus()
    await page.press('Alt+B')
    expect(notice(page)).toContain('The zip of csvdoctor is being made. One at a time. It has not begun yet.')
    await zips.comes(9)
    await page.press('Alt+B')
    expect(notice(page)).toContain('The zip of csvdoctor is being made. One at a time. Alt+C stops it.')
    expect(zips.asked).toHaveLength(1)
  })
  it('makes the tool alone of one kit once, however often it is asked for', async () => {
    const zips = new Zips()
    const page = await show(zips, LIST)
    pickLast({ size: 'slim' })
    page.the('table.tools a', 'toolkit.csvdoctor').focus()
    for (let at = 0; at < 2; at += 1) await page.press('Alt+B')
    expect(zips.asked).toHaveLength(1)
    await zips.goOn()
    await zips.ends()
    expect(got).toHaveLength(1)
    pickLast({ size: 'box' }) // and it holds up no other one once it is there
    await page.press('Alt+B')
    expect(zips.asked).toHaveLength(2)
  })
  it('lets the tool alone of several kits go at once, each of them once', async () => {
    const zips = new Zips()
    const page = await show(zips, LIST)
    pickLast({ size: 'slim' })
    const get = async (kit: string) => { page.the('table.tools a', `toolkit.${kit}`).focus(); await page.press('Alt+B') }
    for (const kit of ['csvdoctor', 'jsonflatten']) await get(kit)
    await zips.ends({}, {}, 1)
    await get('jsonflatten')
    expect(zips.asked.map(({ kit }) => kit)).toEqual(['csvdoctor', 'jsonflatten'])
    await zips.ends({}, {}, 2)
    expect(got.map(([, name]) => name)).toEqual(['csvdoctor-slim.zip', 'jsonflatten-slim.zip'])
  })
  it('of this tab is not what the tool alone failed for', async () => {
    const zips = new Zips()
    const page = await show(zips)
    await page.press('Alt+B')
    await zips.comes(9)
    await goTo('/l/acme/commands/toolkit.jsonflatten')
    await pick(page, 'The tool alone')
    await page.press('Alt+B')
    await zips.fails('COMMAND_FAILED', 'git said no', 'Look at its words.')
    expect(plain(page.the('.error', ''))).toContain('No zip was made: git said no')
    expect(says(page)).toContain('The zip of csvdoctor is being made')
  })
  it('that another tab asked for can be stopped here too', async () => {
    const zips = new Zips()
    zips.making = { ...theirs, parts: [...theirs.parts], can_cancel: true, run_id: 'R9' }
    const page = await show(zips)
    await page.press('Alt+C')
    expect(zips.stopped).toEqual(['R9'])
    expect(notice(page)).toContain('Stopped. No zip was made.')
  })
  it.each(['mine', 'that of another tab'])('says once that %s is stopped, however often that is pressed', async (whose) => {
    const zips = new Zips()
    if (whose !== 'mine') zips.making = { ...theirs, parts: [...theirs.parts], can_cancel: true, run_id: 'R1' }
    const page = await show(zips)
    if (whose === 'mine') {
      await page.press('Alt+B')
      await zips.comes(9)
    }
    const told: string[] = []
    const off = watch(shownNotice, (now) => { if (now) told.push(now.text) }, { flush: 'sync' })
    const cancel = page.answers[`POST ${LEVEL}/runs/R1/cancel`] as () => unknown
    page.answers[`POST ${LEVEL}/runs/R1/cancel`] = () => (zips.stopped.length ? refused(409, 'NOT_A_RUNNING_JOB', 'R1 is no running job', 'See it in Runs.') : cancel())
    const stop = page.button('Stop it')
    for (let at = 0; at < 2; at += 1) stop.click()
    await settled()
    await zips.goOn()
    off()
    expect(told).toEqual(['Stopped. No zip was made.'])
  })
  it('says why it could not be stopped', async () => {
    const zips = new Zips()
    zips.making = { ...theirs, parts: [...theirs.parts], can_cancel: true, run_id: 'R9' }
    const page = await show(zips, KIT, { [`POST ${LEVEL}/runs/R9/cancel`]: refused(503, 'LEVEL_BUSY', 'acme is busy', 'Wait.') })
    await page.press('Alt+C')
    expect(notice(page)).toContain('acme is busy Wait.')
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
      'OpenEnter', 'Get as zip with uv, for WindowsAltB', 'Another size, another system…Enter', 'Copy how to call itAltG', 'Pin it in the menuAlt.',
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
  it('copies how a tool is called', async () => {
    const page = await show(new Zips(), LIST)
    focus(page, 'toolkit.csvdoctor')
    await page.press('Alt+G')
    expect(copied).toEqual(['toft --tenant acme toolkit csvdoctor'])
  })
  it('pins the page of a line in the level of the list, and takes its pin off, as every pin does', async () => {
    const [acme, borealis] = [new Level(), new Level({ name: 'borealis' })]
    let say: () => void = () => undefined
    const pin = acme.answers[`POST ${acme.at}/pin`] as (asked: object) => object
    const page = await show(new Zips(), LIST, { ...acme.answers, ...borealis.answers, [`POST ${acme.at}/pin`]: (asked) => new Promise((done) => { say = () => done(pin(asked)) }) })
    const pins = () => page.all('nav .quick-line[data-list=Pinned] .nav-label').map(plain)
    focus(page, 'toolkit.csvdoctor')
    await page.press('Alt+U')
    await page.press('Alt+.')
    expect(page.all('.pop-list')).toEqual([])
    await page.press('Alt+3') // another level, before the answer is there
    say()
    await settled()
    expect([acme.sent, borealis.sent]).toEqual([[['pin', { page: 'commands/toolkit.csvdoctor', title: 'toolkit.csvdoctor' }]], []])
    await page.press('Alt+2')
    expect([pins(), notice(page)]).toEqual([['toolkit.csvdoctor'], expect.stringContaining('Pinned as “toolkit.csvdoctor”: G 1 opens it.')])
    await later(1000)
    focus(page, 'toolkit.csvdoctor')
    await page.press('Alt+U')
    await page.click(page.the('.pop-list button', 'Take the pin off'))
    expect([acme.sent.at(-1), pins()]).toEqual([['unpin', { page: 'commands/toolkit.csvdoctor' }], []]) // and the menu says so at once
    await page.press('Ctrl+Z')
    expect(pins()).toEqual(['toolkit.csvdoctor'])
  })
  it('has no zip of what is no kit, and says so', async () => {
    const zips = new Zips()
    const page = await show(zips, '/l/acme/tools?of=storage')
    const name = plain(page.all('table.tools tbody a')[0])
    focus(page, name)
    await page.press('Alt+B')
    expect(notice(page)).toContain(`${name} is no kit. Only a kit runs without toft.`)
    await page.press('Alt+U')
    expect(page.all('.pop-list button').map(plain)).toEqual(['OpenEnter', 'Copy how to call itAltG', 'Pin it in the menuAlt.'])
    expect(zips.asked).toEqual([])
  })
  it('says where to stand when Alt+B is pressed on no line', async () => {
    const zips = new Zips(aZip({ kit: 'kafka' }))
    const page = await show(zips, LIST)
    page.the('h1', 'Tools').tabIndex = -1
    page.the('h1', 'Tools').focus()
    await page.press('Alt+B')
    expect(notice(page)).toContain('Stand on a kit first. Only a kit runs without toft.')
    page.the('[data-rows=zips] a', 'kafka').focus() // on a line of the zips it is for that one
    await page.press('Alt+B')
    expect(got.map(([, name]) => name)).toEqual(['kafka-box-windows.zip'])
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

it('pins no page in an archived level, and says why', async () => {
  const page = await show(new Zips(), LIST, ARCHIVED)
  lineOf(page, 'toolkit.csvdoctor').querySelector('a')?.focus()
  await page.press('Alt+U')
  expect(page.the('.pop-list button', 'Pin it in the menu').getAttribute('aria-disabled')).toBe('true')
  await page.press('Alt+.')
  expect(page.of('/pages/pin', 'POST')).toEqual([])
  expect(page.the('[role=alert]', '').textContent).toContain('acme is archived')
})

it('shows what would turn the words around in a file’s name, wherever it stands', async () => {
  const zips = new Zips(aZip({ kit: 'kafka', file: 'kafka\u202Epiz.exe.zip' }))
  const page = await show(zips, LIST)
  const names = () => [document.body.textContent, ...page.all('[aria-label]').map((one) => one.getAttribute('aria-label'))].join(' ')
  const isPlain = () => { expect(names()).not.toContain('\u202E'); expect(names()).toContain('kafka⟨202E⟩piz.exe') }
  isPlain()
  await page.click(page.the('[data-rows=zips] button', 'Save'))
  isPlain()
  page.the('[data-rows=zips] a', 'kafka').focus()
  await page.press('Delete')
  isPlain()
  await page.press('Escape')
  await goTo('/l/acme/commands/toolkit.kafka')
  isPlain() // as the last one that was saved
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
