// Screen 32: every tenant and personal, and one of them with its promote word list.
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Held, Numbers } from '../src/screens/global/shapes'
import type { Settings, Tenant } from '../src/screens/tenants/shapes'
import { between, merged, wordsIn } from '../src/screens/tenants/words'
import { REAL } from './answers'
import { when } from '../src/time'
import { type Answers, type Asked, close, focused, later, level, open, refused, settled, type ShownPage, START, undoneBy } from './page'

afterEach(close)
const NUMBERS: Record<string, number> = { personal: 1, acme: 2, borealis: 3, dunmore: 4 }
const COLOURED: Record<string, string> = { acme: 'blue', borealis: 'brown', dunmore: 'teal' }
const tenant = (name: string, more: Partial<Tenant> = {}): Tenant => ({
  name, display_name: null, number: NUMBERS[name] ?? 5, colour: name === 'personal' ? null : COLOURED[name] ?? 'pink', status: 'active', created_at: '2026-03-02T08:00:00Z', archived_at: null,
  personal: name === 'personal', word_count: 0, ...more,
})
const settings = (words: string[], edit = 1, more: Partial<Settings> = {}): Settings =>
  ({ promote_words: words, changed_at: '2026-12-20T08:00:00Z', edit, ...more })
const WORDS = '/api/levels/acme/settings'
const GOES_ON = '/api/levels/acme/goes-on'
const SECRET = 'KOBOLT-9'

/** A server with tenants that can be archived, and acme's word list, both as the tests change them. */
function server(words: string[] = [SECRET, 'ORA7']) {
  const world = {
    tenants: [
      tenant('personal'), tenant('acme', { display_name: 'Acme Retail', word_count: words.length }), tenant('borealis'),
      tenant('dunmore', { status: 'archived', archived_at: '2026-11-30T08:00:00Z', word_count: 2 }),
    ],
    next: { number: 5, colour: 'pink' },
    settings: settings(words),
    /** Another page or a terminal changes the list. */
    set(now: string[]) {
      world.settings = settings(now, world.settings.edit + 1)
      world.change('acme', { word_count: now.length })
    },
    /** Another page or a terminal changes a tenant. */
    change(name: string, to: Partial<Tenant>) {
      world.tenants = world.tenants.map((one) => (one.name === name ? { ...one, ...to } : one))
    },
  }
  const move = (name: string, status: string) => () => {
    const already = world.tenants.find((one) => one.name === name)?.status === status
    const was = world.tenants
    world.tenants = was.map((one) => (one.name === name ? { ...one, status, archived_at: status === 'active' ? null : '2026-12-22T15:00:00Z' } : one))
    const undone = already ? {} : undoneBy(() => { world.tenants = was; return {} }, { level: null, operation: `tenant.${status}` })
    return { ...world.tenants.find((one) => one.name === name), already, run_id: `RUN-${status}`, ...undone }
  }
  /** Give one a colour, as the server does: who has it gets the one that this one had. */
  const paint = (name: string) => ({ body }: Asked) => {
    const { colour } = body as { colour: string }
    const was = world.tenants
    const mine = was.find((one) => one.name === name)
    const other = was.find((one) => one.colour === colour && one.name !== name)
    const changed = mine?.colour !== colour
    if (changed) world.tenants = was.map((one) => (one.name === name ? { ...one, colour } : one === other ? { ...one, colour: mine?.colour ?? null } : one))
    const undone = changed ? undoneBy(() => { world.tenants = was; return {} }, { level: null, operation: 'tenant.set_colour' }) : {}
    return { ...world.tenants.find((one) => one.name === name), was: mine?.colour, swapped_with: changed ? other?.name ?? null : null, changed, already: false, run_id: 'RUN-PAINT', ...undone }
  }
  const answers: Answers = {
    '/api/start': () => ({ ...START, levels: world.tenants.map(({ name, number, colour, ...more }) => level(name, number, colour, { display_name: more.display_name, status: more.status, archived_at: more.archived_at })) }),
    '/api/tenants': () => ({ tenants: world.tenants, next: world.next }),
    [WORDS]: () => world.settings,
    [`POST ${WORDS}/words`]: ({ body }: Asked) => {
      const { words: given, base } = body as { words: string[]; base: number }
      if (base !== world.settings.edit) return refused(409, 'CHANGED_SINCE', "acme's promote word list was changed since yours was read", 'Nothing was saved.')
      world.set(wordsIn(given.join('\n')))
      return { word_count: world.settings.promote_words.length, changed: true, edit: world.settings.edit, undo: 'RUN-SET', ...undoneBy(() => { world.set(words); return {} }) }
    },
    ...Object.fromEntries(['acme', 'borealis', 'dunmore'].flatMap((name): [string, Answers[string]][] => [
      [`/api/levels/${name}/goes-on`, { running: 0, waiting: 0 }],
      [`POST /api/tenants/${name}/colour`, paint(name)],
      [`POST /api/tenants/${name}/archive`, move(name, 'archived')], [`POST /api/tenants/${name}/unarchive`, move(name, 'active')],
    ])),
  }
  return { world, answers }
}
/** An answer that the test gives when it is time. */
function waiting() {
  let give: (value: unknown) => void = () => undefined
  const answer = new Promise((resolve) => { give = resolve })
  return { answer: () => answer, give: async (value: unknown) => { give(value); await settled() } }
}
const BUSY = () => refused(503, 'LEVEL_BUSY', 'another call of this level still runs', 'Try again when it has ended.')
const FIELD = 'One word, name or code a line'
const rowOf = (page: Awaited<ReturnType<typeof open>>, name: string) => page.the(`[data-row=${name}]`, '')
const box = (page: Awaited<ReturnType<typeof open>>) => page.the('textarea', '') as HTMLTextAreaElement
/** Press a button as a hand or a Tab and Enter does: it has the focus then. */
async function pressOn(page: Awaited<ReturnType<typeof open>>, selector: string, name: string): Promise<void> {
  const button = page.the(selector, name)
  button.focus()
  await page.click(button)
}
const groupOf = (page: Awaited<ReturnType<typeof open>>, group: string) => page.the(`section.group[aria-label="${group}"]`, '')
/** Past the moment in which a question takes no key, and the rest after a change. */
const moment = () => later(500)

