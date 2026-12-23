// Screen 32: every tenant and personal, and one of them with its promote word list.
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Settings, Tenant } from '../src/screens/tenants/shapes'
import { between, merged, wordsIn } from '../src/screens/tenants/words'
import { REAL } from './answers'
import { type Answers, type Asked, close, counts, focused, later, open, refused, START, settled } from './page'

afterEach(close)
const tenant = (name: string, more: Partial<Tenant> = {}): Tenant => ({
  name, display_name: null, status: 'active', created_at: '2026-03-02T08:00:00Z', archived_at: null,
  personal: name === 'personal', word_count: 0, ...more,
})
const settings = (words: string[], edit = 1, more: Partial<Settings> = {}): Settings =>
  ({ promote_words: words, changed_at: '2026-12-20T08:00:00Z', edit, ...more })
const WORDS = '/api/levels/acme/settings'
const SECRET = 'KOBOLT-9'

/** A server with tenants that can be archived, and acme's word list, both as the tests change them. */
function server(words: string[] = [SECRET, 'ORA7']) {
  const world = {
    tenants: [
      tenant('personal'), tenant('acme', { display_name: 'Acme Retail', word_count: words.length }), tenant('borealis'),
      tenant('dunmore', { status: 'archived', archived_at: '2026-11-30T08:00:00Z', word_count: 2 }),
    ],
    settings: settings(words),
    /** Another page or a terminal changes the list. */
    set(now: string[]) { world.settings = settings(now, world.settings.edit + 1) },
  }
  const move = (name: string, status: string) => () => {
    const already = world.tenants.find((one) => one.name === name)?.status === status
    world.tenants = world.tenants.map((one) => (one.name === name ? { ...one, status, archived_at: status === 'active' ? null : '2026-12-22T15:00:00Z' } : one))
    return { ...world.tenants.find((one) => one.name === name), already, run_id: `RUN-${status}` }
  }
  const answers: Answers = {
    '/api/start': () => ({ ...START, levels: world.tenants.map(({ name, display_name, status }) => ({ name, display_name, status, current: false })) }),
    '/api/tenants': () => ({ tenants: world.tenants }),
    [WORDS]: () => world.settings,
    [`POST ${WORDS}/words`]: ({ body }: Asked) => {
      const { words: given, base } = body as { words: string[]; base: number }
      if (base !== world.settings.edit) return refused(409, 'CHANGED_SINCE', "acme's promote word list was changed since yours was read", 'Nothing was saved.')
      world.set(wordsIn(given.join('\n')))
      return { word_count: world.settings.promote_words.length, changed: true, edit: world.settings.edit, undo: 'RUN-SET' }
    },
    [`POST ${WORDS}/undo`]: () => { world.set(words); return { word_count: words.length, edit: world.settings.edit, undo: 'RUN-UNDO' } },
    ...Object.fromEntries(['acme', 'borealis', 'dunmore'].flatMap((name) => [
      [`POST /api/tenants/${name}/archive`, move(name, 'archived')], [`POST /api/tenants/${name}/unarchive`, move(name, 'active')],
    ])),
  }
  return { world, answers }
}
const rowOf = (page: Awaited<ReturnType<typeof open>>, name: string) => page.the(`[data-tenant=${name}]`, '')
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
    const names = (group: string) => groupOf(page, group).querySelectorAll('[data-tenant]')
    expect([...names('Active')].map((one) => (one as HTMLElement).dataset.tenant)).toEqual(['acme', 'borealis'])
    expect([...names('Archived')].map((one) => (one as HTMLElement).dataset.tenant)).toEqual(['dunmore'])
    expect(rowOf(page, 'acme').textContent).toMatch(/Acme Retail.*acme.*2 Mar.*no.*2 words/)
    expect(rowOf(page, 'borealis').textContent).toContain('no words yet')
    const personal = rowOf(page, 'personal')
    expect(personal.textContent).toContain('none: nothing leaves it')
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
    expect(page.asked.filter(({ method }) => method !== 'GET')).toEqual([])
    expect(page.of('/api/tenants').length).toBeGreaterThan(2)
  })
  it('change nothing in Global, which has them too', async () => {
    const page = await open('/global/tenants', server().answers)
    expect(page.text).toContain('Global is read-only.')
    expect(page.all('main button')).toEqual([])
    expect(page.link('Open in Personal').getAttribute('href')).toBe('/l/personal/tenants')
    await page.click(page.the('[data-tenant=acme] td:first-child a', ''))
    expect(window.location.pathname).toBe('/global/tenants/acme')
    expect(page.text).toContain('2 words')
    expect(page.all('main button')).toEqual([])
    expect(page.of('/settings')).toEqual([])
  })
  it('say what to do when there is none', async () => {
    const page = await open('/l/personal/tenants', { '/api/tenants': { tenants: [tenant('personal')] } })
    expect(page.text).toContain('No active tenant, and your own level.')
    expect(page.text).toContain('Make one, or bring back one that is archived.')
    expect(page.text).toContain('Nothing archived.')
  })
})

