// What is in the menu of a level and in Global's, and what leads from the one to the other. How it is left, and
// how it stands in a narrow window, is in `asleft.test.ts` and `drawer.test.ts`; Pinned and Recent are in
// `quicks.test.ts`.
import { afterEach, describe, expect, it } from 'vitest'
import { AT_GLOBAL, GROUPS, SCREENS } from '../src/screens'
import { close, goTo, later, level, open, type ShownPage, START } from './page'
import { widen } from './width'

afterEach(close)
const at = () => location.pathname + location.search
const plain = (one: Element | null | undefined) => (one?.textContent ?? '').replace(/\s+/g, ' ').trim()
const brand = (page: ShownPage) => page.the('nav a.brand-link', 'toft')
const openGroups = (page: ShownPage) => page.all<HTMLDetailsElement>('nav details.menu-group').filter((one) => one.open).map((one) => plain(one.querySelector('summary')).replace(/\d+$/, ''))
const current = (page: ShownPage) => page.all('nav [aria-current=page]').map(plain)
const WITH_OLD = { '/api/start': { ...START, levels: [...START.levels, level('old', 4, 'teal', { status: 'archived', archived_at: '2026-12-01T10:00:00Z' })] } }
const ctrlClick = async (link: HTMLElement) => {
  let isTheirs = false
  window.addEventListener('click', (event) => { isTheirs = !event.defaultPrevented; event.preventDefault() }, { once: true })
  link.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, ctrlKey: true }))
  await later(1000) // a click right after another is none
  return isTheirs
}

describe('in a level', () => {
  it('no menu names Global, and nor does the row of levels: the name toft leads there, and its tip says so', async () => {
    const page = await open('/l/acme/runs')
    expect(page.all('nav a, nav summary').map(plain).filter((text) => /global/i.test(text))).toEqual([])
    expect(page.all('header button').map(plain).filter((text) => /global/i.test(text))).toEqual([])
    expect(brand(page).getAttribute('href')).toBe('/global')
    expect(plain(brand(page).querySelector('.tip'))).toBe('All levels Alt0')
    expect(brand(page).getAttribute('aria-current')).toBeNull()
    await page.click(brand(page))
    expect(at()).toBe('/global')
    expect(brand(page).getAttribute('aria-current')).toBe('true')
  })
  it('the name and Alt+0 lead to where Global was left, and the browser has a click with Ctrl', async () => {
    const page = await open('/l/acme/runs')
    await page.press('Alt+0')
    expect(at()).toBe('/global') // and not to a page that asks for a level
    await page.click(page.the('nav a', 'Tenants'))
    await page.press('Alt+2')
    expect(at()).toBe('/l/acme/runs')
    expect(await ctrlClick(brand(page))).toBe(true)
    expect(at()).toBe('/l/acme/runs')
    await page.click(brand(page))
    expect(at()).toBe('/global/tenants')
  })
  it.each(AT_GLOBAL.slice(1).map(({ screen }) => screen.path))('they lead to Global’s own page of %s', async (path) => {
    const page = await open(`/l/acme/${path}`)
    await page.press('Alt+0')
    expect(at()).toBe(`/global/${path}`)
  })
  it('a menu that is folded, or has no room, leaves its way there in the header', async () => {
    const page = await open('/l/acme/runs')
    const inHeader = () => page.all('header a.to-all')
    expect(inHeader()).toEqual([])
    await page.press('Ctrl+\\')
    expect(inHeader().map((one) => [one.getAttribute('aria-label'), one.getAttribute('href'), plain(one.querySelector('.tip'))])).toEqual([['toft, all levels', '/global', 'All levels Alt0']])
    await page.click(inHeader()[0] as HTMLElement)
    expect(at()).toBe('/global')
    expect(inHeader()[0]?.getAttribute('aria-current')).toBe('true')
    await page.press('Ctrl+\\')
    widen(700)
    await later(50)
    expect(inHeader()).toHaveLength(1)
  })
  it('the groups are closed, but for the one of the page that is open', async () => {
    const page = await open('/l/acme/vault')
    expect(openGroups(page)).toEqual(['Safety and admin'])
    await goTo('/l/acme/tasks')
    expect(openGroups(page)).toEqual(['Work'])
    expect(page.all('nav details.menu-group')).toHaveLength(GROUPS.length)
    expect(current(page)).toEqual([expect.stringContaining('Tasks')])
  })
  it('a group that one opened stays open, and one that one closed again is as it was', async () => {
    const page = await open('/l/acme/vault')
    await page.click(page.the('nav summary', 'Data'))
    await goTo('/l/acme/tasks')
    expect(openGroups(page)).toEqual(['Work', 'Data'])
    await page.click(page.the('nav summary', 'Data'))
    await goTo('/l/acme/vault')
    expect(openGroups(page)).toEqual(['Safety and admin'])
    expect(page.left.get('/api/levels/acme/screens/menu') ?? {}).toEqual({})
  })
})

describe('at Global', () => {
  it('has its own pages and no groups, no Pinned and no Recent, then each level with its sign, its name and its key', async () => {
    const page = await open('/global', WITH_OLD)
    expect(page.all('nav details, nav summary')).toEqual([])
    const lines = page.all('nav a.nav').map((one) => [plain(one), one.getAttribute('href')])
    expect(lines).toEqual([
      ['Overview0', '/global'], ['ScheduleC', '/global/schedule'], ['TenantsS T', '/global/tenants'], ['Doctor and backupsS D', '/global/storage'],
      ['1PersonalAlt 1', '/l/personal/today'], ['2acmeAlt 2', '/l/acme/today'], ['3borealisAlt 3', '/l/borealis/today'], ['4old archivedAlt 4', '/l/old/today'],
    ])
    expect(page.all('nav .menu-name').map(plain)).toEqual(['Levels'])
    expect(page.all('nav .level-square').map((one) => [...one.classList].find((name) => name.startsWith('tone-')))).toEqual(['tone-personal', 'tone-blue', 'tone-brown', 'tone-teal'])
    expect(current(page)).toEqual(['Overview0'])
  })
  it('marks the page that is open, one of a tenant too', async () => {
    const page = await open('/global/tenants/acme')
    expect(current(page).at(-1)).toBe('TenantsS T')
    await goTo('/global/storage')
    expect(current(page).at(-1)).toBe('Doctor and backupsS D')
    await goTo('/global/queries') // which is in no menu
    expect(current(page)).toEqual([])
  })
  it('goes into a level where that was left, and to the same screen of one that was not open', async () => {
    const page = await open('/l/acme/runs')
    await page.press('Alt+0')
    await page.click(page.the('nav a', 'acme'))
    expect(at()).toBe('/l/acme/runs')
    await page.press('Alt+0')
    await page.click(page.the('nav a', 'Schedule'))
    expect(await ctrlClick(page.the('nav a', 'borealis'))).toBe(true)
    await page.click(page.the('nav a', 'borealis'))
    expect(at()).toBe('/l/borealis/schedule')
  })
  it('every screen that Global has is still reached by G and its letters, also those that only ask for a level', async () => {
    const page = await open('/global')
    for (const { go, path, pages } of SCREENS) {
      if (!go || !pages) continue
      await page.press('G')
      for (const letter of go.split(' ')) await page.press(letter)
      expect(at(), go).toBe(path === 'global' ? '/global' : `/global/${path === 'queries' ? 'scratch' : path}`)
      expect(page.text, go).not.toContain('There is no page')
    }
  })
})
