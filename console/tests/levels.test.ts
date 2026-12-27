// A level's sign: its square with its number and colour, in the header, the menus and the tab's icon;
// and the archived ones, which stand under More.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import css from '../src/style.css?raw'
import { giveNames, LIGHT } from './coloured'
import { iconOf } from '../src/tones'
import { beside } from '../src/tabs'
import { keysNow } from '../src/keys'
import { REAL } from './answers'
import { close, focused, later, level, open, settled, type ShownPage, START } from './page'

let names: HTMLStyleElement // the tab's icon asks for the values of the levels' colours
beforeEach(() => { names = giveNames() })
afterEach(() => { close(); names.remove() })
const OLD = [level('cobalt', 4, 'teal', { status: 'archived', archived_at: '2026-08-28T08:00:00Z' }), level('dune', 5, 'pink', { status: 'archived', archived_at: '2025-11-03T08:00:00Z' })]
const LEVELS = [...START.levels, ...OLD, level('ember', 6, 'olive')]
const having = (levels = LEVELS) => ({ '/api/start': { ...START, levels } })
const at = () => location.pathname
const tone = (one: Element | null | undefined) => [...one?.classList ?? []].filter((name) => name.startsWith('tone-')).join()
const inHeader = (page: ShownPage) => page.all('header .segments > .button.segment').map((one) => one.textContent?.replace(/Alt.*/, '').trim())
const more = (page: ShownPage) => page.the('header button[aria-expanded]', 'More')
const icon = () => decodeURIComponent(document.querySelector<HTMLLinkElement>('link[rel=icon]')?.getAttribute('href') ?? '')

describe('the level switcher', () => {
  it('has each level with its number on its colour, and Global last; the archived ones stand under More', async () => {
    const page = await open('/l/acme/runs', having())
    expect(inHeader(page)).toEqual(['1Personal', '2acme', '3borealis', '6ember', '0Global'])
    const signs = page.all('header .segments > .button.segment .level-square')
    const tones = ['tone-personal', 'tone-blue', 'tone-brown', 'tone-olive', 'tone-global']
    expect(signs.map((one) => `${one.textContent} ${tone(one)}`)).toEqual(['1', '2', '3', '6', '0'].map((number, at) => `${number} ${tones[at]}`))
    expect(page.all('header .segments > .button.segment').map((one) => tone(one.querySelector('.level-name')?.closest('[class*=tone-]')))).toEqual(tones)
    expect(more(page).textContent).toContain('2')
  })
  it('gives a level the key of its number, whatever its place is', async () => {
    const page = await open('/l/acme/runs', having())
    expect(page.the('header button', 'ember').getAttribute('aria-keyshortcuts')).toBe('Alt+6')
    await page.press('Alt+6')
    expect(at()).toBe('/l/ember/runs')
    await page.press('Alt+5') // an archived one, which no button shows now
    expect(at()).toBe('/l/dune/runs')
    await page.press('Alt+0')
    expect(at()).toBe('/global/runs')
    await page.press('Alt+9') // nobody's
    expect(at()).toBe('/global/runs')
  })
  it('has no key and an honest tip for the tenth and later ones', async () => {
    const page = await open('/l/acme/runs', having([...START.levels, level('juno', 10, 'brown')]))
    const juno = page.the('header button', 'juno')
    expect([juno.getAttribute('aria-keyshortcuts'), juno.querySelector('.tip')]).toEqual([null, null])
    expect(juno.textContent).toContain('10')
    await page.click(juno)
    expect(at()).toBe('/l/juno/runs')
  })
  it('says in the sheet of keys that the level is changed by its number, and Global without its sign', async () => {
    await open('/l/acme/runs', having())
    const lines = keysNow().flatMap((group) => group.lines)
    expect(lines.filter(({ does }) => does === 'Change the level')).toEqual([{ does: 'Change the level', keys: 'Alt+1 | 6', joined: 'to' }])
    expect(lines.find(({ keys }) => keys === 'Alt+0')?.does).toBe('Global')
  })
  it('has the archived level that is open in its row too', async () => {
    const page = await open('/l/cobalt/runs', having())
    expect(inHeader(page)).toEqual(['1Personal', '2acme', '3borealis', '4cobalt archived', '6ember', '0Global'])
    expect(page.the('header .segments > button', 'cobalt').getAttribute('aria-current')).toBe('true')
    await page.press('Alt+2')
    await page.press('Alt+4')
    expect(at()).toBe('/l/cobalt/runs')
    expect(page.threw()).toBeNull()
  })
  it('shows no More while nothing is archived', async () => {
    const page = await open('/l/acme/runs')
    expect(page.all('header button[aria-expanded]')).toEqual([])
  })
})

