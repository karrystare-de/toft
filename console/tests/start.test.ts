// "Start here" on Today of a new tenant (day.show's part `start`), with the server's own answers. What must
// never be: that it says something is there when it isn't or when nobody can tell, or that a press ticks it.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { MOMENT } from '../src/moment'
import type { StartAnswer, StartLine } from '../src/screens/today/shapes'
import { formOf, REAL } from './answers'
import { type Answers, type Asked, close, later, open, refused, settled, type ShownPage, START, undoneBy } from './page'

afterEach(close)
const AT = '/api/levels/acme'
const TODAY = '/l/acme/today'
const ofAcme = <T>(one: T): T => JSON.parse(JSON.stringify(one).replaceAll('mill', 'acme')) as T
const { empty: EMPTY, some: SOME, all: ALL } = ofAcme(REAL.start_here) as Record<'empty' | 'some' | 'all', StartAnswer & { start: NonNullable<StartAnswer['start']> }>
/** What is said when `line` of `of` is another. */
const but = (of: typeof EMPTY, line: StartLine['line'], other: Partial<StartLine>): typeof EMPTY => {
  const lines = of.start.lines.map((one) => (one.line === line ? { ...one, ...other } : one))
  return { ...of, start: { ...of.start, there: lines.filter(({ state }) => state === 'there').length, lines } }
}
const show = async (start: unknown, more: Answers = {}, at = TODAY): Promise<ShownPage> => {
  const page = await open(at, { [`${AT}/today/start`]: start as object, ...more })
  await vi.dynamicImportSettled()
  await settled()
  return page
}
const cards = (page: ShownPage) => page.all('.start-card')
const rows = (page: ShownPage) => page.all('.start-card [data-row]')
const words = (one: Element | undefined) => (one?.textContent ?? '').replace(/\s+/g, ' ').trim()
const signs = (page: ShownPage) => page.all('.start-card [role=img]').map((one) => one.getAttribute('aria-label'))
const row = (page: ShownPage, name: string) => page.the('.start-card [data-row]', name)