describe('the tenants', () => {
  it('stand in their groups, with what each can be done with', async () => {
    const page = await open('/l/personal/tenants', server().answers)
    expect(page.text).toContain('2 active tenants, 1 finished and archived, and your own level. 1 has no words yet for promote to look for.')
    const names = (group: string) => groupOf(page, group).querySelectorAll('[data-row]')
    expect([...names('Active')].map((one) => (one as HTMLElement).dataset.row)).toEqual(['acme', 'borealis'])
    expect([...names('Archived')].map((one) => (one as HTMLElement).dataset.row)).toEqual(['dunmore'])
    expect(rowOf(page, 'acme').textContent).toMatch(/2Acme Retail.*acme.*Alt2.*blue.*2 Mar.*2 words/)
    expect(rowOf(page, 'borealis').textContent).toContain('no words yet')
    expect(rowOf(page, 'dunmore').textContent).toContain('30 Nov')
    const personal = rowOf(page, 'personal')
    expect(personal.textContent).toMatch(/1Personal.*Alt1always this one.*none: nothing leaves it/)
    expect(personal.querySelector('button')).toBeNull()
    expect(page.the('a', 'Settings of Personal').getAttribute('href')).toBe('/l/personal/tenants/personal')
  })
  it('say that the global schedule is busy-only, with nothing to set, and are read without a run', async () => {
    const page = await open('/l/personal/tenants', server().answers)
    const card = page.the('section', 'The global schedule')
    expect(card.textContent).toContain('always busy-only')
    expect(card.textContent).toMatch(/There is no\s+setting that changes this/)
    expect(card.querySelectorAll('button, input, select, textarea')).toHaveLength(0)
    await later(40_000)
    expect(page.asked.filter(({ method }) => method !== 'GET').map(({ path }) => path)).toEqual(['/api/levels/personal/pages/visit']) // that it was open, which is no run
    expect(page.of('/api/tenants').length).toBeGreaterThan(2)
  })
  it('kept from before a name had a limit are cut to it', async () => {
    const { world, answers } = server()
    world.change('acme', { display_name: '\u{1F33F}'.repeat(3000) })
    const page = await open('/l/personal/tenants', answers)
    const cut = `${'\u{1F33F}'.repeat(200)}…`
    expect(page.the('[data-row=acme] a.strong', '').textContent).toBe(cut)
    await page.click(page.the('[data-row=acme] button', 'Archive'))
    expect(page.the('dialog.confirm b', '').textContent).toBe(`Archive ${cut}?`)
  })
  it('leave the focus to the next one when the one a question is about went meanwhile', async () => {
    const { world, answers } = server()
    const page = await open('/l/personal/tenants', answers)
    const button = page.the('[data-row=acme] button', 'Archive')
    button.focus()
    await page.click(button)
    world.tenants = world.tenants.filter(({ name }) => name !== 'acme')
    await later(40_000)
    expect([page.all('[data-row=acme]').length, page.all('dialog.confirm').length]).toEqual([0, 1])
    await page.press('Escape')
    expect([page.all('dialog.confirm').length, document.activeElement?.closest<HTMLElement>('[data-row]')?.dataset.row]).toEqual([0, 'borealis'])
  })

  it('change nothing in Global, which has them too', async () => {
    const page = await open('/global/tenants', server().answers)
    expect(page.text).toContain('Global is read-only.')
    expect(page.all('main button')).toEqual([])
    expect(page.link('Open in Personal').getAttribute('href')).toBe('/l/personal/tenants')
    await page.click(page.the('[data-row=acme] td:first-child a', ''))
    expect(window.location.pathname).toBe('/global/tenants/acme')
    expect(page.text).toContain('2 words')
    expect(page.all('main button')).toEqual([])
    expect(page.of('/settings')).toEqual([])
  })
  it('say what to do when there is none', async () => {
    const page = await open('/l/personal/tenants', { '/api/tenants': { tenants: [tenant('personal')], next: { number: 2, colour: 'blue' } } })
    expect(page.text).toContain('No active tenant, and your own level.')
    expect(page.text).toContain('Make one, or bring back one that is archived.')
    expect(page.text).toContain('Nothing archived.')
  })
})

describe('when a tenant was last active, and what it holds', () => {
  const ALL = '/api/global'
  const some = (name: string, more: Partial<Held> = {}): Held => ({ ...REAL.global.every.levels.find((one) => one.name === 'acme') as Held, name, ...more })
  const NONE = { scopes: 0, profiles: 0, documents: 0, tasks: 0, projects: 0, lake_tables: 0, queries: 0, pipelines: 0, lookups: 0, runtimes: 0, entries: 0 }
  const told = (levels: Held[], unread: Numbers['unread'] = []): Numbers => ({ at: '2026-12-22T14:00:00Z', levels, trends: [], unread })
  const cells = (page: ShownPage, name: string) => [...rowOf(page, name).querySelectorAll('td')].map((one) => (one.textContent ?? '').trim())
  const heads = (page: ShownPage, group: string) => [...groupOf(page, group).querySelectorAll('th')].map((one) => one.textContent)
  const fact = (page: ShownPage, name: string) =>
    [...page.the('section[aria-label=Facts]', '').querySelectorAll('dt')].find((one) => one.textContent === name)?.nextElementSibling?.textContent
  const every = told([
    some('personal', { ...NONE, last_active: null }), some('acme', { last_active: '2026-12-22T09:04:00Z' }), some('borealis', { last_active: null }),
    some('dunmore', { last_active: '2026-11-29T09:04:00Z' }),
  ], [{ level: 'borealis', module: 'runs', code: 'CATALOG_CORRUPT' }])

  it('stands in the list, and beside the day an archived one was archived', async () => {
    const page = await open('/l/personal/tenants', { ...server().answers, [ALL]: every })
    expect([heads(page, 'Active')[4], heads(page, 'Archived')[4], heads(page, 'Your own level')[4]]).toEqual(['Last active', 'Archived', 'Last active'])
    expect(cells(page, 'acme')[4]).toBe(when('2026-12-22T09:04:00Z'))
    expect(cells(page, 'borealis')[4]).toBe('not known')
    expect(cells(page, 'personal')[4]).toBe('not yet')
    expect(cells(page, 'dunmore')[4]).toMatch(/^30 Nov.*last active: 29 Nov/)
    expect(page.of(`${ALL}/levels/acme`)).toEqual([]) // what the files take is not on this page
  })
  it('comes after the list, which waits for none of it', async () => {
    let answer: (now: Numbers) => void = () => undefined
    const page = await open('/l/personal/tenants', { ...server().answers, [ALL]: () => new Promise<Numbers>((done) => { answer = done }) })
    expect([cells(page, 'acme')[0], cells(page, 'acme')[4]]).toEqual([expect.stringContaining('Acme Retail'), '…'])
    answer(every)
    await settled()
    expect(cells(page, 'acme')[4]).toBe(when('2026-12-22T09:04:00Z'))
  })
  it('stands on the tenant’s own page, with what its files take as soon as that is known', async () => {
    let answer: (now: Numbers) => void = () => undefined
    const page = await open('/l/personal/tenants/acme', {
      ...server().answers, [ALL]: every, [`${ALL}/levels/acme`]: () => new Promise<Numbers>((done) => { answer = done }),
    })
    expect(fact(page, 'Last active')).toBe(when('2026-12-22T09:04:00Z'))
    expect(fact(page, 'Holds')).toBe('3 scopes, 1 profile, 1 document, 2 tasks, 1 project, 1 lake table, 3 schedule entries')
    answer(told([some('acme', { bytes: 3_145_728, size: '3.0 MiB' })]))
    await settled()
    expect(fact(page, 'Holds')).toBe('3.0 MiB in 3 scopes, 1 profile, 1 document, 2 tasks, 1 project, 1 lake table, 3 schedule entries')
    answer(told([some('acme', { bytes: 3_145_728, size: '3.0 MiB', unread_folders: 2 })]))
    await later(120_000)
    expect([page.of(ALL).length, page.of(`${ALL}/levels/acme`).length]).toEqual([expect.toSatisfy((n: number) => n > 1 && n < 4), 1])
  })
  it('says so where there is nothing, and where something can’t be read', async () => {
    const page = await open('/l/personal/tenants/personal', { ...server().answers, [ALL]: every })
    expect([fact(page, 'Last active'), fact(page, 'Holds')]).toEqual(['not yet', 'nothing yet'])
    await close()
    const other = await open('/l/personal/tenants/borealis', { ...server().answers, [ALL]: every })
    expect(fact(other, 'Last active')).toBe('not known')
    expect(fact(other, 'Holds')).toMatch(/^3 scopes, .*, and what can’t be read now$/)
    await close()
    const why = [{ level: 'acme', module: 'storage', code: 'SCOPE_FOLDER_MISSING' }] // which only who counts the files can say
    const sized = told([some('acme', { bytes: null, size: null, lake_bytes: null, unread_folders: 3 })], why)
    const files = await open('/l/personal/tenants/acme', { ...server().answers, [ALL]: every, [`${ALL}/levels/acme`]: sized })
    await settled()
    expect(fact(files, 'Holds')).toMatch(/^3 scopes, .*, and what can’t be read now$/)
  })
  it('says nothing on a tenant’s page of what can’t be read of another, and waits for no answer of them all', async () => {
    const about = (level: string) => ({ code: 'LEVEL_NOT_COUNTED', message: `not all of ${level} could be read: docs (CATALOG_OUTDATED)`, hint: null })
    const all = { ...every, warnings: [about('borealis')] }
    const mine = { ...told([some('acme', { size: '9.0 MiB' })]), warnings: [about('acme')] }
    const list = await open('/l/personal/tenants', { ...server().answers, [ALL]: all })
    expect(list.text).toContain('not all of borealis')
    await close()
    const page = await open('/l/personal/tenants/acme', { ...server().answers, [ALL]: all, [`${ALL}/levels/acme`]: mine })
    await settled()
    expect(page.text).not.toContain('not all of borealis')
    expect(page.text).toContain('not all of acme')
    await close()
    const alone = await open('/l/personal/tenants/acme', { ...server().answers, [ALL]: () => refused(500, 'X', 'no', 'Look.'), [`${ALL}/levels/acme`]: mine })
    await settled()
    expect(fact(alone, 'Holds')).toMatch(/^9.0 MiB in 3 scopes/)
  })
  it('of all of them is asked for again when a level could not be told, and no more often than that', async () => {
    let gone = true
    const page = await open('/l/personal/tenants/acme', {
      ...server().answers, [ALL]: every,
      [`${ALL}/levels/acme`]: () => (gone ? refused(503, 'LEVEL_BUSY', 'backup.restore has this level to itself', 'Try again when it has ended.') : told([some('acme', { size: '9.0 MiB' })])),
    })
    expect(page.text).toContain('backup.restore has this level to itself')
    gone = false
    await later(20_000)
    expect(fact(page, 'Holds')).toMatch(/^9.0 MiB in 3 scopes/)
    expect(page.text).not.toContain('backup.restore')
  })
})

