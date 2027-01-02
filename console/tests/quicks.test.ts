// Pinned and Recent at the top of a level's menu (`src/shell/QuickLists.vue`): what stands in them, that they are
// there with the menu and move nothing, and all that the mouse and the keyboard do with a line.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { type Answers, type Asked, close, goTo, later, level as aLevel, open as opened, openLate, refused, settled, type ShownPage, START } from './page'
import { keysNow } from '../src/keys'
import { start } from '../src/levels'
import { lookAgain } from '../src/pages'
import { addresses, SAMPLES } from './addresses'
import { kept, Level } from './pinned'
import { widen } from './width'

afterEach(close)
/** Vue takes no event of the very moment in which a page opened. */
const open = async (address: string, answers?: Answers) => {
  const page = await opened(address, answers)
  await later(5)
  return page
}
const at = () => location.pathname + location.search
const plain = (one: Element | null | undefined) => (one?.textContent ?? '').replace(/\s+/g, ' ').trim()
const box = (page: ShownPage, name: 'Pinned' | 'Recent') => page.the('nav details.quicks', name) as HTMLDetailsElement
/** What its lines are called. */
const names = (page: ShownPage, name: 'Pinned' | 'Recent') => [...box(page, name).querySelectorAll('.quick-line .nav-label')].map(plain)
const line = (page: ShownPage, name: 'Pinned' | 'Recent', called: string) => [...box(page, name).querySelectorAll<HTMLElement>('.quick-line a.nav')].find((one) => plain(one).includes(called)) as HTMLElement
const notice = (page: ShownPage) => page.all('.notice').map(plain).join()
const nav = (page: ShownPage) => page.the('nav', '')
const over = (page: ShownPage) => { nav(page).dispatchEvent(new PointerEvent('pointerenter', { pointerType: 'mouse' })); return settled() }
const off = (page: ShownPage) => { nav(page).dispatchEvent(new PointerEvent('pointerleave', { pointerType: 'mouse' })); return settled() }
const focus = () => plain(document.activeElement)
const openGroups = (page: ShownPage) => page.all<HTMLDetailsElement>('nav details.menu-group').filter((one) => one.open).map((one) => plain(one.querySelector('summary')).replace(/\d+$/, ''))

const PINS = () => [kept('queries', 'Queries'), kept('document:DOC1', 'Kế hoạch quý'), kept('runs?status=failed', 'Runs and jobs: Status failed'), kept('query:Q1', 'sales_by_day')]
const RECENT = () => [kept('vault', 'Vault'), kept('tasks', 'Tasks'), kept('document:DOC2', 'Notes'), kept('runs/R1', 'dataset.write sales'), ...['lakes', 'library', 'projects', 'runtimes', 'tools', 'search'].map((page) => kept(page, page))]
const some = () => new Level({ pins: PINS(), recent: RECENT() })