describe('More', () => {
  const shown = async (address = '/l/acme/runs') => {
    const page = await open(address, having())
    more(page).focus()
    await page.click(more(page))
    return page
  }
  const list = (page: ShownPage) => page.all('header .pop-list')
  it('says when each was archived, and opens one', async () => {
    const page = await shown()
    const [box] = list(page)
    expect(box?.getAttribute('aria-label')).toBe('Archived tenants')
    expect([...box?.querySelectorAll('button') ?? []].map((one) => one.textContent?.replace(/\s+/g, ' ').trim())).toEqual([expect.stringMatching(/^4cobalt since 28 Aug \d\d:\d\dAlt4$/), '5dune since 3 Nov 2025Alt5'])
    expect(box?.textContent).toContain('Each keeps its number')
    await page.click(page.the('.pop-list button', 'dune'))
    expect(at()).toBe('/l/dune/runs')
    expect(list(page)).toEqual([])
    expect(focused()).toContain('More')
  })
  it('takes the focus, is walked with the arrows, and gives it back with Esc', async () => {
    const page = await shown()
    expect(focused()).toContain('cobalt')
    await page.press('ArrowDown')
    expect(focused()).toContain('dune')
    await page.press('ArrowDown')
    expect(focused()).toContain('dune')
    await page.press('ArrowUp')
    expect(focused()).toContain('cobalt')
    await page.press('Escape')
    expect(list(page)).toEqual([])
    expect(focused()).toContain('More')
    expect(more(page).getAttribute('aria-expanded')).toBe('false')
  })
  it('begins at the one that is open', async () => {
    await shown('/l/dune/runs')
    expect(focused()).toContain('dune')
  })
  it('closes when the focus goes elsewhere, which keeps it, and not for the sheet of keys', async () => {
    const page = await shown()
    page.button('Search and commands').focus()
    await settled()
    expect(list(page)).toEqual([])
    expect(focused()).toContain('Search and commands')
    await page.click(more(page))
    await page.press('F1')
    expect(page.the('dialog', 'In the list').textContent).toContain('Walk it')
    expect(list(page)).toHaveLength(1)
  })
  it('opens one by its key as well', async () => {
    const page = await shown()
    await page.press('Alt+5')
    expect(at()).toBe('/l/dune/runs')
    expect(list(page)).toEqual([])
  })
})

describe('the colour of the level', () => {
  it('is a line under the header', async () => {
    const page = await open('/l/acme/runs', having())
    const line = () => tone(page.all('header')[0])
    expect(line()).toBe('tone-blue')
    await page.press('Alt+3')
    expect(line()).toBe('tone-brown')
    await page.press('Alt+1')
    expect(line()).toBe('tone-personal')
    await page.press('Alt+0')
    expect(line()).toBe('tone-global')
    close()
    const nowhere = await open('/l/nowhere/runs', having())
    expect(tone(nowhere.all('header')[0])).toBe('')
  })
  it('is on the sign of a row, whose level is the page’s or personal; on the page beside too', async () => {
    const list = { '/api/levels/acme/artifacts': REAL.artifacts }
    const page = await open('/l/acme/artifacts', { ...having(), ...list })
    const signs = (where: string) => page.all(`${where} td .level-square`).map((one) => `${one.textContent}${tone(one)}`)
    const ofAcme = ['tone-blue', 'tone-blue', 'tone-personal', 'tone-blue'] // a row's has no number
    expect(signs('main')).toEqual(ofAcme)
    beside.value = { level: 'acme', place: '/l/acme/artifacts' }
    await later(100)
    expect(signs('.beside-page')).toEqual(ofAcme)
    expect(page.all('td .hidden').map((one) => one.textContent?.trim())).toContain('Personal') // the colour is never the only sign
  })
  it('changes on the page as soon as the level says another', async () => {
    const answers = having()
    const page = await open('/l/acme/runs', answers)
    page.answers['/api/start'] = { ...START, levels: [level('personal', 1, null), level('acme', 2, 'slate')] }
    await later(31_000)
    expect([tone(page.all('header')[0]), tone(page.the('header button', 'acme').querySelector('.level-square'))]).toEqual(['tone-slate', 'tone-slate'])
    expect(icon()).toContain('#54586a')
  })
})