describe('what a new tenant is told first', () => {
  it('is its four things, none ticked, each with its form and the whole command', async () => {
    const page = await show(EMPTY)
    expect(page.all('main h1, main h2').slice(0, 2).map(words)).toEqual(['Today', 'Start here'])
    expect(signs(page)).toEqual(['not yet', 'not yet', 'not yet', 'not yet'])
    expect(rows(page).map((one) => words(one.querySelector('b') ?? undefined))).toEqual(['A profile', 'A lake', 'What you bring from Personal', 'The first backup'])
    expect(rows(page).map((one) => words(one.querySelector('code') ?? undefined))).toEqual([
      'toft --tenant acme vault add NAME --platform oracle --tag dev', 'toft --tenant acme storage create sales --kind lake',
      'toft --tenant acme use personal:NAME', 'toft --tenant acme backup create',
    ])
    expect(words(cards(page)[0])).toContain('What makes acme ready for work. In any order. Each is ticked when it is there.')
    for (const [name, says] of [['A profile', 'Add a profile…'], ['A lake', 'Make a lake…'], ['Personal', 'Pick from Personal…'], ['backup', 'Back up now…']] as const) {
      expect([...row(page, name).querySelectorAll('button')].map(words).join()).toContain(says)
    }
    expect(page.of('/today/start').length).toBe(1)
  })
  it('says what is there of each that is, and leads to its screen', async () => {
    const page = await show(SOME)
    expect(signs(page)).toEqual(['done', 'done', 'done', 'not yet'])
    expect(words(cards(page)[0])).toContain('3 of 4 done')
    expect(words(row(page, 'A profile'))).toContain('erp (oracle, dev, no secret yet)')
    expect(words(row(page, 'A lake'))).toContain('sales, no tables yet')
    expect(words(row(page, 'Personal'))).toContain('calendar_year, public_days and 1 more')
    expect([...row(page, 'A lake').querySelectorAll('button, code')]).toEqual([])
    expect(rows(page).map((one) => one.querySelector('a')?.getAttribute('href') ?? null)).toEqual(['/l/acme/vault', '/l/acme/lakes', '/l/acme/queries', null])
  })
  it('leads to the screen of what was brought last', async () => {
    for (const [type, there] of [['pipeline', 'pipelines'], ['preset', 'presets'], ['template', 'templates'], ['document', 'documents'], ['scope', 'artifacts']] as const) {
      const page = await show(but(SOME, 'personal', { type }))
      expect(row(page, 'Personal').querySelector('a')?.getAttribute('href')).toBe(`/l/acme/${there}`)
      close()
    }
  })
  it('says how old and how large the backup is', async () => {
    const page = await show(but(ALL, 'lake', { state: 'missing', names: [], total: 0, note: null }))
    expect(cards(page)).toEqual([]) // the server says whether it shows
    close()
    const shown = await show({ ...ALL, start: { ...ALL.start, shows: true } })
    expect(words(row(shown, 'backup'))).toMatch(/The first backup .*\d\d:\d\d, 214\.0 MiB/)
    expect(row(shown, 'backup').querySelector('a')?.getAttribute('href')).toBe('/l/acme/storage/backups')
  })
  it('never ticks what nobody can tell, and says why', async () => {
    const why = 'The folder of the backups isn’t there. Make it, or set `TOFT_BACKUP_DIR`.'
    const page = await show({ ...but(SOME, 'backup', { state: 'not_known', why }), not_whole: ['start'] })
    expect(signs(page)).toEqual(['done', 'done', 'done', 'not known'])
    expect(words(row(page, 'backup'))).toContain(why.replaceAll('`', '`'))
    expect(words(row(page, 'backup'))).toContain('Back up now…')
    expect(words(cards(page)[0])).not.toContain('there may be more')
  })
  it('says of a backup that is not whole why it is no tick', async () => {
    const page = await show(but(SOME, 'backup', { note: 'the last one is not whole: 2 files or folders are not in it' }))
    expect(signs(page)[3]).toBe('not yet')
    expect(words(row(page, 'backup'))).toContain('The last one is not whole: 2 files or folders are not in it.')
  })
  it('says that it can’t be told when the whole question fails, with no line', async () => {
    const page = await show(refused(503, 'LEVEL_UNREADABLE', 'its catalog can’t be read', 'Try again.'))
    expect(words(cards(page)[0])).toContain('its catalog can’t be read')
    expect(rows(page)).toEqual([])
  })
  it('keeps what it said when it can’t be asked again, with when that was', async () => {
    const page = await show(SOME)
    page.answers[`${AT}/today/start`] = refused(503, 'LEVEL_UNREADABLE', 'its catalog can’t be read', 'Try again.')
    await later(120_000)
    expect(rows(page)).toHaveLength(4)
    expect(words(cards(page)[0])).toContain('As it was today')
  })
  it('is nothing while it is asked for, nor once all is there', async () => {
    const page = await show(() => new Promise(() => undefined))
    expect(cards(page)).toEqual([])
    close()
    expect(cards(await show(ALL))).toEqual([])
  })
  it('is of an active tenant alone: Personal and an archived one are not asked', async () => {
    const mine = await show(EMPTY, { '/api/levels/personal/today/start': EMPTY }, '/l/personal/today')
    expect([cards(mine), mine.of('/today/start')]).toEqual([[], []])
    close()
    const levels = START.levels.map((one) => (one.name === 'acme' ? { ...one, status: 'archived', archived_at: '2026-12-01T00:00:00+00:00' } : one))
    const old = await show(EMPTY, { '/api/start': { ...START, levels } })
    expect([cards(old), old.of('/today/start')]).toEqual([[], []])
  })
})

