// Which level a pin's dialog, notice, Undo and late answer belong to: the one where they were begun, whatever is open
// by then. And what this page changes, in any level, shows in the lists at once.
import { afterEach, describe, expect, it } from 'vitest'
import { post } from '../src/api'
import { changed } from '../src/notices'
import { takenBack, type Told } from '../src/undos'
import { type Answers, type Asked, close, later, level as aLevel, open as opened, refused, settled, type ShownPage, START, undoneBy } from './page'
import { kept, Level } from './pinned'

afterEach(close)
const FAILED = 'runs?status=failed'
const CALLED = 'Runs and jobs: Status failed'
const plain = (one: Element | null | undefined) => (one?.textContent ?? '').replace(/\s+/g, ' ').trim()
const notice = (page: ShownPage) => page.all('.notice').map(plain).join()
const says = (page: ShownPage) => page.all('.pin-it').at(-1)?.getAttribute('aria-label')
const pins = (page: ShownPage) => page.all('nav .quick-line[data-list=Pinned] .nav-label').map(plain)
const [ACME, BOREALIS] = ['Alt+2', 'Alt+3']
const own = (level: Level) => level.pins.map(({ own_name }) => own_name)
const both = () => [new Level({ recent: [kept('vault', 'Vault')] }), new Level({ name: 'borealis', pins: [kept(FAILED, CALLED)], recent: [kept('vault', 'Vault')] })] as const

/** `isFolded`: the menu is, so nothing asks for the lists by itself. */
async function show(levels: readonly Level[], more: Answers = {}, { isFolded = false, at = `/l/acme/${FAILED}` } = {}): Promise<ShownPage> {
  const page = await opened(at, { ...Object.assign({}, ...levels.map(({ answers }) => answers)), ...more })
  await later(5) // Vue takes no event of the very moment in which a page opened
  if (isFolded) await page.press('Ctrl+\\')
  await settled()
  return page
}
/** An answer of `level` that comes when this says so. */
function held(level: Level, what: string): { answers: Answers; say: () => Promise<void> } {
  const waiting: (() => void)[] = []
  const answer = level.answers[what] as (asked: Asked) => unknown
  return {
    answers: { [what]: (asked: Asked) => new Promise((done) => { waiting.push(() => done(answer(asked))) }) },
    say: () => { for (const one of waiting.splice(0)) one(); return settled() },
  }
}

describe('a name that is given from the notice', () => {
  const name = async (page: ShownPage) => {
    await page.press('Alt+D')
    await page.fill('Name of this pin', 'Night')
    await page.press('Enter')
  }
  it('goes to the level of the pin, though another is open before it is asked for', async () => {
    const [acme, borealis] = both()
    const page = await show([acme, borealis])
    await page.press('Alt+.')
    await page.press(BOREALIS)
    await page.press('Alt+D')
    expect(plain(page.all('dialog').at(-1))).toContain(`In acme: ${CALLED}`)
    await page.fill('Name of this pin', 'Night')
    await page.press('Enter')
    expect([own(acme), acme.sent.at(-1), borealis.sent]).toEqual([['Night'], ['rename', { page: FAILED, name: 'Night' }], []])
    await page.press(ACME)
    expect(pins(page)).toEqual(['Night'])
  })
  it('goes there though another was open before the pin was kept', async () => {
    const [acme, borealis] = both()
    const pin = held(acme, `POST ${acme.at}/pin`)
    const page = await show([acme, borealis], pin.answers)
    await page.press('Alt+.')
    await page.press(BOREALIS)
    await pin.say()
    expect(notice(page)).toContain('In acme: artifacts.views')
    await name(page)
    expect([own(acme), borealis.sent]).toEqual([['Night'], []])
  })
  it('is taken back there', async () => {
    const [acme, borealis] = both()
    const page = await show([acme, borealis])
    await page.press('Alt+.')
    await name(page)
    await page.press(BOREALIS)
    await page.press('Ctrl+Z')
    expect([own(acme), borealis.sent]).toEqual([[undefined], []])
    await page.press(ACME)
    expect(pins(page)).toEqual([CALLED])
  })
})

describe.each([false, true])('the pin of a page, the menu folded: %s', (isFolded) => {
  it.each(['before its Undo', 'before the Undo was answered', 'before it was answered'] as const)('is as the level has it, though another was open %s', async (when) => {
    const [acme, borealis] = both()
    const pin = held(acme, `POST ${acme.at}/pin`)
    const page = await show([acme, borealis], when === 'before it was answered' ? pin.answers : {}, { isFolded })
    await page.press('Alt+.')
    if (when === 'before its Undo') {
      expect(says(page)).toBe('Take the pin off this page')
      await page.press(BOREALIS)
      await page.press('Ctrl+Z')
    } else if (when === 'before the Undo was answered') {
      let say: () => void = () => undefined
      page.answers['POST /api/levels/acme/changes/RUN1/undo'] = () => new Promise((done) => { say = () => { acme.pins = []; done({}) } })
      await page.press('Ctrl+Z')
      await page.press(BOREALIS)
      say()
      await settled()
    } else {
      await page.press(BOREALIS)
      await pin.say()
      await page.press('Ctrl+Z')
    }
    expect([acme.pins, borealis.pins.length]).toEqual([[], 1])
    await page.press(ACME)
    expect([page.all('.pin-it').length, says(page)]).toEqual([1, 'Pin this page'])
    await later(1000)
    await page.press('Alt+.')
    expect(notice(page)).toContain('Pinned as')
  })
})

