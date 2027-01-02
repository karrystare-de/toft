// The menu in a window of any width: beside the page, folded, or over it as a drawer. How wide and how high
// things are was looked at in Edge: nothing is laid out here.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { focusedNow } from '../src/keys'
import { REAL } from './answers'
import { type Asked, close, counts, focused, later, level, open, row, settled, type ShownPage, START } from './page'
import { giveRoom, widen } from './width'

const EVERYWHERE = '/personal/screens/everywhere'
const RUNS = { '/api/levels/acme/runs': { runs: [row('A'), row('B')], more: false } }
const at = () => location.pathname + location.search
const menu = (page: ShownPage) => page.all('nav').length
const isInert = () => document.querySelector('.beside')?.hasAttribute('inert')
afterEach(close)

describe('the menu in a narrow window', () => {
  beforeEach(() => widen(700))

  it('is a drawer that the button with its name opens, over a page that nothing can be pressed in meanwhile', async () => {
    const page = await open('/l/acme/runs', RUNS)
    expect(menu(page)).toBe(0)
    expect(page.button('Menu').getAttribute('aria-expanded')).toBe('false')
    page.button('Menu').focus()
    await page.click(page.button('Menu'))
    expect(menu(page)).toBe(1)
    expect(page.the('[role=dialog]', 'Menu').getAttribute('aria-modal')).toBe('true')
    expect(isInert()).toBe(true)
    expect(document.activeElement).toBe(page.the('nav a', 'Runs and jobs')) // where one is
  })
  it.each(['the button in it', 'Esc', 'the key', 'a press beside it'])('is closed by %s, and what had the focus has it again', async (by) => {
    const page = await open('/l/acme/runs', RUNS)
    const field = page.the('input', 'Filter runs')
    field.focus()
    await page.press('Ctrl+\\') // also inside a text
    expect(menu(page)).toBe(1)
    if (by === 'Esc') await page.press('Escape')
    else if (by === 'the key') await page.press('Ctrl+\\')
    else await page.click(by === 'a press beside it' ? page.the('[role=dialog]', 'Menu') : page.button('Close the menu'))
    expect(menu(page)).toBe(0)
    expect(isInert()).toBe(false)
    expect(document.activeElement).toBe(field)
    expect(at()).toBe('/l/acme/runs')
  })
  it.each(['Esc', 'the key', 'a press beside it', 'a window that gets wide'])('closed by %s over a text, leaves its reader in the text', async (by) => {
    const page = await open('/l/acme/scratch', { '/api/levels/acme/scratch': { profiles: REAL.scratch.page.profiles, left_s: null } })
    const text = await vi.waitUntil(() => page.all('main *').map((box) => box.shadowRoot?.querySelector<HTMLElement>('.cm-content')).find(Boolean)) as HTMLElement
    text.focus()
    await page.press('Ctrl+\\', text)
    expect([menu(page), page.the('nav', '').contains(document.activeElement)]).toEqual([1, true])
    if (by === 'Esc') await page.press('Escape')
    else if (by === 'the key') await page.press('Ctrl+\\')
    else if (by === 'a press beside it') await page.click(page.the('[role=dialog]', 'Menu'))
    else widen(1400)
    await settled()
    expect(page.all('[role=dialog]')).toEqual([])
    expect(focusedNow()).toBe(text)
  })
  it('moves nothing as it closes: what gets the focus back is where it was', async () => {
    const page = await open('/l/acme/runs', RUNS)
    page.the('main', '').focus()
    const focus = vi.spyOn(HTMLElement.prototype, 'focus')
    await page.press('Ctrl+\\')
    focus.mockClear()
    await page.press('Escape')
    await settled()
    expect(document.activeElement).toBe(page.the('main', ''))
    expect(focus.mock.calls).toEqual([[{ preventScroll: true }]])
    focus.mockRestore()
  })
  it.each([['the filters', 'Alt+F', '.filters-panel'], ['the levels', '', 'header .pop-list']])('leaves %s open under it, with the focus where it was in them', async (_what, key, list) => {
    giveRoom(700)
    const page = await open('/l/acme/runs', RUNS)
    if (key) await page.press(key, document.body)
    else await page.click(page.the('.one-level', ''))
    const had = document.activeElement
    expect(page.the(list, '').contains(had)).toBe(true)
    await page.press('Ctrl+\\')
    expect(document.activeElement).toBe(page.the('nav a', 'Runs and jobs'))
    await page.press('Escape')
    await settled()
    expect(document.activeElement).toBe(had)
    expect((had as HTMLElement).checkVisibility()).toBe(true)
    await page.press('Escape')
    expect(document.activeElement).toBe(page.the(key ? 'main button[aria-expanded]' : '.one-level', ''))
  })
  it('has the link that skips the menu out of reach too, as it leads under it', async () => {
    const page = await open('/l/acme/runs', RUNS)
    expect(page.link('Skip to the page').inert).toBe(false)
    await page.press('Ctrl+\\')
    expect(page.link('Skip to the page').inert).toBe(true)
    await page.press('Escape')
    expect(page.link('Skip to the page').inert).toBe(false)
  })
  it('closes as a page opens, by a click, a letter and a level’s key, and the page has the focus', async () => {
    const page = await open('/l/acme/runs', RUNS)
    for (const [go, to] of [
      [() => page.click(page.link('Vault')), '/l/acme/vault'],
      [async () => { await page.press('G'); await page.press('Q') }, '/l/acme/scratch'],
      [() => page.press('Alt+3'), '/l/borealis/scratch'],
      [() => page.press('Alt+ArrowLeft'), '/l/acme/scratch'],
    ] as const) {
      await page.press('Ctrl+\\')
      expect(menu(page)).toBe(1)
      await go()
      expect(at()).toBe(to)
      expect(menu(page)).toBe(0)
      expect(document.activeElement).toBe(page.the('main', ''))
    }
  })
  it('closes for the screen one is on too, and not for a link that the browser opens in a tab of its own', async () => {
    const page = await open('/l/acme/runs', RUNS)
    await page.press('Ctrl+\\')
    const link = page.link('Runs and jobs')
    let isTheirs = false
    window.addEventListener('click', (event) => { // the last to hear it: the browser goes elsewhere with it then
      isTheirs = !event.defaultPrevented
      event.preventDefault()
    }, { once: true })
    await later(5) // Vue takes no event of the very moment in which the drawer opened
    link.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, ctrlKey: true }))
    await later(1000) // a click right after another is none
    expect([isTheirs, menu(page)]).toEqual([true, 1])
    await page.click(link)
    expect(menu(page)).toBe(0)
    expect(document.activeElement).toBe(page.the('main', ''))
    await page.press('Ctrl+\\')
    for (const key of ['G', 'R']) await page.press(key) // its letter
    expect(menu(page)).toBe(0)
    expect(document.activeElement).toBe(page.the('main', ''))
  })
  it('has the arrows for its links and the names of its groups, and the page none of its keys', async () => {
    const page = await open('/l/acme/runs', RUNS)
    page.asked.length = 0
    await page.press('Ctrl+\\')
    const said = () => document.activeElement?.textContent ?? ''
    await page.press('ArrowDown')
    expect(said()).toContain('Artifacts')
    for (let i = 0; i < 40 && document.activeElement?.tagName !== 'SUMMARY'; i += 1) await page.press('ArrowUp')
    expect(document.activeElement?.tagName).toBe('SUMMARY')
    await page.press('J') // the row walk of the page
    await page.press('/')
    expect(document.activeElement?.tagName).toBe('SUMMARY')
    expect(page.asked).toEqual([])
  })
  it('gives way to Ctrl+K, which knows the page’s own keys, and Esc there leads to where one was', async () => {
    const page = await open('/l/acme/runs', RUNS)
    const field = page.the('input', 'Filter runs')
    field.focus()
    await page.press('Ctrl+\\')
    await page.press('Ctrl+K')
    expect(menu(page)).toBe(0)
    expect(page.the('dialog', 'Search').textContent).toContain('On this page')
    await page.press('Escape')
    expect(document.activeElement).toBe(field)
  })
  it('opens by Ctrl+K too, for a keyboard that has no \\ of its own', async () => {
    const page = await open('/l/acme/runs', RUNS)
    for (const width of [700, 1400]) {
      widen(width)
      await page.press('Ctrl+K')
      await page.fill('Search and commands', 'menu')
      await later(1000)
      expect(page.all('.palette [aria-selected=true]').map((one) => one.textContent)).toEqual([expect.stringMatching(/Fold or open the menu.*Ctrl\+\\/)])
      await page.press('Enter')
      await later(400)
      expect(menu(page)).toBe(width === 700 ? 1 : 0) // beside the page it stood, and is folded
    }
  })
  it('is no fold: how the menu was left holds once the window is wide again', async () => {
    const page = await open('/l/acme/runs', RUNS)
    for (const key of ['Ctrl+\\', 'Ctrl+\\', 'Ctrl+\\']) await page.press(key)
    widen(1400)
    await settled()
    expect(page.all('[role=dialog]')).toEqual([]) // it is beside the page now
    expect(menu(page)).toBe(1)
    expect(isInert()).toBe(false)
    await page.press('Ctrl+\\')
    expect(menu(page)).toBe(0)
    widen(700)
    await settled()
    await page.press('Ctrl+\\')
    expect(menu(page)).toBe(1)
    await page.press('Escape')
    widen(1400)
    await settled()
    expect(menu(page)).toBe(0) // still folded
    await later(1000)
    expect(page.of(EVERYWHERE, 'POST').map(({ body }) => body)).toEqual([{ changed: { folded: 'yes' } }])
  })
  it('stays as it is while a question is open', async () => {
    const page = await open('/l/acme/runs', RUNS)
    await page.press('F1') // over the page
    await page.press('Ctrl+\\')
    expect(menu(page)).toBe(0)
  })
})