describe('what has a level’s colour', () => {
  const sheet = document.createElement('style')
  /** What the page's own styles make of an element, in the light look. */
  const drawn = (one: Element | null | undefined) => {
    if (!one) throw new Error('it is not there')
    sheet.textContent = LIGHT
    document.head.append(sheet)
    const { borderBottom, background, color } = getComputedStyle(one)
    sheet.remove()
    return { borderBottom, background, color }
  }
  it('is drawn in it: the line under the header, the square and the name', async () => {
    const page = await open('/l/acme/runs', having())
    const acme = page.the('header button', 'acme')
    expect(drawn(page.all('header')[0]).borderBottom).toBe('3px solid #175cf7')
    expect(drawn(acme.querySelector('.level-square')).background).toBe('#175cf7')
    expect(drawn(acme.querySelector('.level-name')).color).toBe('#175cf7')
  })
  it('of a colour that only a later toft has, none: not even that of the header it stands in', async () => {
    const page = await open('/l/acme/runs', having([...LEVELS, level('gilt', 7, 'gold')]))
    const gilt = page.the('header button', 'gilt')
    expect(tone(gilt)).toBe('tone-none')
    expect(css).toContain('\n.tone-none { --tone: initial; }')
    await page.press('Alt+7')
    expect([at(), tone(page.all('header')[0]), icon()]).toEqual(['/l/gilt/runs', 'tone-none', '/icon.svg'])
  })
})

describe('the other tabs', () => {
  /** The channel between them, with nobody but this test at its other end. */
  class Tabs {
    static open: Tabs[] = []
    onmessage?: () => unknown
    said = 0
    constructor() { Tabs.open.push(this) }
    postMessage() { this.said += 1 }
    close() { Tabs.open = Tabs.open.filter((one) => one !== this) }
  }
  it('hear of a change at once, and one that nobody looks at has the new icon', async () => {
    vi.stubGlobal('BroadcastChannel', Tabs)
    const page = await open('/l/acme/runs', having())
    const [tab] = Tabs.open
    page.answers['/api/start'] = { ...START, levels: [level('personal', 1, null), level('acme', 2, 'wine')] }
    vi.spyOn(document, 'hidden', 'get').mockReturnValue(true)
    document.dispatchEvent(new Event('visibilitychange'))
    await later(61_000)
    expect(icon()).toContain('#175cf7') // it asks nothing by itself
    tab?.onmessage?.()
    await settled()
    expect(icon()).toContain('#520716')
    expect(tab?.said).toBe(0) // who told it told all
    close()
    expect(Tabs.open).toEqual([])
  })
  it('are told by one that was told itself before, when it sees the next change first', async () => {
    vi.stubGlobal('BroadcastChannel', Tabs)
    const page = await open('/l/acme/runs', having())
    const [tab] = Tabs.open
    const painted = (colour: string) => having(LEVELS.map((one) => (one.name === 'acme' ? { ...one, colour } : one)))['/api/start']
    page.answers['/api/start'] = painted('slate')
    tab?.onmessage?.()
    await settled()
    expect(tab?.said).toBe(0)
    page.answers['/api/start'] = painted('wine')
    await later(61_000)
    expect(tab?.said).toBe(1)
  })
  it('are told once by the one that sees it first, and not while nothing changed', async () => {
    vi.stubGlobal('BroadcastChannel', Tabs)
    const page = await open('/l/acme/runs', having())
    const [tab] = Tabs.open
    await later(61_000)
    expect([page.of('/api/start').length > 2, tab?.said]).toEqual([true, 0])
    page.answers['/api/start'] = having(START.levels)['/api/start']
    await later(61_000)
    expect(tab?.said).toBe(1)
  })
  it('are told of a colour that changed, though there are as many levels as before', async () => {
    vi.stubGlobal('BroadcastChannel', Tabs)
    const page = await open('/l/acme/runs', having())
    const [tab] = Tabs.open
    page.answers['/api/start'] = having(LEVELS.map((one) => (one.name === 'acme' ? { ...one, colour: 'slate' } : one)))['/api/start']
    await later(61_000)
    expect(tab?.said).toBe(1)
  })
})