describe('a name to show', () => {
  it('shows every mark of it, and never makes a page wider', async () => {
    const { answers, world } = server()
    world.change('acme', { display_name: 'Ac\u200Bme \u3164' })
    const page = await open('/l/personal/tenants', answers)
    expect(rowOf(page, 'acme').querySelector('a')?.textContent).toBe('Ac⟨200B⟩me ⟨3164⟩')
    await page.click(page.the('a', 'Settings of Ac⟨200B⟩me'))
    expect(page.the('h1', '').textContent).toBe('Ac⟨200B⟩me ⟨3164⟩')
  })
})

describe('archiving', () => {
  it('asks first, says what still runs and that the secrets stay, and can be undone', async () => {
    const { answers, world } = server()
    const page = await open('/l/personal/tenants', { ...answers, [GOES_ON]: { running: 2, waiting: 0 } })
    await pressOn(page, '[data-row=acme] button', 'Archive')
    const question = page.the('dialog', 'Archive Acme Retail?')
    expect(question.textContent).toContain('2 runs are still going in acme')
    expect(question.textContent).toContain('waits, with what it made, until you bring acme back')
    expect(question.textContent).not.toContain('wait to be collected')
    expect(question.textContent).toMatch(/secrets stay in the OS keyring/)
    expect(question.textContent).toMatch(/keeps its number and its\s+colour, and stands under “More”/)
    await moment()
    await page.press('Escape')
    expect(world.tenants[1]?.status).toBe('active')
    expect(focused()).toContain('Archive Acme Retail')

    await pressOn(page, '[data-row=acme] button', 'Archive')
    await moment()
    await page.press('Enter')
    expect(page.of('/acme/archive', 'POST')).toHaveLength(1)
    expect(page.text).toContain('Archived Acme Retail')
    expect(page.of('/goes-on').length).toBe(2) // once for each question: not after it
    expect(groupOf(page, 'Archived').textContent).toContain('Acme Retail')
    // its row is in another table: the focus is on it there, and the level switcher has it under More
    expect(document.activeElement).toBe(rowOf(page, 'acme').querySelector('a'))
    expect(page.all('header button').filter((one) => one.textContent?.includes('acme'))).toEqual([])
    expect(page.the('header button', 'More').textContent).toContain('2')

    await moment()
    await page.press('Alt+Z')
    expect(page.of('/api/tenants/changes/RUN1/undo', 'POST')).toHaveLength(1)
    expect(groupOf(page, 'Active').textContent).toContain('Acme Retail')
    expect(document.activeElement).toBe(rowOf(page, 'acme').querySelector('a'))
  })
  it('says how many jobs have ended and wait, as it is now', async () => {
    let now = { running: 0, waiting: 2 }
    const page = await open('/l/personal/tenants', { ...server().answers, [GOES_ON]: () => now })
    await pressOn(page, '[data-row=acme] button', 'Archive')
    const said = () => page.the('dialog p[aria-live]', '').textContent
    expect(said()).toBe('2 jobs have ended and wait to be collected: they stay as they are until you bring acme back.')
    now = { running: 1, waiting: 1 }
    await later(6_000)
    expect(said()).toMatch(/^1 run is still going in acme.* 1 job has ended and waits to be collected: it stays as it is until/)
    now = { running: 0, waiting: 0 }
    await later(6_000)
    expect(said()).toBe('Nothing is running in acme.')
  })
  it('says when it can’t be told what still runs, in the dialog alone, as it covers the page', async () => {
    const page = await open('/l/personal/tenants', { ...server().answers, [GOES_ON]: refused(503, 'LEVEL_BUSY', 'acme is busy', 'Wait.') })
    await pressOn(page, '[data-row=acme] button', 'Archive')
    expect(page.the('dialog', 'Archive').textContent).toContain('acme does not say what still runs in it: acme is busy')
    expect(page.text.split('acme is busy')).toHaveLength(2)
  })
  it('is done one at a time: the same one takes no second press, and another one waits its turn', async () => {
    const back = waiting()
    const page = await open('/l/personal/tenants', { ...server().answers, 'POST /api/tenants/dunmore/unarchive': back.answer })
    const bringBack = page.the('[data-row=dunmore] button', 'Bring back')
    bringBack.click()
    bringBack.click()
    await settled()
    expect(bringBack.getAttribute('aria-disabled')).toBe('true')
    await pressOn(page, '[data-row=acme] button', 'Archive')
    await moment()
    const act = page.the('dialog button', 'Archive acme')
    act.click()
    act.click()
    await settled()
    expect(page.of('/acme/archive', 'POST')).toEqual([])
    await back.give({ ...tenant('dunmore'), already: false, run_id: 'RUN-BACK' })
    expect(page.of('/dunmore/unarchive', 'POST')).toHaveLength(1)
    expect(page.of('/acme/archive', 'POST')).toHaveLength(1)
  })
  it('that somebody else did first is told, with nothing to undo', async () => {
    const { answers, world } = server()
    const page = await open('/l/personal/tenants', answers)
    world.tenants = world.tenants.map((one) => (one.name === 'acme' ? { ...one, status: 'archived' } : one))
    await pressOn(page, '[data-row=acme] button', 'Archive')
    await moment()
    await page.press('Enter')
    expect(page.text).toContain('Acme Retail was archived already')
    expect(page.all('.notice button').map((one) => one.textContent)).not.toContainEqual(expect.stringContaining('Undo'))
  })
  it('is one button with bringing back on the tenant’s own page, which keeps the focus', async () => {
    const page = await open('/l/acme/tenants/acme', server().answers)
    await pressOn(page, 'main button', 'Archive')
    await moment()
    await page.press('Enter')
    expect(focused()).toContain('Bring back')
    expect(page.text).toContain('Finished: everything in it can be read, nothing in it can be changed.')
    expect(page.text).toContain(SECRET) // still readable, and nothing to change it with
    expect(page.all('main button').map((one) => one.textContent)).toEqual([expect.stringContaining('nothing in it can be changed'), expect.stringContaining('Bring back'), expect.stringContaining('Colour of')])
    await moment()
    await page.press('Alt+W')
    expect(page.text).toContain('Acme Retail is active again')
    expect(focused()).toContain('Archive')
  })
  it('goes on asking nothing once its page was left', async () => {
    const { answers } = server()
    const page = await open('/l/personal/tenants', answers)
    await pressOn(page, '[data-row=acme] button', 'Archive')
    await moment()
    await page.press('Enter')
    await page.click(page.the('nav a', 'Artifacts'))
    await page.press('Alt+Z')
    await settled()
    const asked = page.of('/api/tenants').length
    await later(60_000)
    expect(page.of('/api/tenants')).toHaveLength(asked)
  })
})