describe('the two lists', () => {
  it('stand above the groups, each open: the pins in their order, and the last eight that were opened', async () => {
    const page = await open('/l/acme/today', some().answers)
    expect(page.all('nav details').slice(0, 3).map((one) => plain(one.querySelector('summary')).replace(/\d+$/, ''))).toEqual(['Pinned', 'Recent', 'Home'])
    expect([box(page, 'Pinned').open, box(page, 'Recent').open]).toEqual([true, true])
    expect(names(page, 'Pinned')).toEqual(['Queries', 'Kế hoạch quý', 'Runs and jobs: Status failed', 'sales_by_day'])
    expect(names(page, 'Recent')).toEqual(['Vault', 'Tasks', 'Notes', 'dataset.write sales', 'lakes', 'library', 'projects', 'runtimes'])
    expect(plain(box(page, 'Recent').querySelector('a.quick-all'))).toBe('All of them10')
    expect(line(page, 'Pinned', 'Queries').getAttribute('title')).toBe('page. G, then 1')
    expect(line(page, 'Pinned', 'sales').querySelector('.go-key')?.textContent).toBe('4')
  })
  it('are there with the menu, and were asked for once', async () => {
    const page = await open('/l/acme/today', some().answers)
    expect(names(page, 'Pinned')).toHaveLength(4)
    expect(page.of('/pages').map(({ query }) => query)).toEqual([{ limit: '20' }])
  })
  it('keep another level’s menu waiting for a quarter of a second, and no longer', async () => {
    const [its, other] = [some(), new Level({ name: 'borealis', pins: PINS() })]
    let say: (() => void) | undefined
    const page = await open('/l/acme/today', { ...its.answers, ...other.answers, [other.at]: () => new Promise((done) => { say = () => done(other.pages()) }) })
    await page.press('Alt+3')
    await later(240)
    expect(at()).toBe('/l/acme/today')
    await later(10)
    expect([at(), box(page, 'Pinned').open]).toEqual(['/l/borealis/today', false])
    say?.()
    await settled()
    expect([box(page, 'Pinned').open, plain(box(page, 'Pinned').querySelector('summary')), page.of('/borealis/pages').length]).toEqual([false, 'Pinned4', 1])
  })
  it('are as the level has them now when one comes back to it', async () => {
    const [its, other] = [some(), new Level({ name: 'borealis' })]
    const page = await open('/l/acme/today', { ...its.answers, ...other.answers })
    await page.press('Alt+3')
    await later(3000)
    its.pins = its.pins.slice(1) // in another tab
    const seen = new Set<string>()
    const watcher = new MutationObserver(() => { if (at().startsWith('/l/acme')) seen.add(page.all('nav .quick-line[data-list=Pinned] .nav-label').map(plain).join()) })
    watcher.observe(document.body, { subtree: true, childList: true })
    await page.press('Alt+2')
    watcher.disconnect()
    expect([...seen].filter(Boolean)).toEqual([its.pins.map(({ name }) => name).join()])
  })
  it('that come after the menu was drawn open nothing under the mouse: they stay closed until another page opens', async () => {
    const its = some()
    let say: (() => void) | undefined
    const page = await openLate('/l/acme/today', { ...its.answers, [its.at]: () => new Promise((done) => { say = () => done(its.pages()) }) })
    expect([box(page, 'Pinned').open, box(page, 'Recent').open, plain(box(page, 'Pinned').querySelector('summary'))]).toEqual([false, false, 'Pinned'])
    say?.()
    await settled()
    expect([box(page, 'Pinned').open, box(page, 'Recent').open, plain(box(page, 'Pinned').querySelector('summary'))]).toEqual([false, false, 'Pinned4'])
    await page.click(page.the('nav summary', 'Recent'))
    expect(box(page, 'Recent').open).toBe(true)
    expect(page.left.get('/api/levels/acme/screens/menu') ?? {}).toEqual({}) // which is how they are by default
    await goTo('/l/acme/runs')
    expect([box(page, 'Pinned').open, names(page, 'Pinned').length]).toEqual([true, 4])
  })
  it('that come late open not while the mouse is in the menu, whatever page opens, but once it has left', async () => {
    const its = some()
    let say: (() => void) | undefined
    const page = await openLate('/l/acme/today', { ...its.answers, [its.at]: () => new Promise((done) => { say = () => done(its.pages()) }) })
    await over(page)
    say?.()
    await settled()
    await goTo('/l/acme/runs')
    expect([box(page, 'Pinned').open, box(page, 'Recent').open]).toEqual([false, false])
    await off(page)
    expect([box(page, 'Pinned').open, box(page, 'Recent').open]).toEqual([true, true])
  })
  it('are never those of a question from before a change, however late its answer comes', async () => {
    const its = some()
    const held: (() => void)[] = []
    const page = await openLate('/l/acme/today', { ...its.answers, [its.at]: () => { const said = its.pages(); return new Promise((done) => { held.push(() => done(said)) }) } })
    its.pins = its.pins.slice(1)
    void lookAgain() // this page changed something
    await settled()
    expect(held).toHaveLength(2)
    held[1]?.()
    await settled()
    held[0]?.()
    await settled()
    expect(names(page, 'Pinned')).toEqual(its.pins.map(({ name }) => name))
  })
  it('say nothing of a question from before a change that failed once they were known', async () => {
    const its = some()
    const held: ((said: unknown) => void)[] = []
    const page = await openLate('/l/acme/today', { ...its.answers, [its.at]: () => new Promise((done) => { held.push(done) }) })
    void lookAgain() // this page changed something
    await settled()
    held[1]?.(its.pages())
    await settled()
    held[0]?.(refused(503, 'CATALOG_BUSY', 'another process has it', 'Try again.'))
    await settled()
    await page.press('Ctrl+K')
    await later(500)
    expect([page.text.includes('another process has it'), page.all('.palette [role=option]').slice(0, 1).map(plain)]).toEqual([false, [expect.stringContaining('Queries')]])
  })
  it('say no more why they were not known once they are', async () => {
    const its = some()
    let isBusy = true
    const page = await open('/l/acme/today', { ...its.answers, [its.at]: () => (isBusy ? refused(503, 'CATALOG_BUSY', 'another process has it', 'Try again.') : its.pages()) })
    await page.press('Ctrl+K')
    await later(500)
    expect(page.text).toContain('another process has it')
    await page.press('Escape')
    isBusy = false
    await later(31_000)
    await page.press('Ctrl+K')
    await later(500)
    expect([page.text.includes('another process has it'), names(page, 'Pinned').length]).toEqual([false, 4])
  })
  it('say why they are not known as they are now, though they were, and ask for that in their time', async () => {
    const its = some()
    let isBusy = false
    let asks = 0
    const page = await open('/l/acme/today', { ...its.answers, [its.at]: () => {
      if (!isBusy) return its.pages()
      asks += 1
      return asks > 5 ? new Promise(() => undefined) : refused(503, 'CATALOG_BUSY', 'another process has it', 'Try again.') // who asks without end hears no more
    } })
    isBusy = true
    await later(31_000)
    expect(asks).toBe(2) // as the page was counted as opened, and half a minute after that
    await page.press('Ctrl+K')
    await later(500)
    expect([page.text.includes('another process has it'), names(page, 'Pinned').length]).toEqual([true, 4])
  })
  it('say why they are not known, where the level can’t say', async () => {
    const page = await open('/l/acme/today', { '/api/levels/acme/pages': refused(503, 'CATALOG_BUSY', 'another process has it', 'Try again.') })
    expect(page.all('nav .quick-line')).toEqual([])
    expect(plain(box(page, 'Pinned'))).toContain('It can’t be told now what is pinned here. another process has it')
    expect(openGroups(page)).toEqual(['Home']) // the menu goes on without them
  })
  it('keep what was told last, whatever comes late of a question from before', async () => {
    const its = some()
    const late: (() => void)[] = []
    let isSlow = false
    const page = await open('/l/acme/vault', { ...its.answers, [its.at]: () => {
      const said = its.pages()
      return isSlow ? new Promise((done) => { late.push(() => done(said)) }) : said
    } })
    isSlow = true
    await later(2100) // the page was open for two seconds: the lists are asked for again, and that takes long
    await goTo('/l/acme/tools') // whose pin waits for the same answer
    expect(late).toHaveLength(1)
    isSlow = false
    await page.press('Alt+.')
    expect(names(page, 'Pinned')).toContain('tools')
    for (const say of late) say()
    await settled()
    expect(names(page, 'Pinned')).toContain('tools')
  })
  it('are asked for once in half a minute for all who show them, and no less where the menu is folded', async () => {
    const its = some()
    const page = await open('/l/acme/knowledge', { ...SAMPLES.knowledge?.answers, ...its.answers })
    await later(3000) // what was open for two seconds is told of, and they are asked for after that
    const asked = () => page.of('/acme/pages').length
    const first = asked()
    await later(30_000)
    expect(asked()).toBe(first + 1)
    await page.press('Ctrl+\\')
    its.pins = [kept('library', 'Library'), ...its.pins] // in another tab
    await later(30_000)
    expect(asked()).toBe(first + 2)
    for (const key of ['g', '1']) await page.press(key)
    expect(at()).toBe('/l/acme/library')
  })
  it('are asked for at once as their reader comes back from another tab', async () => {
    const its = some()
    const page = await open('/l/acme/today', its.answers)
    await later(5000)
    const isHidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(true)
    document.dispatchEvent(new Event('visibilitychange'))
    its.pins = [kept('library', 'Library'), ...its.pins]
    isHidden.mockRestore()
    document.dispatchEvent(new Event('visibilitychange'))
    await settled()
    for (const key of ['g', '1']) await page.press(key)
    expect(at()).toBe('/l/acme/library')
  })
  it('say on the first day what comes there, and how', async () => {
    const page = await open('/l/acme/today')
    expect(plain(box(page, 'Pinned'))).toBe('Pinned0Nothing pinned yet. Alt. on any page puts it here, and G with 1 to 9 opens it.')
    expect(plain(box(page, 'Recent'))).toBe('Recent0The pages you open stand here, the newest first.')
    expect(box(page, 'Recent').querySelector('a')).toBe(null)
  })
  it('are each level’s own, and Global has none', async () => {
    const [acme, borealis] = [some(), new Level({ name: 'borealis', pins: [kept('tools', 'Tools')] })]
    const page = await open('/l/acme/today', { ...acme.answers, ...borealis.answers })
    await page.press('Alt+3')
    expect([names(page, 'Pinned'), names(page, 'Recent')]).toEqual([['Tools'], []])
    await page.press('Alt+0')
    expect(page.all('nav .quicks')).toEqual([])
    await page.press('Alt+2')
    expect(names(page, 'Pinned')).toHaveLength(4)
  })
  it('stay closed where their reader closed them, in that level', async () => {
    const page = await open('/l/acme/today', some().answers)
    await page.click(page.the('nav summary', 'Recent'))
    expect(box(page, 'Recent').open).toBe(false)
    await later(1000)
    expect(page.left.get('/api/levels/acme/screens/menu')).toEqual({ Recent: 'shut' })
    await goTo('/l/acme/runs')
    expect(box(page, 'Recent').open).toBe(false)
  })
  it('have nothing that is open now, in both, and mark the pin of it', async () => {
    const page = await open('/l/acme/vault', some().answers)
    expect(names(page, 'Recent')).not.toContain('Vault')
    expect(names(page, 'Recent')).toHaveLength(8)
    await goTo('/l/acme/runs?status=failed')
    expect(names(page, 'Recent')[0]).toBe('Vault')
    expect(page.all('nav [aria-current=page]').map(plain)).toEqual(['Runs and jobs: Status failed3'])
    expect(page.all('nav details.menu-group [aria-current=true]').map(plain)).toEqual([expect.stringContaining('Runs and jobs')])
    await goTo('/l/acme/runs') // another page than its pin
    expect(page.all('nav [aria-current=page]').map(plain)).toEqual([expect.stringMatching(/^28\s?Runs and jobs/)])
  })
  it('have a thing that is open by whatever its address calls it', async () => {
    const its = new Level({ pins: [kept('query:Q1', 'sales_by_day')], recent: [kept('document:DOC2', 'Notes'), kept('vault', 'Vault')] })
    const page = await open('/l/acme/queries/sales_by_day', its.answers)
    expect(page.all('nav .quicks [aria-current=page]').map(plain)).toEqual(['sales_by_day1'])
    await goTo('/l/acme/documents/DOC2')
    expect(names(page, 'Recent')).toEqual(['Vault'])
  })
  it('have nothing of what is open beside the page either', async () => {
    const page = await open('/l/acme/vault', some().answers)
    await page.press('Alt+J')
    await settled()
    expect(names(page, 'Recent')).not.toContain('Vault')
    await goTo('/l/acme/library') // the page beside stays
    expect(names(page, 'Recent')).not.toContain('Vault')
  })
  it('open a list without a filter with all of it, however it was left', async () => {
    const its = new Level({ pins: [kept('runs', 'Runs and jobs'), kept('runs?status=failed', 'Runs and jobs: Status failed')] })
    const page = await open('/l/acme/today', { ...its.answers, '/api/levels/acme/screens/runs': { kept: { status: 'failed' }, names: {}, gone: [] } })
    await page.click(line(page, 'Pinned', 'Status failed'))
    expect(at()).toBe('/l/acme/runs?status=failed')
    await page.click(line(page, 'Pinned', 'Runs and jobs'))
    await settled()
    expect([at(), page.all('nav [aria-current=page]').map(plain)]).toEqual(['/l/acme/runs', ['Runs and jobs1']])
  })
  it('strike through the pin of what is gone', async () => {
    const page = await open('/l/acme/today', new Level({ pins: [kept('document:DOC1', 'Old plan', { gone: true, status: 'missing' })] }).answers)
    expect([...box(page, 'Pinned').querySelectorAll('.quick-line.is-gone')].map(plain)).toEqual([expect.stringMatching(/^Old plan ?gone ?1/)])
  })
  it('mark what is Personal’s, without its prefix', async () => {
    const page = await open('/l/acme/today', new Level({ pins: [kept('query:personal:Q9', 'personal:habits')] }).answers)
    expect(names(page, 'Pinned')).toEqual(['habits'])
    expect(line(page, 'Pinned', 'habits').textContent).toMatch(/Personal/)
    expect(line(page, 'Pinned', 'habits').getAttribute('href')).toBe('/l/acme/queries/personal%3Ahabits')
  })
})