describe('archiving', () => {
  it('asks first, says what still runs and that the secrets stay, and can be undone', async () => {
    const { answers, world } = server()
    const page = await open('/l/personal/tenants', { ...answers, '/api/levels/acme/runs/counts': counts(2) })
    await pressOn(page, '[data-tenant=acme] button', 'Archive')
    const question = page.the('dialog', 'Archive Acme Retail?')
    expect(question.textContent).toContain('2 runs are still going in acme')
    expect(question.textContent).toMatch(/secrets stay in the OS keyring/)
    expect(page.of('/api/levels/acme/runs/counts')[0]?.query).toEqual({ status: 'running' })
    await moment()
    await page.press('Escape')
    expect(world.tenants[1]?.status).toBe('active')
    expect(focused()).toContain('Archive Acme Retail')

    await pressOn(page, '[data-tenant=acme] button', 'Archive')
    await moment()
    await page.press('Enter')
    expect(page.of('/acme/archive', 'POST')).toHaveLength(1)
    expect(page.text).toContain('Archived Acme Retail')
    expect(groupOf(page, 'Archived').textContent).toContain('Acme Retail')
    // its row is in another table: the focus is on it there, and the level switcher says so
    expect(document.activeElement).toBe(rowOf(page, 'acme').querySelector('a'))
    expect(page.the('header button', 'acme').textContent).toContain('archived')

    await moment()
    await page.press('Alt+Z')
    expect(page.of('/acme/unarchive', 'POST')).toHaveLength(1)
    expect(groupOf(page, 'Active').textContent).toContain('Acme Retail')
    expect(document.activeElement).toBe(rowOf(page, 'acme').querySelector('a'))
  })
  it('says when it can’t be told what still runs', async () => {
    const page = await open('/l/personal/tenants', { ...server().answers, '/api/levels/acme/runs/counts': refused(503, 'LEVEL_BUSY', 'acme is busy', 'Wait.') })
    await pressOn(page, '[data-tenant=acme] button', 'Archive')
    expect(page.the('dialog', 'Archive').textContent).toContain('acme does not say what still runs in it: acme is busy')
  })
  it('that somebody else did first is told, with nothing to undo', async () => {
    const { answers, world } = server()
    const page = await open('/l/personal/tenants', answers)
    world.tenants = world.tenants.map((one) => (one.name === 'acme' ? { ...one, status: 'archived' } : one))
    await pressOn(page, '[data-tenant=acme] button', 'Archive')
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
    expect(page.all('main button').map((one) => one.textContent)).toEqual([expect.stringContaining('Bring back')])
    await moment()
    await page.press('Alt+R')
    expect(page.text).toContain('Acme Retail is active again')
    expect(focused()).toContain('Archive')
  })
  it('goes on asking nothing once its page was left', async () => {
    const { answers } = server()
    const page = await open('/l/personal/tenants', answers)
    await pressOn(page, '[data-tenant=acme] button', 'Archive')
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

describe('a new tenant', () => {
  const form = async (more: Answers = {}) => {
    const { answers, world } = server()
    const page = await open('/l/personal/tenants', { ...answers, ...more })
    await pressOn(page, 'main button', 'New tenant')
    return { page, world }
  }
  it('is made with the names as typed, and its page says what to do first', async () => {
    const { page, world } = await form({
      'POST /api/tenants': ({ body }: Asked) => {
        const made = tenant('gamma', { display_name: (body as { display_name: string }).display_name })
        world.tenants = [...world.tenants, made]
        return { ...made, already: false, run_id: 'RUN-MADE' }
      },
    })
    expect(document.activeElement).toBe(page.all('dialog input')[0])
    await page.press('Ctrl+Enter')
    expect(page.of('/api/tenants', 'POST')).toEqual([]) // no name yet
    await page.fill('name', ' gamma ')
    await page.fill('display_name', 'none')
    await page.press('Ctrl+Enter')
    expect(page.of('/api/tenants', 'POST')[0]?.body).toEqual({ name: 'gamma', display_name: 'none' })
    expect(window.location.pathname).toBe('/l/personal/tenants/gamma')
    expect(page.text).toContain('Made gamma. It has a place in the level switcher now')
    expect(page.the('header button', 'gamma')).toBeTruthy()
    expect(page.the('section', 'What to do first').textContent).toContain('Three things to do first')
    expect(page.link('Add the words in gamma').getAttribute('href')).toBe('/l/gamma/tenants/gamma')
    await page.press('Alt+D')
    expect(window.location.pathname).toBe('/l/gamma/runs/RUN-MADE')
  })
  it('with a name that is refused says so at the field, with one that would do', async () => {
    const { error } = REAL.tenant_refused
    const { page } = await form({ 'POST /api/tenants': refused(400, error.code, error.message, error.hint ?? '') })
    await page.fill('name', 'Dunmore Böoks_2')
    await page.press('Ctrl+Enter')
    const field = page.the('dialog input[aria-invalid=true]', '') as HTMLInputElement
    expect(document.getElementById(field.getAttribute('aria-describedby')?.split(' ')[0] ?? '')?.textContent).toContain('INVALID_NAME')
    await pressOn(page, 'button', 'Use dunmore-books_2')
    expect(field.value).toBe('dunmore-books_2')
    expect(document.activeElement).toBe(field)
    expect(page.all('dialog [role=alert]')).toEqual([])
  })
  it('that is there already, and archived, says to bring that back', async () => {
    const { page } = await form({ 'POST /api/tenants': refused(409, 'TENANT_EXISTS', 'there is a tenant dunmore', 'Pick another name.') })
    await page.fill('name', 'dunmore')
    await page.press('Ctrl+Enter')
    expect(page.the('dialog', 'New tenant').textContent).toContain('It is archived: bring it back from the list.')
  })
  it('is copied as a command, and Esc leaves things as they are', async () => {
    const wrote = vi.fn(async () => undefined)
    vi.stubGlobal('navigator', { clipboard: { writeText: wrote } })
    const { page } = await form({ '/api/tenants/command': REAL.tenant_command })
    await page.fill('name', 'gamma')
    await page.press('Alt+G')
    expect(wrote).toHaveBeenCalledWith(REAL.tenant_command.command)
    expect(page.of('/api/tenants/command')[0]?.query).toEqual({ name: 'gamma' })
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
    expect(page.of('/settings/undo', 'POST')[0]?.body).toEqual({ run_id: 'RUN-SET' })
    expect(world.settings.promote_words).toEqual([SECRET, 'ORA7'])
    expect(page.all('ul.words li').map((one) => one.textContent)).toEqual([SECRET, 'ORA7'])
  })
  it('is saved once by two quick presses, and its own change is not said to be another’s', async () => {
    const { answers, world } = server()
    const page = await open('/l/acme/tenants/acme', answers)
    await page.press('Alt+E')
    await page.fill('One word, name or code a line', 'mine')
    let answer: () => void = () => undefined
    page.answers[WORDS] = () => new Promise((resolve) => { answer = () => resolve(world.settings) })
    const alerts: string[] = []
    const seen = new MutationObserver(() => alerts.push(...page.all('main [role=alert]').map((one) => one.textContent ?? '')))
    seen.observe(document.body, { childList: true, subtree: true })
    await page.press('Ctrl+Enter')
    await page.press('Ctrl+Enter', box(page))
    answer()
    await settled()
    seen.disconnect()
    expect(page.of('/settings/words', 'POST')).toHaveLength(1)
    expect(page.the('.notice', '').textContent).toContain("Saved acme's word list: 1 word")
    expect(alerts).toEqual([])
    expect(page.all('textarea')).toEqual([])
    expect(page.all('ul.words li').map((one) => one.textContent)).toEqual(['mine'])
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
  it('has no Edit in an archived tenant: the focus it had goes to Bring back', async () => {
    const page = await open('/l/acme/tenants/acme', server().answers)
    page.the('main button', 'Edit').focus()
    await page.press('Alt+R')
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
    expect(page.the('main [role=alert]', '').textContent).toContain('INVALID_WORD')
    expect(page.text).toContain('Word 2 is or⟨200B⟩a7')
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
    expect(page.all('main button')).toEqual([])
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
  })
  it('of two changes come together: what came is there, what went is gone', () => {
    expect(between(['a', 'b'], ['B', 'c'])).toEqual({ came: ['c'], went: ['a'] })
    expect(merged(['a', 'b', 'mine'], ['a', 'b'], ['b', 'c', 'MINE'])).toEqual(['b', 'mine', 'c'])
  })
})

describe('what the server really answers', () => {
  it('shows as the list, and as the page of a tenant', async () => {
    const page = await open('/l/acme/tenants', { '/api/start': REAL.start, '/api/tenants': REAL.tenants })
    expect(page.all('[data-tenant]')).toHaveLength(REAL.tenants.tenants.length)
    expect(page.text).not.toMatch(/null|undefined/)
    await page.click(page.the('[data-tenant=acme] a', 'Settings of'))
    close()
    for (const shown of [REAL.settings.set, REAL.settings.never_set]) {
      const own = await open('/l/acme/tenants/acme', { '/api/start': REAL.start, '/api/tenants': REAL.tenants, [WORDS]: shown })
      expect(own.all('ul.words li')).toHaveLength(shown.promote_words.length)
      expect(own.text).not.toMatch(/null|undefined/)
      close()
    }
  })
})