describe('a colour', () => {
  const button = (page: Awaited<ReturnType<typeof open>>, name: string) => page.the(`[data-row=${name}] button`, 'Colour of')
  const picks = (page: Awaited<ReturnType<typeof open>>) => page.all('[role=radiogroup] [role=radio]')
  const saidOf = (one?: Element) => one?.textContent?.replace('Enter', '').replace(/\s+/g, ' ').trim()
  const colourOf = (page: Awaited<ReturnType<typeof open>>, name: string) => button(page, name).textContent
  const shown = async (address = '/l/personal/tenants') => {
    const { answers, world } = server()
    const page = await open(address, answers)
    await pressOn(page, '[data-row=acme] button', 'Colour of')
    return { page, world }
  }
  it('is picked from those there are, each with the letter, its name and who has it', async () => {
    const { page } = await shown()
    expect(page.the('[role=radiogroup]', '').getAttribute('aria-label')).toBe('Colour of Acme Retail')
    expect(picks(page).map(saidOf)).toEqual(['Ablue', 'Abrown borealis', 'Ateal dunmore', 'Apink', 'Aolive', 'Awine', 'Anavy', 'Aslate'])
    expect(picks(page).map((one) => one.className.match(/tone-\w+/)?.[0])).toEqual(['blue', 'brown', 'teal', 'pink', 'olive', 'wine', 'navy', 'slate'].map((name) => `tone-${name}`))
    expect(picks(page).map((one) => one.getAttribute('aria-checked'))).toEqual(['true', ...Array(7).fill('false')])
    expect(page.text).toContain('A colour that another tenant has: the two swap.')
  })
  it('that nobody has is taken, from the keyboard alone', async () => {
    const { page } = await shown()
    expect(document.activeElement).toBe(picks(page)[0])
    const walked = []
    for (const keys of ['ArrowLeft', 'ArrowRight', 'ArrowDown', 'ArrowDown', 'ArrowRight', 'ArrowUp', 'ArrowDown']) {
      await page.press(keys)
      walked.push(saidOf(document.activeElement ?? undefined)?.split(' ')[0])
    }
    expect(walked).toEqual(['Ablue', 'Abrown', 'Awine', 'Awine', 'Anavy', 'Ateal', 'Anavy'])
    await page.click(document.activeElement as HTMLElement) // Enter on it, in a browser
    expect(page.of('/api/tenants/acme/colour', 'POST').map(({ body }) => body)).toEqual([{ colour: 'navy' }])
    expect(page.the('.notice', '').textContent).toContain('Coloured Acme Retail navy')
    expect(page.the('.notice', '').textContent).not.toContain(', and')
    expect([picks(page), document.activeElement === button(page, 'acme')]).toEqual([[], true])
    expect(page.all('header .level-pick.tone-navy').map((one) => one.textContent)).toEqual([expect.stringContaining('acme')])
  })
  it('that another tenant has is swapped with it in one step, an archived one’s too, and Undo gives both back', async () => {
    const { page } = await shown()
    await page.click(picks(page)[2] as HTMLElement)
    expect(page.of('/colour', 'POST')).toHaveLength(1)
    expect(page.the('.notice', '').textContent).toContain('Coloured Acme Retail teal, and dunmore blue')
    expect(page.the('.notice', '').textContent).toContain('Open tabs change at once.')
    expect([colourOf(page, 'acme'), colourOf(page, 'dunmore')]).toEqual([expect.stringContaining('teal'), expect.stringContaining('blue')])
    await moment()
    await page.press('Alt+Z')
    expect(page.of('/api/tenants/changes/RUN1/undo', 'POST')).toHaveLength(1)
    expect(page.the('.notice', '').textContent).toContain('Undone: Coloured Acme Retail teal, and dunmore blue')
    expect([colourOf(page, 'acme'), colourOf(page, 'dunmore')]).toEqual([expect.stringContaining('blue'), expect.stringContaining('teal')])
    expect(page.all('header .level-pick.tone-blue').map((one) => one.textContent)).toEqual([expect.stringContaining('acme')])
  })
  it('of an archived tenant can be changed too, and the one it has is no change', async () => {
    const { page, world } = await shown()
    await page.click(picks(page)[0] as HTMLElement)
    expect(page.of('/colour', 'POST')).toEqual([])
    expect([picks(page), document.activeElement === button(page, 'acme')]).toEqual([[], true])
    await pressOn(page, '[data-row=dunmore] button', 'Colour of')
    await page.click(picks(page)[7] as HTMLElement)
    expect(world.tenants.at(-1)?.colour).toBe('slate')
  })
  it('that somebody gave it meanwhile is told, with nothing to undo', async () => {
    const { page, world } = await shown()
    world.change('acme', { colour: 'wine' })
    await page.click(picks(page)[5] as HTMLElement)
    expect(page.the('.notice', '').textContent).toContain('Acme Retail is wine already')
    expect(page.all('.notice button').map((one) => one.textContent)).not.toContainEqual(expect.stringContaining('Undo'))
  })
  it('that is refused changes nothing, and says why', async () => {
    const { page } = await shown()
    page.answers['POST /api/tenants/acme/colour'] = BUSY()
    await page.click(picks(page)[3] as HTMLElement)
    expect(page.the('.notice', '').textContent).toContain('another call of this level still runs')
    expect(colourOf(page, 'acme')).toContain('blue')
  })
  it('leaves things as they are with Esc, and one box is open at a time', async () => {
    const { page } = await shown()
    await page.press('Escape')
    expect([picks(page), document.activeElement === button(page, 'acme')]).toEqual([[], true])
    await pressOn(page, '[data-row=acme] button', 'Colour of')
    for (const key of ['End', 'PageDown', 'Alt+Enter']) await page.press(key) // no key of the row it is in
    expect(document.activeElement?.closest('.colour-pop')).toBeTruthy()
    await pressOn(page, '[data-row=borealis] button', 'Colour of')
    expect(page.all('[role=radiogroup]').map((one) => one.getAttribute('aria-label'))).toEqual(['Colour of borealis'])
    await pressOn(page, '[data-row=borealis] button', 'Colour of') // its button closes it again
    expect(page.all('[role=radiogroup]')).toEqual([])
    expect(page.of('/colour', 'POST')).toEqual([])
  })
  it('is changed on the tenant’s own page too; personal keeps its own, and Global only says it', async () => {
    const { answers } = server()
    const page = await open('/l/acme/tenants/acme', answers)
    const facts = () => page.the('section[aria-label=Facts]', '').textContent
    expect(facts()).toMatch(/Number2, for good: Alt2 opens it/)
    await pressOn(page, 'button', 'Colour of')
    await page.click(picks(page)[4] as HTMLElement)
    expect(facts()).toContain('olive')
    close()
    const mine = await open('/l/personal/tenants/personal', answers)
    expect(mine.the('section[aria-label=Facts]', '').textContent).toContain('always this one')
    close()
    const all = await open('/global/tenants/borealis', answers)
    expect(all.the('section[aria-label=Facts]', '').textContent).toContain('brown')
    expect(all.all('main button')).toEqual([])
  })
})