describe('nothing moves under the mouse', () => {
  it('a line of Recent that is clicked stays where it is, marked, until the mouse has left', async () => {
    const page = await open('/l/acme/today', some().answers)
    const before = names(page, 'Recent')
    await over(page)
    await page.click(line(page, 'Recent', 'Notes'))
    expect(at()).toBe('/l/acme/documents/DOC2')
    expect(names(page, 'Recent')).toEqual(before)
    expect(line(page, 'Recent', 'Notes').getAttribute('aria-current')).toBe('page')
    await later(3000)
    expect(names(page, 'Recent')).toEqual(before)
    await off(page)
    expect(names(page, 'Recent')).toEqual(before.filter((one) => one !== 'Notes').concat('tools'))
  })
  it('a line that stays in Recent has the name that it has by now', async () => {
    const its = some()
    const page = await open('/l/acme/today', its.answers)
    await over(page)
    its.recent = its.recent.map((one) => (one.id === 'DOC2' ? { ...one, name: 'Minutes' } : one))
    await lookAgain()
    await settled()
    expect(names(page, 'Recent').slice(0, 3)).toEqual(['Vault', 'Tasks', 'Minutes'])
  })
  it('nor does a group close over what is clicked', async () => {
    const page = await open('/l/acme/today', some().answers)
    await page.click(page.the('nav summary', 'Data'))
    await over(page)
    expect(openGroups(page)).toEqual(['Home', 'Data'])
    await page.click(page.the('nav details.menu-group a', 'Lakes'))
    expect(openGroups(page)).toEqual(['Home', 'Data'])
    await page.click(page.the('nav summary', 'Home')) // but by its own name
    expect(openGroups(page)).toEqual(['Data'])
    await page.click(page.the('nav summary', 'Home'))
    await off(page)
    expect(openGroups(page)).toEqual(['Home', 'Data'])
  })
  it('the menu is not scrolled for the page that one clicks', async () => {
    const page = await open('/l/acme/today', some().answers)
    const scrolled = vi.fn()
    for (const one of page.all('nav a')) one.scrollIntoView = scrolled
    await over(page)
    await page.click(line(page, 'Pinned', 'Queries'))
    await settled()
    expect(scrolled).not.toHaveBeenCalled()
    await off(page)
    await page.press('G')
    await page.press('V')
    await settled()
    expect(scrolled).toHaveBeenCalled()
  })
  it('by keyboard neither, for as long as it is in the menu', async () => {
    const page = await open('/l/acme/today', some().answers)
    const before = names(page, 'Recent')
    line(page, 'Recent', 'Vault').focus()
    await page.press('ArrowDown')
    await page.click(document.activeElement as HTMLElement) // Enter on a link
    expect(at()).toBe('/l/acme/tasks')
    expect([names(page, 'Recent'), focus()]).toEqual([before, 'Tasks'])
    page.the('main', '').focus()
    await later(10)
    expect(names(page, 'Recent')).not.toContain('Tasks')
  })
  it('the focus of a line that goes as the mouse leaves is the page’s then', async () => {
    const page = await open('/l/acme/today', some().answers)
    await over(page)
    line(page, 'Recent', 'Vault').focus()
    await page.click(line(page, 'Recent', 'Vault'))
    await off(page)
    await settled()
    expect(names(page, 'Recent')).not.toContain('Vault')
    expect(document.activeElement).toBe(page.the('main', ''))
  })
})