describe('what a press on it does', () => {
  const box = (page: ShownPage, title: string) => page.the('.form-box', title)
  const none = (page: ShownPage) => { expect(page.all('.form-box')).toEqual([]) }

  it('copies the command as this computer types it', async () => {
    const copied = vi.fn(() => Promise.resolve())
    vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText: copied } })
    const page = await show(EMPTY, { '/api/start': { ...START, toft: './run.ps1' } })
    expect(words(row(page, 'A lake'))).toContain('./run.ps1 --tenant acme storage create sales --kind lake')
    await page.click(page.the('.start-card button', 'the command of a lake'))
    expect(copied.mock.calls).toEqual([['./run.ps1 --tenant acme storage create sales --kind lake']])
    expect(page.the('.notice', '').textContent).toContain('Copied the command.')
    vi.unstubAllGlobals()
  })
  it('adds a profile in the vault’s own form over the day, and ticks it when it is there', async () => {
    let now = EMPTY
    const page = await show(() => now, {
      [`${AT}/vault/forms`]: REAL.vault.forms,
      [`POST ${AT}/vault`]: () => { now = but(EMPTY, 'profile', { state: 'there', names: ['erp (sqlite)'], total: 1 }); return REAL.vault.added },
    })
    await page.press('Alt+P')
    await vi.dynamicImportSettled()
    await settled()
    expect(signs(page)[0]).toBe('not yet') // a press ticks nothing
    expect(words(box(page, 'Add a profile to acme'))).toContain('Nothing is connected to yet')
    await page.press('Escape')
    none(page)
    expect(signs(page)[0]).toBe('not yet')
    await page.press('Alt+P')
    await settled()
    await page.fill('name', 'erp')
    await page.fill('platform', 'sqlite')
    for (const field of page.all<HTMLInputElement>('.form-box .vault-field input')) {
      if (!field.value && field.type !== 'password') { field.value = 'x'; field.dispatchEvent(new Event('input', { bubbles: true })) }
    }
    await settled()
    await page.press('Ctrl+Enter')
    expect(page.of('/vault', 'POST')).toHaveLength(1)
    none(page)
    expect(location.pathname).toBe(TODAY)
    expect(signs(page)[0]).toBe('done')
    expect(document.activeElement?.closest('[data-row]')?.getAttribute('data-row')).toBe('profile')
  })
  it('makes a lake in the operation’s own form, and asks for no kind', async () => {
    let now = EMPTY
    const page = await show(() => now, {
      [`${AT}/commands/storage.create`]: formOf('storage.create'),
      [`POST ${AT}/commands/storage.create/start`]: { problems: [], asks: [], started: 'X' },
      [`${AT}/started/X`]: () => { now = but(EMPTY, 'lake', { state: 'there', names: ['sales'], total: 1, note: 'no tables yet' }); return { operation: 'storage.create', ended: true, run_id: 'R', warnings: [], errors: [], status: 'success', report: REAL.start_here.lake } },
    })
    await page.press('Alt+L')
    expect(words(box(page, 'Make a lake in acme'))).not.toContain('kind')
    await page.fill('scope', 'sales')
    await page.press('Ctrl+Enter')
    await later(3000)
    expect(page.of('/commands/storage.create/start', 'POST').map(({ body }) => (body as { params: object }).params)).toEqual([{ scope: 'sales', kind: 'lake' }])
    expect(signs(page)[1]).toBe('done')
    expect(page.the('.notice', '').textContent).toContain('Made the lake sales (storage.create).')
  })
  it('backs up in the backups’ own form, which says first what it would hold, and asks the other cards again', async () => {
    const page = await show(EMPTY, {
      [`${AT}/commands/backup.create`]: formOf('backup.create'),
      [`POST ${AT}/commands/backup.create/start`]: ({ body }: Asked) => ({ problems: [], asks: [], started: (body as { params: { dry_run?: boolean } }).params.dry_run ? 'dry' : 'made' }),
      [`${AT}/started/dry`]: REAL.storage.plans.create, [`${AT}/started/made`]: { ...REAL.storage.plans.made, runs_made: undefined },
    })
    await page.click(page.the('.start-card button', 'Back up now'))
    await later(1000)
    expect(words(box(page, 'Back up acme now'))).toContain('dry run')
    for (const field of page.all<HTMLInputElement>('.form-box .run-form input').filter(({ type }) => type !== 'checkbox')) {
      field.value = 'correct horse'
      field.dispatchEvent(new Event('input', { bubbles: true }))
    }
    await settled()
    const before = page.of('/today/backup').length
    await page.press('Ctrl+Enter')
    await later(3000)
    expect(page.of('/today/start').length).toBeGreaterThan(1)
    expect(page.of('/today/backup').length).toBeGreaterThan(before)
    expect(page.the('.notice', '').textContent).toContain('Backed up acme as')
  })
  it('lists what Personal has, and copies one at a time without leaving the day', async () => {
    let now = EMPTY
    const theirs = structuredClone(ofAcme(REAL.start_here.theirs))
    const first = theirs.theirs.find(({ type, name }) => type === 'query' && name === 'personal:rates')
    const page = await show(() => now, {
      [`${AT}/use/theirs`]: () => theirs,
      [`POST ${AT}/use/look`]: { ...REAL.use.look, name: 'rates', type: 'query', names: [], pins: [], notes: [], earlier: [], taken: false },
      [`POST ${AT}/use`]: () => {
        now = but(EMPTY, 'personal', { state: 'there', names: ['rates'], type: 'query', total: 1 })
        if (first) first.copy = { id: 'C', name: 'rates' }
        return { id: 'C', type: 'query', name: 'rates', ...undoneBy(() => { now = EMPTY; if (first) first.copy = null; return {} }) }
      },
    })
    await page.press('Alt+G')
    const picks = () => [...box(page, 'Pick from Personal').querySelectorAll('li')].map(words)
    expect(picks()).toHaveLength(theirs.theirs.length)
    expect(picks()[0]).toMatch(/^query calendar_year .*here as calendar_year/)
    expect(picks()[1]).not.toContain('here as')
    await page.fill('Find one by its name', 'rates query')
    expect(picks()).toHaveLength(1) // its type is found too
    await page.click(page.the('.form-box button', 'Use here: personal:rates'))
    await later(MOMENT)
    await page.press('Enter')
    expect(page.of('/use', 'POST').map(({ body }) => body)).toEqual([{ of: first?.id, to: 'rates' }])
    expect(location.pathname).toBe(TODAY)
    expect(picks()[0]).toContain('here as rates')
    expect(signs(page)[2]).toBe('done')
    await page.click(page.the('.notice button', 'Undo'))
    expect(picks()[0]).not.toContain('here as')
    expect(signs(page)[2]).toBe('not yet')
    await page.press('Escape')
    none(page)
  })
  it('says so when Personal has nothing to pick, or when that can’t be read', async () => {
    const page = await show(EMPTY, { [`${AT}/use/theirs`]: { theirs: [], more: false } })
    await page.press('Alt+G')
    expect(words(box(page, 'Pick from Personal'))).toContain('Personal has no query, pipeline, preset or template yet')
    close()
    const torn = await show(EMPTY, { [`${AT}/use/theirs`]: refused(503, 'CATALOG_UNREADABLE', 'it can’t be read', 'Try again.') })
    await torn.press('Alt+G')
    expect(words(box(torn, 'Pick from Personal'))).toContain('it can’t be read')
    expect(words(box(torn, 'Pick from Personal'))).not.toContain('has no query')
  })
  it('goes when it is dismissed, which the level keeps, and Undo has it back', async () => {
    const away = { is: false }
    const page = await show(() => ({ ...SOME, start: { ...SOME.start, put_away: away.is } }), {
      [`POST ${AT}/today/start`]: ({ body }: Asked) => { away.is = (body as { put_away: boolean }).put_away; return { put_away: away.is } },
    })
    const button = page.the('.start-card button', 'Dismiss')
    button.focus()
    await page.press('Alt+W')
    expect(page.of('/today/start', 'POST').map(({ body }) => body)).toEqual([{ put_away: true }])
    expect(cards(page)).toEqual([])
    expect(page.text).not.toContain('That was the last of the four') // it was not
    expect(document.activeElement).toBe(page.all('main')[0])
    expect(words(page.the('.notice', ''))).toContain('Start here is put away. The page of acme under Tenants shows it again.')
    await page.press('Ctrl+Z')
    expect(away.is).toBe(false)
    expect(rows(page)).toHaveLength(4)
  })
  it('is asked for seldom while it is put away, as nothing of it shows', async () => {
    const page = await show({ ...SOME, start: { ...SOME.start, put_away: true } })
    const asked = page.of('/today/start').length
    await later(120_000)
    expect(page.of('/today/start')).toHaveLength(asked)
  })
  it('stays when the level could not keep that it was dismissed', async () => {
    const page = await show(SOME, { [`POST ${AT}/today/start`]: refused(409, 'CATALOG_BUSY', 'the catalog is in use', 'Try again.') })
    await page.press('Alt+W')
    expect(rows(page)).toHaveLength(4)
    expect(words(page.the('.notice', ''))).toContain('the catalog is in use')
  })
  it('has nothing to dismiss while nobody can tell what is there', async () => {
    const page = await show(refused(503, 'LEVEL_UNREADABLE', 'its catalog can’t be read', 'Try again.'))
    expect(page.all('.start-card button').map(words).filter((one) => one.startsWith('Dismiss'))).toEqual([])
  })
  it('goes once the last of the four is there, says so, and leaves the focus to the page', async () => {
    let now = but(ALL, 'lake', { state: 'missing', names: [], total: 0, note: null })
    now.start.shows = true
    const page = await show(() => now)
    row(page, 'A lake').querySelector('button')?.focus()
    now = ALL
    await later(120_000)
    expect(cards(page)).toEqual([])
    const line = page.the('main [role=status]', 'That was the last of the four')
    expect(words(line)).toContain('acme is ready for work')
    expect(document.activeElement).toBe(page.all('main')[0])
  })
})