describe('Ctrl+K', () => {
  const look = async (address: string, text: string) => {
    const page = await open(address, having([...LEVELS, level('juno', 10, 'brown', { display_name: 'Juno & Sons' })]))
    await page.press('Ctrl+K')
    await page.fill('Search and commands', text)
    await later(400)
    const group = page.all('.palette [role=group]').find((one) => one.textContent?.startsWith('Another level'))
    return { page, picks: [...group?.querySelectorAll('[role=option]') ?? []].map((one) => one.textContent?.replace(/\s+/g, ' ').trim()) }
  }
  it.each(['/l/acme/runs', '/global/runs'])('finds a level that is archived, or has no key (at %s)', async (address) => {
    const { page, picks } = await look(address, 'dune')
    expect(picks).toEqual(['Go to dunearchived · Alt+5'])
    await page.click(page.the('.palette [role=option]', 'Go to dune'))
    expect(at()).toBe('/l/dune/runs')
    close()
    expect((await look(address, 'juno')).picks).toEqual(['Go to junolevel'])
    close()
    expect((await look(address, 'sons')).picks).toEqual(['Go to junolevel']) // by what it is called too
  })
  it('goes to a level as its key does: to where it was left, and to the same screen when it was not open yet', async () => {
    const { page } = await look('/l/acme/runs', 'boreal')
    expect(page.the('.palette [role=option]', 'Go to borealis').textContent).toContain('Alt+3')
    await page.press('Enter')
    expect(at()).toBe('/l/borealis/runs')
    await page.click(page.the('nav a', 'Vault'))
    await page.press('Alt+2')
    await page.press('Ctrl+K')
    await page.fill('Search and commands', 'boreal')
    await later(400)
    await page.press('Enter')
    expect([at(), page.all('.open-tab').length]).toEqual(['/l/borealis/vault', 0])
    await page.press('Alt+2')
    await page.press('Alt+3')
    expect(at()).toBe('/l/borealis/vault') // and the key leads there as before
    await page.press('Alt+2')
    await page.press('Ctrl+K')
    await page.fill('Search and commands', 'boreal')
    await later(400)
    await page.press('Ctrl+Enter') // in a tab of its own: that level's list of the same screen
    expect(at()).toBe('/l/borealis/runs')
    expect(page.all('.open-tab-name').map((one) => one.textContent)).toEqual(['Vault', 'Runs and jobs'])
  })
  it('does not offer the one that is open, nor any while nothing is typed', async () => {
    expect((await look('/l/dune/runs', 'dune')).picks).toEqual([])
    close()
    expect((await look('/l/acme/runs', '')).picks).toEqual([])
  })
})

describe('the tab’s icon', () => {
  it('is the level’s letter, white on its colour, and changes with the level', async () => {
    const page = await open('/l/acme/runs', having())
    const said = () => /fill="(#\w+)".*fill="(#\w+)">(.)</.exec(icon())?.slice(1).join(' ')
    expect(icon()).toMatch(/^data:image\/svg\+xml,<svg xmlns=/)
    // a # that is not escaped ends the address, and the browser draws nothing
    expect(new URL(document.querySelector('link[rel=icon]')?.getAttribute('href') ?? '').hash).toBe('')
    expect(said()).toBe('#175cf7 #fff A')
    await page.press('Alt+3')
    expect(said()).toBe('#7a4200 #fff B')
    await page.press('Alt+1')
    expect(said()).toBe('#6b4fc0 #fff P')
    await page.press('Alt+0')
    expect(said()).toBe('#5e6066 #fff G')
    expect(document.title).toContain('toft')
  })
  it('is toft’s own where there is no such level, and there is one of it', async () => {
    await open('/l/nowhere/runs', having())
    expect(icon()).toBe('/icon.svg')
    expect(document.querySelectorAll('link[rel=icon]')).toHaveLength(1)
  })
  it('of two tenants with the same letter differs by the colour', () => {
    const [one, other] = [iconOf(level('acme', 2, 'blue')), iconOf(level('alder', 3, 'brown'))]
    expect(one).not.toBe(other)
    expect(iconOf(level('acme', 2, 'blue'))).toBe(one)
  })
})