describe('by keyboard', () => {
  it('the arrows, Home and End walk all that shows, and Enter is the link’s', async () => {
    const page = await open('/l/acme/today', some().answers)
    line(page, 'Pinned', 'sales').focus()
    await page.press('ArrowDown')
    expect(focus()).toBe('Recent8')
    await page.press('ArrowDown')
    expect(focus()).toBe('Vault')
    await page.press('ArrowUp')
    await page.press('ArrowUp')
    expect(focus()).toBe('sales_by_day4')
    await page.press('Home')
    expect(focus()).toBe('Pinned4')
    await page.press('ArrowUp')
    expect(focus()).toBe('Pinned4')
    await page.press('End')
    expect(focus()).toMatch(/^Safety and admin/)
  })
  it('Alt+. takes a pin off, and the focus goes to the next one, or to the one before', async () => {
    const its = some()
    const page = await open('/l/acme/today', its.answers)
    line(page, 'Pinned', 'Kế hoạch').focus()
    await page.press('Alt+.')
    expect(its.sent).toEqual([['unpin', { id: 'DOC1' }]])
    expect(notice(page)).toContain('“Kế hoạch quý” is no longer pinned.')
    expect([names(page, 'Pinned').length, focus()]).toEqual([3, 'Runs and jobs: Status failed2'])
    await later(1000)
    line(page, 'Pinned', 'sales').focus()
    await page.press('Alt+.')
    expect(focus()).toBe('Runs and jobs: Status failed2')
    await page.press('Ctrl+Z')
    expect(names(page, 'Pinned')).toHaveLength(3)
  })
  it('F1 says what Alt+. does with the line, and that it pins the page once one is out of the menu', async () => {
    const page = await open('/l/acme/today', some().answers)
    line(page, 'Pinned', 'Kế hoạch').focus()
    const said = () => keysNow().flatMap(({ lines, later: how }) => [...lines.filter(({ keys }) => keys === 'Alt+.').map(({ does }) => does), ...how?.startsWith('Once') ? [how] : []])
    expect(said()).toEqual(['Once you are out of here: Alt+., Pin this page.', 'Take the pin off'])
    page.the('main', '').focus()
    expect(said()).toEqual(['Pin this page'])
  })
  it('the last pin that goes leaves the focus on the name of the list', async () => {
    const page = await open('/l/acme/today', new Level({ pins: [kept('tools', 'Tools')] }).answers)
    line(page, 'Pinned', 'Tools').focus()
    await page.press('Alt+.')
    expect(focus()).toBe('Pinned0')
  })
  it('Alt+. pins a line of Recent, which goes from there', async () => {
    const its = some()
    const page = await open('/l/acme/today', its.answers)
    line(page, 'Recent', 'Notes').focus()
    await page.press('Alt+.')
    expect(its.sent).toEqual([['pin', { id: 'DOC2' }]])
    expect(names(page, 'Pinned').at(-1)).toBe('Notes')
    expect(names(page, 'Recent')).not.toContain('Notes')
    expect(focus()).toBe('dataset.write sales')
    expect(notice(page)).toContain('Pinned as “Notes”: G 5 opens it.')
  })
  it('a pin is picked up with Space, moved with the arrows and set down with Space', async () => {
    const its = some()
    const page = await open('/l/acme/today', its.answers)
    line(page, 'Pinned', 'Queries').focus()
    await page.press(' ')
    expect(notice(page)).toContain('“Queries” is picked up. Up and Down move it, Space sets it down, Esc puts it back.')
    await page.press('ArrowDown')
    await page.press('ArrowDown')
    expect([names(page, 'Pinned'), focus()]).toEqual([['Kế hoạch quý', 'Runs and jobs: Status failed', 'Queries', 'sales_by_day'], 'Queries3'])
    expect(plain(nav(page).querySelector('[role=status]'))).toBe('“Queries” is number 3 of 4.')
    expect(its.sent).toEqual([])
    await page.press(' ')
    expect(its.sent).toEqual([['move', { page: 'queries', place: 3 }]])
    expect(notice(page)).toContain('“Queries” is number 3 now.')
    expect([names(page, 'Pinned')[2], focus()]).toEqual(['Queries', 'Queries3'])
    await page.press('Ctrl+Z')
    expect(names(page, 'Pinned')[0]).toBe('Queries')
  })
  it.each(['Escape', 'Tab'])('%s puts it back', async (key) => {
    const its = some()
    const page = await open('/l/acme/today', its.answers)
    line(page, 'Pinned', 'Queries').focus()
    await page.press(' ')
    await page.press('ArrowDown')
    await page.press(key)
    expect([names(page, 'Pinned')[0], its.sent, page.all('.is-moving').length]).toEqual(['Queries', [], 0])
  })
  it('a pin in the air goes back as the focus leaves the menu, by whatever way', async () => {
    const its = some()
    const page = await open('/l/acme/today', its.answers)
    line(page, 'Pinned', 'Queries').focus()
    await page.press(' ')
    await page.press('ArrowDown')
    page.all('main').at(0)?.focus()
    await settled()
    expect([names(page, 'Pinned')[0], page.all('.is-moving').length, its.sent]).toEqual(['Queries', 0, []])
  })
  it('a key that is held does it once', async () => {
    const its = some()
    const page = await open('/l/acme/today', its.answers)
    line(page, 'Pinned', 'Queries').focus()
    const hold = async (key: string) => { for (const repeat of [false, true, true]) await page.press(key, undefined, repeat) }
    await hold(' ') // picks it up, and does not set it down
    expect([page.all('.is-moving').length, its.sent]).toEqual([1, []])
    await page.press('ArrowDown')
    await hold(' ')
    expect([page.all('.is-moving').length, its.sent]).toEqual([0, [['move', { page: 'queries', place: 2 }]]])
    await later(1000)
    await hold('Alt+.') // takes this one off, and not the next, which has the focus by then
    await later(1000)
    await page.press('Alt+.', undefined, true)
    expect(its.sent.slice(1)).toEqual([['unpin', { page: 'queries' }]])
  })
  it('a pin that was set down never goes back in between, though the lists are asked for once more', async () => {
    const its = some()
    const held: (() => void)[] = []
    let holds = false
    const page = await open('/l/acme/today', { ...its.answers, [its.at]: (asked: Asked) => {
      const said = its.pages(asked)
      return holds ? new Promise((done) => { held.push(() => done(said)) }) : said
    } })
    line(page, 'Pinned', 'Queries').focus()
    await page.press(' ')
    await page.press('ArrowDown')
    holds = true
    await page.press(' ')
    void lookAgain() // as what was open for two seconds does: it ends the question before
    await later(50)
    held[0]?.()
    await settled()
    expect([names(page, 'Pinned')[1], focus()]).toEqual(['Queries', 'Queries2'])
    held.at(-1)?.()
    await settled()
    expect([names(page, 'Pinned')[1], focus()]).toEqual(['Queries', 'Queries2'])
    holds = false
    await page.press('Ctrl+Z') // and nothing holds it there once that is known
    expect(names(page, 'Pinned')[0]).toBe('Queries')
  })
  it('a line that has the focus keeps it as the list changes under it, or gives it to the next', async () => {
    const its = some()
    const page = await open('/l/acme/today', its.answers)
    line(page, 'Pinned', 'Kế hoạch').focus()
    its.pins = [...its.pins.slice(1), ...its.pins.slice(0, 1)] // elsewhere
    await lookAgain()
    await settled()
    expect([names(page, 'Pinned')[0], focus()]).toEqual(['Kế hoạch quý', 'Kế hoạch quý1'])
    its.pins = its.pins.slice(1)
    await lookAgain()
    await settled()
    expect(focus()).toBe('Runs and jobs: Status failed1')
  })
  it('set down where it was, it changes nothing', async () => {
    const its = some()
    const page = await open('/l/acme/today', its.answers)
    line(page, 'Pinned', 'Queries').focus()
    for (const key of [' ', 'ArrowUp', 'Enter']) await page.press(key)
    expect([at(), its.sent, page.all('.is-moving').length]).toEqual(['/l/acme/today', [], 0])
  })
  it('stays where it was set down while that is being kept, and goes back when it is refused', async () => {
    const its = some()
    let say: (() => void) | undefined
    const page = await open('/l/acme/today', { ...its.answers, [`POST ${its.at}/move`]: () => new Promise((done) => { say = () => done(refused(503, 'CATALOG_BUSY', 'another process has it', 'Try again.')) }) })
    line(page, 'Pinned', 'Queries').focus()
    for (const key of [' ', 'ArrowDown', ' ']) await page.press(key)
    expect(names(page, 'Pinned')[1]).toBe('Queries')
    say?.()
    await settled()
    expect([names(page, 'Pinned')[0], notice(page)]).toEqual(['Queries', expect.stringContaining('another process has it')])
  })
  it('F2 gives the pin of a filtered list another name, and takes it back with none', async () => {
    const its = some()
    const page = await open('/l/acme/today', its.answers)
    line(page, 'Pinned', 'Status failed').focus()
    await page.press('F2')
    const field = page.the('dialog input', 'Name of this pin') as HTMLInputElement
    expect([field.value, field.placeholder, document.activeElement]).toEqual(['', 'Runs and jobs: Status failed', field])
    await page.fill('Name of this pin', 'Failed')
    await page.press('Enter')
    expect(its.sent).toEqual([['rename', { page: 'runs?status=failed', name: 'Failed' }]])
    expect(names(page, 'Pinned')[2]).toBe('Failed')
    expect([notice(page), focus()]).toEqual([expect.stringContaining('The pin is called “Failed” now.'), 'Failed3'])
    await page.press('Ctrl+Z')
    expect(names(page, 'Pinned')[2]).toBe('Runs and jobs: Status failed')
  })
  it('a name for a pin that was taken off meanwhile is refused in words for who types it, who still sees what it was for', async () => {
    const its = some()
    const page = await open('/l/acme/today', its.answers)
    line(page, 'Pinned', 'Status failed').focus()
    await page.press('F2')
    its.pins = without(its.pins, 'Runs and jobs: Status failed') // in a terminal
    await page.fill('Name of this pin', 'Failed')
    await page.press('Enter')
    await lookAgain()
    await settled()
    const box = page.all('dialog')[0]
    expect(plain(box)).toContain('this list is pinned no more')
    expect(plain(box)).toContain('Pin it again, and then give it a name.')
    expect([plain(box).includes('toft artifacts'), plain(box?.querySelector('.muted')), (page.the('dialog input', 'Name of this pin') as HTMLInputElement).value]).toEqual([false, 'Runs and jobs: Status failed', 'Failed'])
  })
  it('F2 shows what the pin is, with nothing hidden in it that acts', async () => {
    const page = await open('/l/acme/today', new Level({ pins: [kept('artifacts?tags=a%E2%80%AEb', 'Artifacts: Tag a\u202eb')] }).answers)
    line(page, 'Pinned', 'Artifacts').focus()
    await page.press('F2')
    const field = page.the('dialog input', 'Name of this pin') as HTMLInputElement
    expect([field.placeholder, plain(page.all('dialog .muted')[0])]).toEqual(['Artifacts: Tag a⟨202E⟩b', 'Artifacts: Tag a⟨202E⟩b'])
  })
  it('F2 on any other pin says where its name comes from', async () => {
    const its = some()
    const page = await open('/l/acme/today', its.answers)
    line(page, 'Pinned', 'Kế hoạch').focus()
    await page.press('F2')
    expect([page.all('dialog').length, its.sent]).toEqual([0, []])
    expect(notice(page)).toContain('This pin has the name of its note. Rename it on its own page, and the pin follows.')
  })
  it('F1 says the keys of the line that has the focus', async () => {
    const page = await open('/l/acme/today', some().answers)
    line(page, 'Pinned', 'Status failed').focus()
    await page.press('F1')
    const sheet = plain(page.all('.key-sheet, .sheet, dialog').at(-1))
    for (const words of ['Take the pin off', 'Pick it up, to move it', 'Give it a name', 'Walk the menu']) expect(sheet).toContain(words)
  })
})