it('a refusal that comes once another level is open says which it is of', async () => {
  const [acme, borealis] = both()
  acme.pins = Array.from({ length: 12 }, (_, at) => kept(`runs/R${at}`, `run ${at}`))
  const pin = held(acme, `POST ${acme.at}/pin`)
  const page = await show([acme, borealis], pin.answers)
  await page.press('Alt+.')
  await page.press(BOREALIS)
  await pin.say()
  expect(notice(page)).toContain('In acme: twelve are pinned, and more is no shortcut. Take one off first.')
  await page.press(ACME)
  expect(notice(page)).toMatch(/^Twelve are pinned/)
})

/** What one level calls its pins is said in no other, and not in Global, which has nothing that is in a level. */
describe.each([['another level', BOREALIS], ['Global', 'Alt+0']])('with %s open, no notice says a name of', (_where, elsewhere) => {
  const NAME = 'Merger with Northwind'
  const line = (page: ShownPage, called: string) => page.all('nav .quick-line[data-list=Pinned] a.nav').find((one) => plain(one).includes(called)) as HTMLElement
  const others = () => new Level({ name: 'borealis' })

  it('the pin that was picked up: that notice ends as the pin is in the air no more', async () => {
    const page = await show([new Level({ pins: [kept('document:DOC1', NAME), kept('tools', 'Tools')] }), others()], {}, { at: '/l/acme/queries' })
    line(page, NAME).focus()
    await page.press(' ')
    expect(notice(page)).toContain(`“${NAME}” is picked up.`)
    await page.press(elsewhere)
    expect([location.pathname.startsWith('/l/acme'), notice(page)]).toEqual([false, ''])
  })
  it('the pin that was set down, while nobody knows yet whether it is kept there', async () => {
    const acme = new Level({ pins: [kept('document:DOC1', NAME), kept('tools', 'Tools')] })
    const move = held(acme, `POST ${acme.at}/move`)
    const page = await show([acme, others()], move.answers, { at: '/l/acme/queries' })
    line(page, NAME).focus()
    for (const key of [' ', 'ArrowDown', ' ']) await page.press(key)
    await page.press(elsewhere)
    expect([location.pathname.startsWith('/l/acme'), notice(page)]).toEqual([false, ''])
    await move.say()
    expect(notice(page)).toMatch(/^In acme: artifacts\.views, /)
    expect(notice(page)).not.toContain(NAME)
  })
  it('the pin that was taken off elsewhere meanwhile, and says of which level it is', async () => {
    const acme = new Level({ pins: [kept('document:DOC1', NAME)] })
    const unpin = held(acme, `POST ${acme.at}/unpin`)
    const page = await show([acme, others()], unpin.answers, { at: '/l/acme/queries' })
    line(page, NAME).focus()
    await page.press('Alt+.')
    acme.pins = []
    await page.press(elsewhere)
    await unpin.say()
    expect(notice(page)).toContain('In acme: nothing changed, as it was so already.')
  })
  it('the pin of what is gone for good, in a level that is archived, and looks for it there', async () => {
    const acme = new Level({ pins: [kept('document:DOC1', NAME, { gone: true, status: 'missing' })] })
    const levels = START.levels.map((one) => (one.name === 'acme' ? aLevel('acme', one.number ?? 1, null, { status: 'archived' }) : one))
    const page = await show([acme, others()], { '/api/start': { ...START, levels } }, { at: '/l/acme/queries' })
    await page.click(line(page, NAME))
    expect(notice(page)).toContain(`“${NAME}” is gone: it is in no list and not in the trash.`)
    await page.press(elsewhere)
    expect(notice(page)).toMatch(/^In acme: a pin led to what is gone for good\. ?Look for it/)
    expect(notice(page)).not.toContain(NAME)
    await page.press('Alt+D')
    expect(location.pathname).toBe('/l/acme/search')
  })
  it('the pin of what is gone for good, where it is taken off, and looks for it there', async () => {
    const acme = new Level({ pins: [kept('document:DOC1', NAME, { gone: true, status: 'missing' })] })
    const page = await show([acme, others()], {}, { at: '/l/acme/queries' })
    for (const key of ['G', '1']) await page.press(key) // what hears these is there in every level
    expect([acme.pins, notice(page)]).toEqual([[], expect.stringContaining(NAME)])
    await page.press(elsewhere)
    expect(notice(page)).toMatch(/^In acme: artifacts\.views, .*Look for it/)
    await page.press('Alt+D')
    expect(location.pathname).toBe('/l/acme/search')
  })
  it('what the level refused to pin, and why', async () => {
    const acme = new Level()
    let say: () => void = () => undefined
    const page = await show([acme, others()], { [`POST ${acme.at}/pin`]: () => new Promise((done) => { say = () => done(refused(409, 'IN_TRASH', `“${NAME}” is in the trash`, 'Restore it first.')) }) })
    await page.press('Alt+.')
    await page.press(elsewhere)
    say()
    await settled()
    expect(notice(page)).toMatch(/^In acme: a pin was not changed\. ?A page of acme says why here\./)
    expect(notice(page)).not.toContain(NAME)
    await page.press(ACME)
    expect(notice(page)).toContain(`“${NAME}” is in the trash`)
  })
  it('a name that was typed for a pin and refused once its form was left', async () => {
    const acme = new Level({ pins: [kept(FAILED, CALLED)] })
    let say: () => void = () => undefined
    const page = await show([acme, others()], { [`POST ${acme.at}/rename`]: () => new Promise((done) => { say = () => done(refused(503, 'CATALOG_BUSY', 'another process has it', 'Try again.')) }) }, { at: '/l/acme/queries' })
    line(page, CALLED).focus()
    await page.press('F2')
    await page.fill('Name of this pin', NAME)
    await page.press('Enter')
    await page.press('Escape')
    await page.press(elsewhere)
    say()
    await settled()
    expect(notice(page)).toMatch(/^In acme: what you sent was not done\. ?A page of acme says why here\. What you typed is there when you open the form again\./)
    expect(notice(page)).not.toContain(NAME)
    await page.press(ACME)
    expect(notice(page)).toContain(`“${NAME}” was not kept: another process has it`)
  })
})