describe('a new tenant', () => {
  const form = async (more: Answers = {}) => {
    const { answers, world } = server()
    const page = await open('/l/personal/tenants', { ...answers, ...more })
    await pressOn(page, 'main button', 'New tenant')
    return { page, world }
  }
  it('is made with the names as typed, and its day opens, which says what to do first', async () => {
    const { page, world } = await form({
      'POST /api/tenants': ({ body }: Asked) => {
        const made = tenant('gamma', { display_name: (body as { display_name: string }).display_name })
        world.tenants = [...world.tenants, made]
        return { ...made, already: false, run_id: 'RUN-MADE' }
      },
      '/api/levels/gamma/today/start': REAL.start_here.empty,
    })
    expect(document.activeElement).toBe(page.all('dialog input')[0])
    await page.press('Ctrl+Enter')
    expect(page.of('/api/tenants', 'POST')).toEqual([]) // no name yet
    await page.fill('name', ' gamma ')
    await page.fill('display_name', 'none')
    await page.press('Ctrl+Enter')
    expect(page.of('/api/tenants', 'POST')[0]?.body).toEqual({ name: 'gamma', display_name: 'none' })
    expect(window.location.pathname).toBe('/l/gamma/today')
    expect(page.text).toContain('Made gamma: pink, number 5')
    expect(page.the('.notice', '').textContent).toContain('Alt+5 opens it.')
    expect(page.the('header button', 'gamma')).toBeTruthy()
    expect(page.the('.start-card', '').textContent).toContain('What makes gamma ready for work.')
    expect(document.activeElement).toBe(page.all('main')[0])
    await page.press('Alt+D')
    expect(window.location.pathname).toBe('/l/gamma/runs/RUN-MADE')
  })
  it('says which number and colour it gets, and that there is no key after nine', async () => {
    const { page, world } = await form()
    const said = () => page.the('dialog .coming', '').textContent?.replace(/\s+/g, ' ')
    expect(said()).toContain('It gets 5 pink and the key Alt5')
    expect(said()).toContain('The number is for good')
    world.next = { number: 10, colour: 'blue' }
    await later(16_000)
    expect(said()).toContain('It gets 10 blue and no key: they end at 9, and Ctrl+K finds it')
    page.answers['POST /api/tenants'] = { ...tenant('juno', { number: 10, colour: 'blue' }), already: false, run_id: 'RUN-MADE' }
    await page.fill('name', 'juno')
    await page.press('Ctrl+Enter')
    expect(page.the('.notice', '').textContent).toContain('Made juno: blue, number 10')
    expect(page.the('.notice', '').textContent).toContain('Ctrl+K opens it: the keys end at 9.')
  })
  it('with a name that is refused says so at the field, with one that would do', async () => {
    const { error } = REAL.tenant_refused
    const { page } = await form({ 'POST /api/tenants': refused(400, error.code, error.message, error.hint ?? '') })
    await page.fill('name', 'Gamma Sons')
    await page.press('Ctrl+Enter')
    const field = page.the('dialog input[aria-invalid=true]', '') as HTMLInputElement
    expect(document.getElementById(field.getAttribute('aria-describedby')?.split(' ')[0] ?? '')?.textContent).toContain('INVALID_NAME')
    await pressOn(page, 'button', 'Use gamma-sons')
    expect(field.value).toBe('gamma-sons')
    expect(document.activeElement).toBe(field)
    expect(page.all('dialog [role=alert]')).toEqual([])
    page.answers['POST /api/tenants'] = refused(400, error.code, error.message, 'Names match a rule.')
    await page.press('Ctrl+Enter')
    expect(page.the('dialog [role=alert]', '').textContent).toContain('Names match a rule.')
    expect(page.text).not.toContain('This would do')
  })
  it('that is there already, and archived, says to bring that back', async () => {
    const { page } = await form({ 'POST /api/tenants': refused(409, 'TENANT_EXISTS', 'there is a tenant dunmore', 'Pick another name.') })
    await page.fill('name', 'dunmore')
    await page.press('Ctrl+Enter')
    expect(page.the('dialog', 'New tenant').textContent).toContain('It is archived: bring it back from the list.')
  })
  it('says that it was made, or was not, though its box or the page was left meanwhile', async () => {
    for (const leave of ['Escape', 'Artifacts']) {
      const post = waiting()
      const { page, world } = await form({ 'POST /api/tenants': post.answer })
      await page.fill('name', 'gamma')
      await page.press('Ctrl+Enter')
      if (leave === 'Escape') await page.press('Escape')
      else await page.click(page.the('nav a', leave))
      const at = window.location.pathname
      world.tenants = [...world.tenants, tenant('gamma')]
      await post.give({ ...tenant('gamma'), already: false, run_id: 'RUN-MADE' })
      expect(page.the('.notice', '').textContent).toContain('Made gamma: pink, number 5')
      expect(page.the('.notice button', 'Open the run')).toBeTruthy()
      expect(window.location.pathname).toBe(at)
      expect(page.all('dialog')).toEqual([])
      await page.click(page.the('header button', 'acme')) // the level switcher has it
      close()
    }
    const post = waiting()
    const { page } = await form({ 'POST /api/tenants': post.answer })
    await page.fill('name', 'gamma')
    await page.press('Ctrl+Enter')
    await page.press('Escape')
    await pressOn(page, 'main button', 'New tenant') // another try, which that failure is not of
    await page.fill('name', 'delta')
    await post.give(refused(503, 'CATALOG_BUSY', 'the tenant list is in use', 'Try again.'))
    expect(page.the('.notice', '').textContent).toContain('gamma was not made: the tenant list is in use')
    expect(page.all('dialog [role=alert]:not(.notice)')).toEqual([]) // the form itself says nothing of it
    const second = waiting()
    page.answers['POST /api/tenants'] = second.answer
    await Promise.all([page.press('Ctrl+Enter'), page.press('Ctrl+Enter')])
    expect(page.of('/api/tenants', 'POST')).toHaveLength(2) // one for each form, however quick
    await page.press('Escape')
    await pressOn(page, 'main button', 'New tenant')
    await page.fill('name', 'epsilon')
    await second.give({ ...tenant('delta'), already: false, run_id: 'RUN-DELTA' })
    expect(page.the('.notice', '').textContent).toContain('Made delta: pink')
    expect((page.all('dialog input')[0] as HTMLInputElement).value).toBe('epsilon')
    expect(window.location.pathname).toBe('/l/personal/tenants')
  })
  it('that the page has not heard of yet opens nothing: there would be no such level', async () => {
    const { page } = await form({ 'POST /api/tenants': { ...tenant('gamma'), already: false, run_id: 'RUN-MADE' } })
    await page.fill('name', 'gamma')
    await page.press('Ctrl+Enter') // the list of levels stays as it was
    expect(window.location.pathname).toBe('/l/personal/tenants')
    expect(page.the('.notice', '').textContent).toContain('Made gamma: pink, number 5')
  })
  it('does not pull the reader back who left while the list was read again', async () => {
    const { page } = await form({ 'POST /api/tenants': { ...tenant('gamma'), already: false, run_id: 'RUN-MADE' } })
    await page.fill('name', 'gamma')
    const start_ = waiting()
    page.answers['/api/start'] = start_.answer
    await page.press('Ctrl+Enter')
    await page.click(page.the('nav a', 'Artifacts'))
    await start_.give(START)
    expect(window.location.pathname).toBe('/l/personal/artifacts')
    expect(page.the('.notice', '').textContent).toContain('Made gamma: pink, number 5')
  })
  it('is copied as a command, and Esc leaves things as they are', async () => {
    const wrote = vi.fn(async () => undefined)
    vi.stubGlobal('navigator', { clipboard: { writeText: wrote } })
    const { page } = await form({ '/api/tenants/command': REAL.tenant_command })
    await page.fill('name', 'gamma')
    await page.press('Alt+G')
    expect(wrote).toHaveBeenCalledWith(REAL.tenant_command.command)
    expect(page.of('/api/tenants/command')[0]?.query).toEqual({ name: 'gamma' })
    page.answers['/api/tenants/command'] = { command: "toft tenant create --display-name 'Ga\u200Bmma' gamma" }
    await page.press('Alt+G')
    expect(page.the('dialog [role=status] code', '').textContent).toContain("'Ga⟨200B⟩mma'")
    await page.press('Escape')
    expect(page.all('dialog')).toEqual([])
    expect(focused()).toContain('New tenant')
    expect(page.of('/api/tenants', 'POST')).toEqual([])
  })
})