const LINE = 27
/** Lines of a height, as a browser lays them out. */
function laidOut(page: ShownPage): void {
  const pins = box(page, 'Pinned').querySelector('.quick-pins') as HTMLElement
  pins.getBoundingClientRect = () => ({ top: 100, height: LINE * pins.children.length }) as DOMRect
}
function point(one: Element, kind: string, y: number, more: PointerEventInit = {}): Promise<void> {
  one.dispatchEvent(new PointerEvent(kind, { bubbles: true, cancelable: true, pointerId: 1, pointerType: 'mouse', button: 0, buttons: 1, clientX: 40, clientY: y, ...more }))
  return settled()
}

/** Pick up the pin that is `called` so and have it at `place`, from 1; and let go of it there. */
const CARRIES = {
  mouse: {
    async carry(page: ShownPage, called: string, place: number) {
      laidOut(page)
      const link = line(page, 'Pinned', called)
      await point(link, 'pointerdown', 110)
      await point(link, 'pointermove', 100 + LINE * (place - 1) + 5)
    },
    letGo: (page: ShownPage) => point(page.the('main h1', ''), 'pointerup', 110),
  },
  keys: {
    async carry(page: ShownPage, called: string, place: number) {
      line(page, 'Pinned', called).focus()
      for (const key of [' ', 'Home', ...Array<string>(place - 1).fill('ArrowDown')]) await page.press(key)
    },
    letGo: (page: ShownPage) => page.press(' '),
  },
}
type Pins = Level['pins']
const without = (pins: Pins, name: string) => pins.filter((one) => one.name !== name)
describe.each(['mouse', 'keys'] as const)('a pin that is in the air by %s as the lists change elsewhere', (by) => {
  const { carry, letGo } = CARRIES[by]
  /** What becomes of the pins once “Queries” is at the last of their four places, or at another. */
  const CHANGES: [what: string, place: number, to: (pins: Pins) => Pins, sent: unknown[]][] = [
    ['one that stands after it goes', 4, (pins) => without(pins, 'sales_by_day'), [['move', { page: 'queries', place: 3 }]]],
    ['all others go', 4, (pins) => pins.slice(0, 1), []],
    ['one more is there', 4, (pins) => [...pins, kept('tools', 'Tools')], [['move', { page: 'queries', place: 4 }]]],
    ['they are in another order', 2, (pins) => [...pins].reverse(), [['move', { page: 'queries', place: 2 }]]],
    ['it stands there already', 2, (pins) => [...pins.slice(1, 2), ...pins.slice(0, 1), ...pins.slice(2)], []],
    ['it goes itself', 4, (pins) => without(pins, 'Queries'), []],
  ]
  it.each(CHANGES)('is set down in a place that there is, or is back: %s', async (_, place, to, sent) => {
    const its = some()
    const page = await open('/l/acme/today', its.answers)
    await carry(page, 'Queries', place)
    expect([names(page, 'Pinned')[place - 1], page.all('.is-moving').length]).toEqual(['Queries', 1])
    its.pins = to(its.pins)
    await lookAgain()
    await settled()
    await letGo(page)
    expect([its.sent, page.all('.is-moving').length, names(page, 'Pinned')]).toEqual([sent, 0, its.pins.map(({ name }) => name)])
    if (!names(page, 'Pinned').includes('Kế hoạch quý')) return
    await later(1000)
    await carry(page, 'Kế hoạch', names(page, 'Pinned')[0] === 'Kế hoạch quý' ? 2 : 1) // and the next one that is carried is the one that moves
    await letGo(page)
    expect(its.sent.at(-1)).toEqual(['move', { id: 'DOC1', place: expect.any(Number) }])
  })
  it('is back, with the reason, where the level was archived meanwhile', async () => {
    const its = some()
    const page = await open('/l/acme/today', its.answers)
    await carry(page, 'Queries', 3)
    start.value = { ...START, levels: START.levels.map((one) => (one.name === 'acme' ? aLevel('acme', one.number ?? 1, null, { status: 'archived' }) : one)) } as typeof start.value
    await settled()
    await letGo(page)
    expect([its.sent, page.all('.is-moving').length, names(page, 'Pinned')[0], notice(page)]).toEqual([[], 0, 'Queries', expect.stringContaining('acme is archived')])
  })
})
it.each([' ', 'Enter', 'Escape', 'ArrowDown'])('of a pin that went while the keys had it, %s is about that one still, but for a step, which walks on', async (key) => {
  const its = some()
  const page = await open('/l/acme/today', its.answers)
  await CARRIES.keys.carry(page, 'Queries', 1)
  its.pins = without(its.pins, 'Queries')
  await lookAgain()
  await settled()
  expect([focus(), notice(page), page.all('.is-moving').length]).toEqual(['Kế hoạch quý1', '', 0])
  await page.press(key)
  expect([at(), its.sent, page.all('.is-moving').length, focus()]).toEqual(['/l/acme/today', [], 0, key === 'ArrowDown' ? 'Runs and jobs: Status failed2' : 'Kế hoạch quý1'])
  await page.press(' ') // and the next one is for this line
  expect(page.all('.is-moving')).toHaveLength(1)
})
it('of a pin that the keys have, the number is the one it has by now, and a step goes from there', async () => {
  const its = some()
  const page = await open('/l/acme/today', its.answers)
  await CARRIES.keys.carry(page, 'Queries', 4)
  its.pins = without(its.pins, 'sales_by_day')
  await lookAgain()
  await settled()
  const said = () => plain(nav(page).querySelector('[role=status]'))
  expect(said()).toBe('“Queries” is number 3 of 3.')
  await page.press('ArrowUp')
  expect([said(), names(page, 'Pinned')[1]]).toEqual(['“Queries” is number 2 of 3.', 'Queries'])
})
it.each(['mouse', 'keys'] as const)('a pin that went while it was in the air by %s is not there again as it comes back', async (by) => {
  const its = some()
  const page = await open('/l/acme/today', its.answers)
  await CARRIES[by].carry(page, 'Queries', 3)
  const all = its.pins
  for (const pins of [without(all, 'Queries'), all]) {
    its.pins = pins
    await lookAgain()
    await settled()
  }
  expect([page.all('.is-moving').length, names(page, 'Pinned')[0], plain(nav(page).querySelector('[role=status]'))]).toEqual([0, 'Queries', ''])
  await CARRIES[by].letGo(page)
  expect([its.sent, page.all('.is-moving').length, names(page, 'Pinned')[0]]).toEqual([[], 0, 'Queries'])
})
it('the notice that a pin is picked up goes with the menu', async () => {
  const page = await open('/l/acme/today', some().answers)
  await CARRIES.keys.carry(page, 'Queries', 2)
  widen(700)
  await settled()
  expect([page.all('nav').length, notice(page)]).toEqual([0, ''])
})
it.each([['Escape', 'ArrowDown'], [' ', 'ArrowUp'], [' ', 'ArrowDown']])('the notice that a pin is picked up goes with %s after %s', async (key, before) => {
  const page = await open('/l/acme/today', some().answers)
  line(page, 'Pinned', 'Queries').focus()
  await page.press(' ')
  await page.press(before)
  expect(notice(page)).toContain('is picked up')
  await page.press(key)
  expect(notice(page)).not.toContain('is picked up')
})