describe('what this page changes shows in the lists at once', () => {
  const there = (more = {}) => new Level({ pins: [kept('document:DOC1', 'Notes', more)] })
  /** A change of its name that some page makes, in `level`, as the server answers it. */
  const rename = (acme: Level, level = 'acme'): Answers => ({
    [`POST /api/levels/${level}/documents/DOC1/rename`]: () => {
      const was = acme.pins
      acme.pins = was.map((one) => ({ ...one, name: 'Minutes' }))
      return undoneBy(() => { acme.pins = was; return {} }, { level })
    },
  })
  it.each(['acme', 'personal'])('of a thing of %s, and as it is taken back', async (level) => {
    const acme = there()
    const page = await show([acme], rename(acme, level), { at: '/l/acme/queries' })
    await later(3000)
    changed('Renamed it', takenBack('acme', await post<Told>(`/api/levels/${level}/documents/DOC1/rename`))) // as every page does
    await settled()
    expect(pins(page)).toEqual(['Minutes'])
    const asked = page.of('/pages').length
    await page.press('Ctrl+Z')
    expect(pins(page)).toEqual(['Notes'])
    expect(page.of('/pages').length).toBe(asked + 1)
  })
  it('by an Undo that takes long, as it is over', async () => {
    const acme = there()
    let isOver = false
    const back = () => ({ started: 'U1' })
    const page = await show([acme], {
      'POST /api/levels/acme/documents/DOC1/restore': () => undoneBy(back, { level: 'acme' }),
      '/api/levels/acme/started/U1': () => ({ operation: 'docs.undo', ended: isOver, run_id: 'U', progress: null, can_cancel: false, warnings: [], errors: [], report: {} }),
    }, { at: '/l/acme/queries' })
    await later(3000)
    changed('Restored it', takenBack('acme', await post<Told>('/api/levels/acme/documents/DOC1/restore')))
    await page.press('Ctrl+Z')
    await later(1000) // what was asked as it began knows nothing of its end
    expect(pins(page)).toEqual(['Notes'])
    acme.pins = []
    isOver = true
    await later(3000)
    expect(pins(page)).toEqual([])
  })
  it('of a level that is not open, once it is', async () => {
    const [acme, borealis] = [there(), new Level({ name: 'borealis' })]
    const page = await show([acme, borealis], rename(acme), { at: '/l/acme/queries' })
    await page.press(BOREALIS)
    await post('/api/levels/acme/documents/DOC1/rename')
    await page.press(ACME)
    expect(pins(page)).toEqual(['Minutes'])
  })
  it('also when the answer to it is lost', async () => {
    const acme = there()
    const lost = () => { acme.pins = []; return refused(500, 'ANSWER_UNKNOWN', 'nobody knows', 'Look.') }
    const page = await show([acme], { 'POST /api/levels/acme/documents/DOC1/trash': lost }, { at: '/l/acme/queries' })
    await post('/api/levels/acme/documents/DOC1/trash').catch(() => undefined)
    await settled()
    expect(pins(page)).toEqual([])
  })
  it('and another tab’s within half a minute', async () => {
    const acme = there()
    const page = await show([acme], {}, { at: '/l/acme/queries' })
    await later(3000) // what was open for two seconds is told of, and the lists are asked for after that
    acme.pins = [kept('document:DOC1', 'Minutes')]
    await later(25_000)
    expect(pins(page)).toEqual(['Notes'])
    await later(5000)
    expect(pins(page)).toEqual(['Minutes'])
  })
})