describe('the page of a tenant', () => {
  const COUNTS = `${AT}/today/start/counts`
  const its = (page: ShownPage) => page.all('section[aria-label="Start here"]')[0]
  const tenant = async (counts: object, at = '/l/acme/tenants/acme', more: Answers = {}) => {
    const page = await open(at, { '/api/tenants': ofAcme(REAL.tenants), [COUNTS]: counts, ...more })
    await settled()
    return page
  }
  it('says that it was put away and how much is there, and shows it again on Today', async () => {
    for (const at of ['/l/acme/tenants/acme', '/l/personal/tenants/acme']) {
      const away = { is: true }
      const page = await tenant(() => ({ ...REAL.start_here.counts, put_away: away.is }), at, {
        [`${AT}/today/start`]: () => ({ ...SOME, start: { ...SOME.start, put_away: away.is } }),
        [`POST ${AT}/today/start`]: ({ body }: Asked) => { away.is = (body as { put_away: boolean }).put_away; return { put_away: away.is } },
      })
      expect(words(its(page))).toContain('You put this card away. 3 of 4 done.')
      await page.press('Alt+S')
      await settled()
      expect(away.is).toBe(false)
      expect(location.pathname).toBe(TODAY)
      expect(rows(page)).toHaveLength(4)
      expect(words(page.the('.notice', ''))).toContain('Start here shows again.')
      await page.click(page.the('.notice button', 'Undo'))
      expect([away.is, cards(page)]).toEqual([true, []])
      close()
    }
  })
  it('says that it stands on Today, or why there is nothing to show, and nothing to press', async () => {
    const shown = await tenant({ ...REAL.start_here.counts, put_away: false, there: 2, not_known: 1 })
    expect(words(its(shown))).toContain('It stands on Today. 2 of 4 done, and one can’t be told now.')
    expect(its(shown)?.querySelector('a')?.getAttribute('href')).toBe(TODAY)
    expect(its(shown)?.querySelectorAll('button')).toHaveLength(0)
    close()
    for (const put_away of [true, false]) {
      const full = await tenant({ shows: false, there: 4, total: 4, put_away, not_known: 0 })
      expect(words(its(full))).toBe('Start hereAll 4 are there, so there is nothing to show.')
      close()
    }
  })
  it('changes nothing from Global, and says nothing of Personal, of an archived tenant or in a toft without the card', async () => {
    const all = await tenant(REAL.start_here.counts, '/global/tenants/acme')
    expect(words(its(all))).toContain('You put this card away. 3 of 4 done.')
    expect(its(all)?.querySelectorAll('button, a')).toHaveLength(0)
    close()
    expect(its(await tenant({}))).toBeUndefined()
    close()
    expect(its(await tenant(REAL.start_here.counts, '/l/personal/tenants/personal'))).toBeUndefined()
    close()
    const old = { ...REAL.tenants, tenants: REAL.tenants.tenants.map((one) => (one.name === 'acme' ? { ...one, status: 'archived', archived_at: '2026-12-01T00:00:00+00:00' } : one)) }
    const archived = await tenant(REAL.start_here.counts, '/l/acme/tenants/acme', { '/api/tenants': old })
    expect([its(archived), archived.of('/today/start/counts')]).toEqual([undefined, []])
  })
  it('says why it can’t be told', async () => {
    const page = await tenant(refused(503, 'LEVEL_UNREADABLE', 'its catalog can’t be read', 'Try again.'))
    expect(words(its(page))).toContain('its catalog can’t be read')
    expect(words(its(page))).not.toContain('nothing to show')
  })
})