describe('by mouse', () => {
  const button = (page: ShownPage, list: 'Pinned' | 'Recent', called: string) => line(page, list, called).parentElement?.querySelector('button') as HTMLButtonElement
  it('a button beside each line takes the pin off, or pins it, and is no stop of Tab', async () => {
    const its = some()
    const page = await open('/l/acme/today', its.answers)
    expect([button(page, 'Pinned', 'Queries').getAttribute('aria-label'), button(page, 'Recent', 'Vault').getAttribute('aria-label')]).toEqual(['Take the pin of Queries off', 'Pin Vault'])
    expect(page.all('nav .quick-act').every((one) => one.tabIndex === -1)).toBe(true)
    await page.click(button(page, 'Pinned', 'Queries'))
    await later(1000)
    await page.click(button(page, 'Recent', 'Vault'))
    expect(its.sent).toEqual([['unpin', { page: 'queries' }], ['pin', { page: 'vault', title: 'Vault' }]])
    expect([names(page, 'Pinned').at(-1), at()]).toEqual(['Vault', '/l/acme/today'])
  })
  it('a pin is dragged to another place, and that is no click', async () => {
    const its = some()
    const page = await open('/l/acme/today', its.answers)
    laidOut(page)
    const link = line(page, 'Pinned', 'Queries')
    await point(link, 'pointerdown', 110)
    await point(link, 'pointermove', 113)
    expect(page.all('.is-moving')).toEqual([])
    await point(link, 'pointermove', 100 + LINE * 2 + 5)
    expect([names(page, 'Pinned')[2], page.all('.is-moving').length, its.sent]).toEqual(['Queries', 1, []])
    void point(link, 'pointerup', 100 + LINE * 2 + 5)
    await page.click(link) // a browser sends it at once
    expect([its.sent, at(), page.all('.is-moving').length]).toEqual([[['move', { page: 'queries', place: 3 }]], '/l/acme/today', 0])
    await later(1000)
    await page.click(link) // and the next click is one
    expect(at()).toMatch(/^\/l\/acme\/queries/)
  })
  // the menu hears nothing of it: a browser takes back the capture of a pointer as what it pressed is moved
  it.each([['over the page beside', 'pointerup', {}, ['move', { page: 'queries', place: 3 }]], ['over the page beside after Esc', 'pointerup', {}, null], ['outside of the window', 'pointermove', { buttons: 0 }, null]] as const)('a pin that is let go %s is carried no more, and the next click on a line opens it', async (where, kind, more, sent) => {
    const its = some()
    const page = await open('/l/acme/today', its.answers)
    laidOut(page)
    const [link, beside] = [line(page, 'Pinned', 'Queries'), page.the('main h1', '')]
    await point(link, 'pointerdown', 110)
    await point(link, 'pointermove', 100 + LINE + 5)
    await point(beside, 'pointermove', 100 + LINE * 2 + 5, { clientX: 700 })
    expect(names(page, 'Pinned')[2]).toBe('Queries') // it follows out there too
    if (where.endsWith('Esc')) await page.press('Escape')
    await point(beside, kind, 100 + LINE * 2 + 5, { clientX: 700, ...more })
    await later(1000)
    expect([its.sent, page.all('.is-moving').length, at()]).toEqual([sent ? [sent] : [], 0, '/l/acme/today'])
    await point(beside, 'pointermove', 110, { clientX: 700, buttons: 0 })
    await page.click(line(page, 'Recent', 'Vault')) // as Enter does: with no press of the mouse before it
    expect([its.sent.length, at()]).toEqual([sent ? 1 : 0, '/l/acme/vault'])
  })
  it.each(['Escape', 'pointercancel'])('%s puts back what is dragged', async (by) => {
    const its = some()
    const page = await open('/l/acme/today', its.answers)
    laidOut(page)
    const link = line(page, 'Pinned', 'Queries')
    await point(link, 'pointerdown', 110)
    await point(link, 'pointermove', 400)
    expect(names(page, 'Pinned').at(-1)).toBe('Queries')
    if (by === 'Escape') await page.press('Escape')
    else await point(link, by, 400)
    await point(link, 'pointerup', 400)
    expect([names(page, 'Pinned')[0], its.sent]).toEqual(['Queries', []])
  })
  it('a pin that was let go outside of the menu stays where it was, and the next click opens it', async () => {
    const its = some()
    const page = await open('/l/acme/today', its.answers)
    laidOut(page)
    const link = line(page, 'Pinned', 'Queries')
    await point(link, 'pointerdown', 110)
    await point(link, 'pointermove', 112, { clientX: 400 }) // and the button goes up out there, which the menu never hears
    await point(link, 'pointermove', 190, { buttons: 0 })
    expect([names(page, 'Pinned')[0], page.all('.is-moving').length]).toEqual(['Queries', 0])
    await point(link, 'pointermove', 110, { buttons: 0 })
    await page.click(link)
    expect([its.sent, at()]).toEqual([[], '/l/acme/queries'])
  })
  it('a pin in the air goes back when the button is up by the time the mouse moves again', async () => {
    const its = some()
    const page = await open('/l/acme/today', its.answers)
    laidOut(page)
    const link = line(page, 'Pinned', 'Queries')
    await point(link, 'pointerdown', 110)
    await point(link, 'pointermove', 190)
    expect(page.all('.is-moving')).toHaveLength(1)
    await point(link, 'pointermove', 195, { buttons: 0 })
    await point(link, 'pointerup', 195)
    expect([names(page, 'Pinned')[0], page.all('.is-moving').length, its.sent]).toEqual(['Queries', 0, []])
  })
  it.each([['the system ended', 'pointercancel', {}], ['ended where the menu could not hear it', 'pointermove', { buttons: 0 }]] as const)('after a drag that %s the next click is one, on a line of Recent too', async (_, kind, more) => {
    const page = await open('/l/acme/today', some().answers)
    laidOut(page)
    await point(line(page, 'Pinned', 'Queries'), 'pointerdown', 110)
    await point(line(page, 'Pinned', 'Queries'), 'pointermove', 190)
    await point(line(page, 'Pinned', 'Queries'), kind, 190, more)
    await page.click(line(page, 'Recent', 'Vault'))
    expect(at()).toBe('/l/acme/vault')
  })
  it('a pin whose button went up where nobody heard it is back as the next one is pressed', async () => {
    const its = some()
    const page = await open('/l/acme/today', its.answers)
    await CARRIES.mouse.carry(page, 'Queries', 3)
    await CARRIES.mouse.carry(page, 'sales_by_day', 1)
    expect(names(page, 'Pinned').slice(0, 2)).toEqual(['sales_by_day', 'Queries'])
    await CARRIES.mouse.letGo(page)
    expect(its.sent).toEqual([['move', { id: 'Q1', place: 1 }]])
  })
  it('another pointer neither moves a pin that is in the air nor lets go of it', async () => {
    const its = some()
    const page = await open('/l/acme/today', its.answers)
    await CARRIES.mouse.carry(page, 'Queries', 2)
    const link = line(page, 'Pinned', 'Queries')
    await point(link, 'pointermove', 100 + LINE * 3 + 5, { pointerId: 2 })
    expect(names(page, 'Pinned')[1]).toBe('Queries')
    for (const kind of ['pointerup', 'pointercancel']) await point(link, kind, 100 + LINE * 3 + 5, { pointerId: 2 })
    expect([page.all('.is-moving').length, its.sent]).toEqual([1, []])
    await CARRIES.mouse.letGo(page)
    expect(its.sent).toEqual([['move', { page: 'queries', place: 2 }]])
  })
  it.each(['pressed', 'in the air'])('a pin that is %s as the menu goes is moved by nothing that the mouse does then', async (how) => {
    const its = some()
    const page = await open('/l/acme/today', its.answers)
    if (how === 'pressed') await point(line(page, 'Pinned', 'Queries'), 'pointerdown', 110)
    else await CARRIES.mouse.carry(page, 'Queries', 3)
    widen(700)
    await settled()
    expect(page.all('nav')).toEqual([])
    await point(page.the('main h1', ''), 'pointermove', 300)
    await CARRIES.mouse.letGo(page)
    expect(its.sent).toEqual([])
  })
  it('a pin that is let go beside the drawer is set down, and the drawer stays: that click is none', async () => {
    widen(900)
    const its = some()
    const page = await open('/l/acme/today', its.answers)
    await page.click(page.button('Menu'))
    const veil = page.the('[role=dialog]', 'Menu')
    await CARRIES.mouse.carry(page, 'Queries', 3)
    void point(veil, 'pointerup', 300)
    await page.click(veil) // a browser sends it at once, to what the press and its end are both in
    expect([its.sent, page.all('nav').length]).toEqual([[['move', { page: 'queries', place: 3 }]], 1])
    await later(1000)
    await page.click(veil)
    expect(page.all('nav')).toEqual([])
  })
  it('a press on the button of a line grabs no pin', async () => {
    const page = await open('/l/acme/today', some().answers)
    laidOut(page)
    await point(button(page, 'Pinned', 'Queries'), 'pointerdown', 110)
    await point(button(page, 'Pinned', 'Queries'), 'pointermove', 190)
    expect(page.all('.is-moving')).toEqual([])
  })
  it('the other buttons of the mouse, and a press on a line of Recent, drag nothing', async () => {
    const page = await open('/l/acme/today', some().answers)
    laidOut(page)
    await point(line(page, 'Pinned', 'Queries'), 'pointerdown', 110, { button: 2 })
    await point(line(page, 'Pinned', 'Queries'), 'pointermove', 300)
    await point(line(page, 'Recent', 'Vault'), 'pointerdown', 110)
    await point(line(page, 'Recent', 'Vault'), 'pointermove', 300)
    expect(page.all('.is-moving')).toEqual([])
  })
})