describe('the menu that is folded or closed', () => {
  it('still says what Doctor found, on its button', async () => {
    widen(700)
    const issue = (kind: string) => ({ kind, message: 'x', hint: '' })
    const look = { at: '2026-12-22T14:00:00Z', going: false, doctors: [{ operation: 'vault.doctor', state: 'done', more: 0, issues: [issue('a'), issue('b'), issue('note')] }] }
    const page = await open('/l/acme/runs', { ...RUNS, '/api/levels/acme/storage/doctor': { look } })
    expect(page.button('Menu').getAttribute('aria-label')).toBe('Menu, 2 found by Doctor')
    expect(page.button('Menu').querySelector('.badge')?.textContent).toBe('2')
    await page.press('Ctrl+\\')
    expect(page.link('Storage').textContent).toContain('2 found by Doctor')
  })
  it('and so does the group of that screen in the menu, as long as it is closed', async () => {
    const look = { at: '2026-12-22T14:00:00Z', going: false, doctors: [{ operation: 'vault.doctor', state: 'done', more: 0, issues: ['a', 'b'].map((kind) => ({ kind, message: 'x', hint: '' })) }] }
    const page = await open('/l/acme/today', { ...RUNS, '/api/levels/acme/storage/doctor': { look }, '/api/levels/acme/runs/counts': ({ query }: Asked) => counts(query.status === 'running' ? 3 : 9) })
    await later(5)
    const heading = (name: string) => page.the('nav summary', name)
    const says = (name: string) => [...heading(name).querySelectorAll('.badge')].map((one) => [one.textContent?.trim(), one.getAttribute('title')])
    expect([says('Safety and admin'), says('Operations'), says('Data')]).toEqual([[['2 found by Doctor', '2 found by Doctor']], [['3 running', '3 running']], []])
    const name = (of: string) => [...heading(of).childNodes].find((one) => one.textContent)?.textContent
    expect([name('Safety and admin'), name('Data')]).toEqual(['Safety and admin ', 'Data']) // Edge tells a screen reader of no space that is a text of its own
    await page.click(heading('Safety and admin'))
    expect([says('Safety and admin'), page.link('Storage').querySelector('.badge')?.textContent]).toEqual([[], '2 found by Doctor'])
  })
  it('gives the focus from its button to the other one, so that the same key takes it back', async () => {
    const page = await open('/l/acme/runs', RUNS)
    page.button('Fold the menu').focus()
    await page.click(page.button('Fold the menu'))
    expect(focused()).toContain('Menu')
    await page.click(page.button('Menu'))
    expect(focused()).toContain('Fold the menu')
  })
  it('loses the focus to the page when the window has no room for it any more', async () => {
    const page = await open('/l/acme/runs', RUNS)
    page.link('Vault').focus()
    widen(700)
    await settled()
    expect(menu(page)).toBe(0)
    expect(document.activeElement).toBe(page.the('main', ''))
  })
  it('of an archived level opens as any other', async () => {
    widen(700)
    const page = await open('/l/old/runs', { '/api/start': { ...START, levels: [...START.levels, level('old', 4, null, { status: 'archived' })] } })
    await page.press('Ctrl+\\')
    expect(menu(page)).toBe(1)
  })
})