describe('the word list', () => {
  it('shows in its own level alone: another level, and Global, have the count', async () => {
    for (const at of ['/l/personal/tenants/acme', '/l/borealis/tenants/acme', '/global/tenants/acme']) {
      const page = await open(at, server().answers)
      expect(page.the('section.card', 'Promote word list').textContent).toContain('2 words')
      expect(page.link('Open in acme').getAttribute('href')).toBe('/l/acme/tenants/acme')
      expect(page.of('/settings')).toEqual([])
      close()
    }
    const page = await open('/l/acme/tenants/acme', server().answers)
    expect(page.all('ul.words li').map((one) => one.textContent)).toEqual([SECRET, 'ORA7'])
  })
  it('is nowhere in the page once its level was left, and Back asks for it anew', async () => {
    const { answers, world } = server()
    const whole = () => new XMLSerializer().serializeToString(document)
    const page = await open('/l/acme/tenants/acme', answers)
    expect(whole()).toContain(SECRET)
    await page.press('Alt+E')
    await page.fill('One word, name or code a line', `${SECRET}\nand more`)
    await page.click(page.the('header button', 'Personal'))
    expect(whole()).not.toContain(SECRET)
    expect(JSON.stringify([window.history.state, { ...localStorage }, { ...sessionStorage }])).not.toContain(SECRET)
    world.set(['other'])
    let answer: (value: object) => void = () => undefined
    page.answers[WORDS] = () => new Promise((resolve) => { answer = resolve })
    window.history.back()
    await later(50)
    expect(page.text).toContain('Asking for the words')
    answer(world.settings)
    await settled()
    expect(page.all('ul.words li').map((one) => one.textContent)).toEqual(['other'])
  })
  it('is replaced by what is typed, with an Undo, and the focus back on Edit', async () => {
    const { answers, world } = server()
    const page = await open('/l/acme/tenants/acme', answers)
    await page.press('Alt+E')
    expect(document.activeElement).toBe(box(page))
    expect(box(page).value).toBe(`${SECRET}\nORA7`)
    expect(box(page).autocomplete).toBe('one-time-code')
    await page.fill('One word, name or code a line', `${SECRET}\n\n  kobolt-9 \nx1\n`)
    expect(page.text).toContain('2 words. The list you save takes the place of the one there is.')
    expect(page.text).toContain('“x1” is short: it is inside many other words')
    await page.press('Ctrl+Enter')
    expect(page.of('/settings/words', 'POST')[0]?.body).toEqual({ words: [SECRET, '  kobolt-9 ', 'x1'], base: 1 })
    expect(page.the('.notice', '').textContent).toContain("Saved acme's word list: 2 words")
    expect(page.all('ul.words li').map((one) => one.textContent)).toEqual([SECRET, 'x1'])
    expect(focused()).toContain('Edit')
    await page.press('Alt+Z')
    expect(world.settings.promote_words).toEqual([SECRET, 'ORA7'])
    expect(page.all('ul.words li').map((one) => one.textContent)).toEqual([SECRET, 'ORA7'])
  })
  it('says of a save what the page did not, and has the page count the words at once', async () => {
    const { answers, world } = server([])
    const page = await open('/l/acme/tenants/acme', answers)
    const save = answers[`POST ${WORDS}/words`] as (asked: Asked) => object
    page.answers[`POST ${WORDS}/words`] = (asked: Asked) => ({
      ...save(asked),
      warnings: [
        { code: 'WORD_SHORT', message: 'word 1 is under 3 characters', hint: 'Leave it out.' },
        { code: 'RUN_NOT_RECORDED', message: 'its run history was not saved', hint: 'Free some disk space.' },
      ],
    })
    await page.press('Alt+E')
    await page.fill(FIELD, 'x1')
    const asked = page.of('/api/tenants').length
    await page.press('Ctrl+Enter')
    expect(world.settings.promote_words).toEqual(['x1'])
    expect(page.of('/api/tenants')).toHaveLength(asked + 1) // which has how many there are
    const notice = page.the('.notice', '').textContent
    expect(notice).toContain('its run history was not saved')
    expect(notice).not.toContain('under 3 characters')
  })
  it('is saved once by two quick presses, and its own change is not said to be another’s', async () => {
    const { answers, world } = server()
    const page = await open('/l/acme/tenants/acme', answers)
    await page.press('Alt+E')
    await page.fill('One word, name or code a line', 'mine')
    const read = waiting()
    page.answers[WORDS] = read.answer
    const alerts: string[] = []
    const seen = new MutationObserver(() => alerts.push(...page.all('main [role=alert]').map((one) => one.textContent ?? '')))
    seen.observe(document.body, { childList: true, subtree: true })
    await Promise.all([page.press('Ctrl+Enter'), page.press('Ctrl+Enter')])
    await page.press('Ctrl+Enter')
    await read.give(world.settings)
    seen.disconnect()
    expect(page.of('/settings/words', 'POST')).toHaveLength(1)
    expect(page.the('.notice', '').textContent).toContain("Saved acme's word list: 1 word")
    expect(alerts).toEqual([])
    expect(page.all('textarea')).toEqual([])
    expect(page.all('ul.words li').map((one) => one.textContent)).toEqual(['mine'])
  })
  it('keeps what was typed while it was saved, on top of what was saved', async () => {
    const { answers, world } = server()
    const page = await open('/l/acme/tenants/acme', answers)
    await page.press('Alt+E')
    await page.fill(FIELD, 'mine')
    const post = waiting()
    const save = answers[`POST ${WORDS}/words`] as (asked: Asked) => unknown
    page.answers[`POST ${WORDS}/words`] = async (asked: Asked) => { await post.answer(); return save(asked) }
    await page.press('Ctrl+Enter')
    await page.fill(FIELD, 'mine\nand this')
    await post.give(null)
    expect(page.the('.notice', '').textContent).toContain("Saved acme's word list: 1 word")
    expect(box(page).value).toBe('mine\nand this')
    expect(document.activeElement).toBe(box(page))
    expect(page.all('main [role=alert]')).toEqual([]) // its own change is nobody else's
    await later(20_000)
    expect(box(page).value).toBe('mine\nand this')
    expect(page.all('main [role=alert]')).toEqual([])
    await page.press('Ctrl+Enter')
    expect(world.settings.promote_words).toEqual(['mine', 'and this'])
    expect(page.of('/settings/words', 'POST').map(({ body }) => (body as { base: number }).base)).toEqual([1, 2])
    expect(page.all('textarea')).toEqual([])
  })
  it('says how a save went, though the editor or the page was left meanwhile', async () => {
    for (const leave of ['Escape', 'Artifacts']) {
      for (const done of [true, false]) {
        const post = waiting()
        const page = await open('/l/acme/tenants/acme', { ...server().answers, [`POST ${WORDS}/words`]: post.answer })
        await page.press('Alt+E')
        await page.fill(FIELD, 'mine')
        await page.press('Ctrl+Enter')
        if (leave === 'Escape') await page.press('Escape')
        else await page.click(page.the('nav a', leave))
        await post.give(done ? { word_count: 1, changed: true, edit: 2, undo: 'RUN-SET', ...undoneBy() } : BUSY())
        const notice = page.the('.notice', '')
        if (done) {
          expect(notice.textContent).toContain("Saved acme's word list: 1 word")
          await page.press('Alt+Z')
          expect(page.of('/changes/RUN1/undo', 'POST')).toHaveLength(1)
        } else {
          expect(notice.textContent).toContain("acme's word list was not saved: another call of this level still runs")
          expect(notice.textContent).not.toContain('mine')
        }
        close()
      }
    }
  })
  it('is not closed over a new text by the first read after a save that could not be shown', async () => {
    const { answers, world } = server()
    const page = await open('/l/acme/tenants/acme', answers)
    await page.press('Alt+E')
    await page.fill('One word, name or code a line', 'mine')
    page.answers[WORDS] = () => refused(503, 'LEVEL_BUSY', 'another call of this level still runs', 'Try again when it has ended.')
    await page.press('Ctrl+Enter')
    expect(page.all('textarea')).toEqual([])
    await page.press('Alt+E')
    await page.fill('One word, name or code a line', 'typed after')
    page.answers[WORDS] = () => world.settings
    await later(60_000)
    expect(box(page).value).toBe('typed after')
  })
  it('that is as it was makes no run', async () => {
    const page = await open('/l/acme/tenants/acme', server().answers)
    await page.press('Alt+E')
    await page.fill('One word, name or code a line', `${SECRET}\nORA7\n\n`)
    await page.press('Ctrl+Enter')
    expect(page.of('/settings/words', 'POST')).toEqual([])
    expect(page.text).toContain("Nothing was changed in acme's word list")
    expect(page.all('textarea')).toEqual([])
  })
  it('that an Undo, or another page, makes empty leaves the focus where words are added', async () => {
    const { answers, world } = server()
    const page = await open('/l/acme/tenants/acme', answers)
    page.the('main button', 'Edit').focus()
    world.set([])
    await later(16_000)
    expect(focused()).toContain('Add the first words')
    world.set(['x'])
    await later(16_000)
    expect(focused()).toContain('Edit')
  })
  it('that another page changes takes no focus that was nowhere', async () => {
    const { answers, world } = server()
    const page = await open('/l/acme/tenants/acme', answers)
    ;(document.activeElement as HTMLElement).blur()
    world.set([])
    await later(16_000)
    expect(page.text).toContain('No words yet')
    expect(document.activeElement).toBe(document.body)
  })
  it('that is edited as its tenant is archived elsewhere is not saved, and says why', async () => {
    const { answers, world } = server()
    const page = await open('/l/acme/tenants/acme', answers)
    await page.press('Alt+E')
    await page.fill(FIELD, 'mine')
    world.change('acme', { status: 'archived' })
    await later(40_000)
    expect(page.the('main button', 'Save the list').textContent).toContain('acme is archived: nothing in it can be changed')
    await page.press('Ctrl+Enter')
    expect(page.of('/settings/words', 'POST')).toEqual([])
    expect(box(page).value).toBe('mine')
  })
  it('has no Edit in an archived tenant: the focus it had goes to Bring back', async () => {
    const page = await open('/l/acme/tenants/acme', server().answers)
    page.the('main button', 'Edit').focus()
    await page.click(page.button('Archive')) // which a click leaves without the focus on a Mac
    await moment()
    await page.press('Enter')
    expect(focused()).toContain('Bring back')
  })
  it('starts with the first words, and keeps the focus when that is left', async () => {
    const { answers } = server([])
    const page = await open('/l/acme/tenants/acme', answers)
    expect(page.text).toContain('Think of what you would not want a stranger to read')
    await page.press('Alt+E')
    await page.press('Escape')
    expect(focused()).toContain('Add the first words')
  })
  it('of an archived tenant can be read, and not changed', async () => {
    const { answers, world } = server([])
    world.tenants = world.tenants.map((one) => (one.name === 'acme' ? { ...one, status: 'archived' } : one))
    const page = await open('/l/acme/tenants/acme', answers)
    expect(page.text).toContain('It is archived. Bring it back to add some.')
    await page.press('Alt+E')
    expect(page.all('textarea')).toEqual([])
  })
  it('that a word of is refused says which, beside the text that was typed', async () => {
    const { error } = REAL.word_refused
    const page = await open('/l/acme/tenants/acme', { ...server().answers, [`POST ${WORDS}/words`]: refused(400, error.code, error.message, error.hint ?? '') })
    await page.press('Alt+E')
    await page.fill('One word, name or code a line', '\nAcme\n\nor\u200Ba7')
    await page.press('Ctrl+Enter')
    const alert = page.the('main [role=alert]', '')
    expect(alert.textContent).toContain('INVALID_WORD')
    expect(alert.textContent).toContain('Word 2 is or⟨200B⟩a7')
    const described = box(page).getAttribute('aria-describedby')?.split(' ').map((id) => document.getElementById(id))
    expect(described).toHaveLength(2)
    expect(described?.[0]?.contains(alert)).toBe(true)
    expect(box(page).value).toBe('\nAcme\n\nor\u200Ba7')
    expect(page.all('.notice')).toEqual([])
  })
  it.each([
    ['Bring that into mine', ['mine', 'theirs']],
    ['Keep only mine', ['ORA7', 'mine']],
  ])('that was changed elsewhere meanwhile is not lost without a word: %s', async (choice, kept) => {
    const { answers, world } = server()
    const page = await open('/l/acme/tenants/acme', answers)
    await page.press('Alt+E')
    await page.fill('One word, name or code a line', 'ORA7\nmine') // without KOBOLT-9
    world.set([SECRET, 'theirs']) // with theirs, and without ORA7
    await page.press('Ctrl+Enter')
    expect(world.settings.promote_words).toEqual([SECRET, 'theirs'])
    const said = page.the('main [role=alert]', '')
    expect(said.textContent).toContain('acme’s list was changed since you began.')
    expect(said.textContent).toContain('Added: “theirs”. Taken out: “ORA7”.')
    await page.press('Ctrl+Enter')
    expect(page.of('/settings/words', 'POST')).toHaveLength(1) // not before one is picked
    await page.click(page.button(choice))
    expect(document.activeElement).toBe(box(page))
    await page.press('Ctrl+Enter')
    expect(world.settings.promote_words).toEqual(kept)
  })
  it('says so also while it is typed, and never puts another text in its place', async () => {
    const { answers, world } = server()
    const page = await open('/l/acme/tenants/acme', answers)
    await page.press('Alt+E')
    await page.fill('One word, name or code a line', 'mine')
    world.set([SECRET, 'ORA7', 'theirs'])
    await later(16_000)
    expect(box(page).value).toBe('mine')
    const said = page.the('main [role=alert]', '')
    await later(40_000)
    expect(page.the('main [role=alert]', '')).toBe(said) // said once
    world.set([SECRET, 'ORA7']) // and taken back
    await later(16_000)
    expect(page.all('main [role=alert]')).toEqual([])
    await page.press('Ctrl+Enter')
    expect(world.settings.promote_words).toEqual(['mine'])
  })
  it('is not of personal, which can’t be archived either', async () => {
    const page = await open('/l/personal/tenants/personal', server().answers)
    expect(page.text).toContain('It has no word list: nothing is promoted out of it.')
    expect(page.all('main button:not(.pin-it)')).toEqual([])
    expect(page.of('/settings')).toEqual([])
  })
})