describe('what can’t be', () => {
  it('a thirteenth pin is refused, with the reason', async () => {
    const pins = Array.from({ length: 12 }, (_, n) => kept(`document:D${n}`, `Plan ${n}`))
    const its = new Level({ pins, recent: RECENT() })
    const page = await open('/l/acme/today', its.answers)
    line(page, 'Recent', 'Vault').focus()
    await page.press('Alt+.')
    expect(notice(page)).toContain('Twelve are pinned, and more is no shortcut. Take one off first.')
    expect([names(page, 'Pinned').length, focus()]).toEqual([12, 'Vault'])
    expect(line(page, 'Pinned', 'Plan 9').querySelector('.go-key')).toBe(null) // G has nine digits
  })
  it('a pin of what is gone says so once when it is opened, is taken off then, and offers the search', async () => {
    const its = new Level({ pins: [kept('document:DOC1', 'Old plan', { gone: true, status: 'missing' }), kept('tools', 'Tools')] })
    const page = await open('/l/acme/today', its.answers)
    await page.click(line(page, 'Pinned', 'Old plan'))
    expect(at()).toBe('/l/acme/today')
    expect(its.sent).toEqual([['unpin', { id: 'DOC1' }]])
    expect(notice(page)).toContain('“Old plan” is gone: it is in no list and not in the trash. Its pin was taken off.')
    expect(names(page, 'Pinned')).toEqual(['Tools'])
    await page.press('Alt+D')
    expect(at()).toBe('/l/acme/search')
    expect((page.the('main input[type=search], main input[type=text]', 'Search') as HTMLInputElement).value).toBe('Old plan')
  })
  it('a level that is archived keeps its lists, and none of its lines can be changed', async () => {
    const its = some()
    const levels = START.levels.map((one) => (one.name === 'acme' ? aLevel('acme', one.number ?? 1, null, { status: 'archived' }) : one))
    const page = await open('/l/acme/today', { ...its.answers, '/api/start': { ...START, levels } } as Answers)
    expect(names(page, 'Pinned')).toHaveLength(4)
    line(page, 'Pinned', 'Queries').focus()
    for (const key of ['Alt+.', ' ']) {
      await page.press('Alt+H')
      await page.press(key)
      expect([its.sent, page.all('.is-moving').length, notice(page)]).toEqual([[], 0, expect.stringContaining('archived')])
    }
    await page.press('Alt+H')
    line(page, 'Pinned', 'Status failed').focus()
    await page.press('F2')
    expect([page.all('dialog').length, notice(page)]).toEqual([0, expect.stringContaining('archived')])
  })
})

describe('on every page of a level', () => {
  const ofLevel = addresses.filter(({ address }) => address.startsWith('/l/acme/'))
  const pages = ofLevel.filter(({ path }, at) => ofLevel.findIndex((one) => one.path === path) === at)
  it.each(pages)('$address: a pin is moved by mouse and by keyboard, and Esc puts it back before all that the page does with it', async ({ address, answers }) => {
    const page = await open(address, { ...answers, ...some().answers })
    const first = () => names(page, 'Pinned')[0]
    const link = line(page, 'Pinned', 'Kế hoạch')
    const point = (kind: string, clientY: number) => { link.dispatchEvent(new PointerEvent(kind, { bubbles: true, pointerId: 1, button: 0, buttons: 1, clientY })); return settled() }
    const was = location.href
    await point('pointerdown', 10)
    await point('pointermove', -40)
    expect([first(), page.threw()]).toEqual(['Kế hoạch quý', null])
    await page.press('Escape')
    expect([first(), location.href]).toEqual(['Queries', was])
    await point('pointerup', -40)
    link.focus()
    await page.press(' ')
    await page.press('ArrowUp')
    expect([first(), page.threw()]).toEqual(['Kế hoạch quý', null])
    await page.press('Escape')
    expect([first(), location.href]).toEqual(['Queries', was])
  })
})