it('a tenant that is not there says so', async () => {
  const page = await open('/l/personal/tenants/%1B%5B31m', server().answers)
  expect(page.text).toContain('There is no tenant ^[[31m')
  expect(page.link('See the tenants there are')).toBeTruthy()
})

describe('words', () => {
  it('are read as the server reads them', () => {
    expect(wordsIn(' Acme   Retail \n\nORA7\r\nora7\nx\u2028y')).toEqual(['Acme Retail', 'ORA7', 'x', 'y'])
    expect(wordsIn('a\rb\vc\fd\x1ce\x1df\x1eg\x85h\u2029i')).toEqual([...'abcdefghi'])
    expect(wordsIn('Café\nCAFE\u0301')).toEqual(['Café'])
  })
  it('of two changes come together: what came is there, what went is gone', () => {
    expect(between(['a', 'b'], ['B', 'c'])).toEqual({ came: ['c'], went: ['a'] })
    expect(merged(['a', 'b', 'mine'], ['a', 'b'], ['b', 'c', 'MINE'])).toEqual(['b', 'mine', 'c'])
  })
})

describe('what the server really answers', () => {
  it('shows as the list, and as the page of a tenant', async () => {
    const page = await open('/l/acme/tenants', { '/api/start': REAL.start, '/api/tenants': REAL.tenants })
    expect(page.all('[data-row]')).toHaveLength(REAL.tenants.tenants.length)
    expect(page.text).not.toMatch(/null|undefined/)
    await page.click(page.the('[data-row=acme] a', 'Settings of'))
    close()
    for (const shown of [REAL.settings.set, REAL.settings.never_set]) {
      const own = await open('/l/acme/tenants/acme', { '/api/start': REAL.start, '/api/tenants': REAL.tenants, [WORDS]: shown })
      expect(own.all('ul.words li')).toHaveLength(shown.promote_words.length)
      expect(own.text).not.toMatch(/null|undefined/)
      close()
    }
  })
})
