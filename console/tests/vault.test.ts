// Screen 30: a level's profiles, one of them with what names it, the forms that take a secret and
// never show it, and the copy of one that the page never gets.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { changed } from '../src/notices'
import { inPage } from '../src/undos'
import type { ClipState, Profile } from '../src/screens/vault/shapes'
import { lacking } from '../src/screens/vault/typed'
import { aboutOf, groupsOf, lineOf, namedSaid, needsALook, verdictOf } from '../src/screens/vault/words'
import { REAL, VAULT } from './answers'
import LACKS from './lacks.json'
import { type Answers, type Asked, close, focused, later, open, refused, settled, type ShownPage, START } from './page'

afterEach(() => {
  close()
  vi.restoreAllMocks()
})
const SECRET = 'planted-7Kq!'
const LEVEL = '/api/levels/acme'
const ENDED = REAL.vault.tested
const of = (name: string): Profile => VAULT.profiles.find((one) => one.name === name) as Profile
const like = (name: string, more: Partial<Profile> = {}): Profile => ({ ...of(name), ...more })

/** acme's vault on a server: what a page sends changes it, as another page or a terminal may. */
function server(profiles: Profile[] = VAULT.profiles) {
  const world = {
    profiles: [...profiles],
    clip: { copy: null, profile: null, field: null, state: null, left_s: 0 } as { copy: string | null; profile: string | null; field: string | null; state: ClipState | null; left_s: number },
    /** How the next test ends. */
    ends: ENDED.shop as object,
    change(name: string, to: Partial<Profile>) {
      world.profiles = world.profiles.map((one) => (one.name === name ? { ...one, ...to } : one))
    },
  }
  const live = (name: string) => world.profiles.find((one) => one.name === name && !one.archived_at)
  const pageOf = (which: string) => () => {
    const one = live(which) ?? world.profiles.find(({ id }) => id === which)
    if (!one) return refused(404, REAL.vault.gone.error.code, REAL.vault.gone.error.message, String(REAL.vault.gone.error.hint))
    const page = VAULT.pages[one.name as keyof typeof VAULT.pages] ?? VAULT.pages.api
    return { ...page, profile: one }
  }
  const answers: Answers = {
    [`${LEVEL}/vault`]: () => ({ profiles: world.profiles }),
    [`${LEVEL}/vault/forms`]: VAULT.forms,
    [`${LEVEL}/vault/copied`]: () => world.clip,
    [`POST ${LEVEL}/vault`]: ({ body }: Asked) => {
      const { secret, settings, tag, ...given } = body as { name: string; platform: string; settings: Record<string, string>; tag?: string; secret?: string }
      const id = `ID-${given.name}`
      world.profiles = [...world.profiles, like('api', { ...given, id, settings, environment: tag ?? null, secret: secret ? 'set' : 'not_set' })]
      return { name: given.name, id, has_secret: !!secret, run_id: 'RUN-ADD' }
    },
    [`POST ${LEVEL}/commands/vault.test/start`]: ({ body }: Asked) => {
      const { params, confirmed } = body as { params: { name: string }; confirmed?: string[] }
      const asks = live(params.name)?.environment === 'prod' && !confirmed ? ['It uses profile shop, which is a production profile.'] : []
      return { problems: [], asks, started: asks.length ? null : 'S1' }
    },
    [`${LEVEL}/started/S1`]: () => world.ends,
    ...Object.fromEntries(['first', 'erp-prod'].map((added) => [`${LEVEL}/vault/profile/${added}`, pageOf(added)])),
    ...Object.fromEntries(profiles.flatMap((one): [string, Answers[string]][] => [
      [`${LEVEL}/vault/profile/${one.name}`, pageOf(one.name)], [`${LEVEL}/vault/profile/${one.id}`, pageOf(one.id)],
      [`POST ${LEVEL}/vault/profile/${one.name}/copy`, () => {
        world.clip = { copy: `C-${one.name}`, profile: one.name, field: 'secret', state: 'on', left_s: 30 }
        return { profile: one.name, copy: `C-${one.name}`, clears_in_s: 30, run_id: 'RUN-COPY' }
      }],
      [`POST ${LEVEL}/vault/profile/${one.name}/archive`, ({ body }: Asked) => {
        if ((body as { id?: string }).id !== live(one.name)?.id) return refused(409, 'PROFILE_CHANGED', 'the profile is another one than you saw', 'Reload the page.')
        world.change(one.name, { archived_at: '2026-12-22T15:00:00Z', secret: 'deleted' })
        return { name: one.name, id: one.id, run_id: 'RUN-ARCHIVE' }
      }],
      [`POST ${LEVEL}/vault/profile/${one.name}/edit`, ({ body }: Asked) => {
        world.change(one.name, { changed: true, ...((body as { secret?: string }).secret ? { secret: 'set' } : {}) })
        return { name: one.name, id: one.id, changed: Object.keys(body as object), has_secret: true, run_id: 'RUN-EDIT' }
      }],
    ])),
  }
  return { world, answers }
}
const show = (address: string, { answers }: { answers: Answers }, more: Answers = {}) => open(`/l/acme/${address}`, { ...answers, ...more })
const rowOf = (page: ShownPage, name: string) => page.the(`[data-row="${of(name).id}"]`, '')
const inRow = (page: ShownPage, name: string, button: string) => {
  const [found] = [...rowOf(page, name).querySelectorAll('button')].filter((one) => one.textContent?.includes(button))
  if (!found) throw new Error(`no ${button} in ${rowOf(page, name).textContent}`)
  return found
}
const notice = (page: ShownPage) => page.all('.notice').map((one) => (one.textContent ?? '').replace(/\s+/g, ' ')).join('')
/** What the dialog on top says. */
const dialog = (page: ShownPage) => (page.all('dialog').at(-1)?.textContent ?? '').replace(/\s+/g, ' ')
const sent = (page: ShownPage) => page.asked.filter(({ method, path }) => method === 'POST' && !path.endsWith('/visit'))
const secretField = (page: ShownPage) => page.the('input[type=password]', '') as HTMLInputElement
/** Press a button as a hand does: it has the focus then. */
async function hand(page: ShownPage, button: HTMLElement): Promise<void> {
  button.focus()
  await page.click(button)
}
/** All that the page shows or that a browser keeps, and all it asked by an address. */
const everywhere = (page: ShownPage) => [
  page.shown, new XMLSerializer().serializeToString(document.body), document.title, location.href, JSON.stringify(history.state),
  JSON.stringify({ ...localStorage }), JSON.stringify({ ...sessionStorage }), JSON.stringify(page.asked.map(({ path, query }) => [path, query])),
].join('\n')

describe('the list', () => {
  it('has production first, and says of each where it is, how its last test went and whether it has a secret', async () => {
    const page = await show('vault', server())
    expect(page.all('.vault-group h2').map((one) => one.textContent)).toEqual(['Production', 'Development', 'Any environment'])
    expect(page.the('.vault-group', 'Production').textContent).toContain('Every test, change and archive here asks first')
    const [dwh, shop] = [rowOf(page, 'dwh').textContent, rowOf(page, 'shop').textContent]
    expect(dwh).toContain('oracle · dwh-scan.lantern.example:1521/DWH · toft_reader')
    expect(dwh).toContain('failedSECRET_UNAVAILABLE · ')
    expect(dwh).toContain('set, but gone from the keyring')
    expect(shop).toContain('ok')
    expect(shop).toContain('needs none')
    expect(rowOf(page, 'tills').textContent).toContain('test againchanged since its last test')
    expect(rowOf(page, 'partner').textContent).toContain('never tested')
    expect(page.text).toContain('6 profiles in acme, 2 of them for production. 2 failed their last test, 1 has no secret, 1 changed since its last test')
    expect(page.all('[data-row]').map((one) => one.dataset.row)).not.toContain(of('old-dwh').id)
  })
  it('leads to each with the first link of its row, and asks for nothing but what there is', async () => {
    const page = await show('vault', server())
    for (const line of page.all('[data-row]')) expect(line.querySelector('a, button')?.tagName).toBe('A')
    expect(sent(page)).toEqual([])
  })
  it('shows those that need a look, those that hold a word, and says of how many', async () => {
    const page = await show('vault', server())
    await page.click(page.button('Need a look'))
    expect(page.all('[data-row] a').map((one) => one.textContent)).toEqual(['dwh', 'lost-file', 'tills', 'api'])
    expect(page.text).toContain('Shows 4 of 7 profiles')
    await page.type('Find a profile', 'TOFT_READER')
    expect(page.all('[data-row] a').map((one) => one.textContent)).toEqual(['dwh'])
    await page.type('Find a profile', 'nothing like it')
    expect(page.text).toContain('No profile matches “nothing like it” in Need a look')
    expect(location.href).not.toContain('nothing')
    await page.press('Alt+X')
    expect(page.all('[data-row]')).toHaveLength(6)
  })
  it('says how many were archived, when each was, and adds one again with its settings but no secret', async () => {
    const page = await show('vault', server())
    await page.click(page.button('Archived1'))
    expect(page.the('.vault-group', '').textContent).toContain('Were live systems; no call can use them any more')
    expect(rowOf(page, 'old-dwh').textContent).toContain('archived')
    expect(page.the('[data-row] a', 'old-dwh').getAttribute('href')).toBe(`/l/acme/vault/${of('old-dwh').artifact_id}`)
    await page.click(inRow(page, 'old-dwh', 'Add it again'))
    expect((page.the('dialog input[placeholder*=erp-prod]', '') as HTMLInputElement).value).toBe('old-dwh')
    expect((page.the('dialog input[placeholder*=ORCL]', '') as HTMLInputElement).value).toBe('dwh-scan.lantern.example:1521/DWH')
    expect(secretField(page).value).toBe('')
    expect(dialog(page)).toContain('This will be a production profile')
  })
  it('adds one again with the classification it had, which may be higher than what its tag gives', async () => {
    const page = await show('vault?show=archived', server([like('old-dwh', { classification: 'restricted' })]))
    await page.click(inRow(page, 'old-dwh', 'Add it again'))
    await later(500)
    await page.press('Ctrl+Enter')
    expect(sent(page)[0]?.body).toMatchObject({ name: 'old-dwh', classification: 'restricted' })
  })
  it('of a level with none says what to do first, and one that is added is opened', async () => {
    const page = await show('vault', server([]))
    expect(page.text).toContain('acme has no profiles')
    expect(page.text).toContain('Add the first, then test it.')
    expect(page.all('input[type=search]')).toEqual([])
    await page.press('Alt+N')
    await page.fill('name', 'first')
    await page.fill('platform', 'http')
    await page.fill('base_url', 'https://api.example')
    await page.press('Ctrl+Enter')
    expect(location.pathname).toBe('/l/acme/vault/first')
    expect(notice(page)).toContain('Added first')
    expect(page.the('h1', '').textContent).toBe('first')
    expect(document.activeElement).toBe(page.the('main', ''))
  })
  it('of an archived tenant can be looked at only', async () => {
    const page = await show('vault', server(), { '/api/start': { ...START, levels: START.levels.map((one) => ({ ...one, status: one.name === 'acme' ? 'archived' : 'active' })) } })
    expect(page.text).toContain('acme is archived: nothing in it can be changed')
    expect(page.text).toContain('The live systems of a tenant that is archived')
    expect(page.all('[data-row] button, main button.main')).toEqual([])
    await page.press('Alt+N')
    expect(page.all('dialog[open]')).toEqual([])
  })
  it('says that Personal’s show in no tenant, and nothing before the server has said what there is', async () => {
    let give: (value: unknown) => void = () => undefined
    const page = await open('/l/personal/vault', { '/api/levels/personal/vault': () => new Promise((resolve) => { give = resolve }) })
    expect(page.text).toContain('Asking for the profiles of Personal')
    expect(page.text).not.toContain('has no profiles')
    give({ profiles: [] })
    await settled()
    expect(page.text).toContain('Personal has no profiles')
    expect(page.text).toContain('No tenant can read these profiles')
  })
  it('leaves the focus in the list when a row goes', async () => {
    const { world, answers } = server()
    const page = await show('vault', { answers })
    page.the('[data-row] a', 'tills').focus()
    world.change('tills', { archived_at: '2026-12-22T15:00:00Z' })
    await later(16_000)
    expect(document.activeElement?.textContent).toBe('api') // the next one
  })
})

describe('a test', () => {
  it('of a profile that is not for production starts at once, says so in its row, and how it went wherever the reader is', async () => {
    const { world, answers } = server()
    world.ends = { ...ENDED.tills, ended: false }
    const page = await show('vault', { answers })
    await page.click(inRow(page, 'tills', 'Test'))
    expect(sent(page).map(({ body }) => (body as { params: object }).params)).toEqual([{ name: 'tills' }])
    expect(rowOf(page, 'tills').textContent).toContain('testing…a few seconds')
    await page.click(inRow(page, 'tills', 'Testing…')) // a second press
    expect(sent(page)).toHaveLength(1)
    await page.click(page.the('nav a', 'Tools'))
    world.ends = ENDED.tills
    await later(5000)
    expect(notice(page)).toContain('tills is good: it opened and answered')
    await page.click(page.button('Open the run'))
    expect(location.pathname).toBe(`/l/acme/runs/${ENDED.tills.run_id}`)
  })
  it('of a production one asks first, saying what it does, and is sent only with a yes', async () => {
    const { world, answers } = server()
    world.change('dwh', { secret: 'set' })
    const page = await show('vault', { answers })
    await hand(page, inRow(page, 'dwh', 'Test in prod'))
    expect(sent(page).map(({ body }) => (body as { confirmed?: string[] }).confirmed)).toEqual([undefined])
    expect(dialog(page)).toContain('Test the production profile?')
    expect(dialog(page)).toContain('toft connects to dwh-scan.lantern.example:1521/DWH as toft_reader and runs one trivial call. It reads no row and changes nothing.')
    expect(dialog(page)).toContain('in a session of its own, opened in production. The rest of the console stays where it is.')
    await later(600)
    await page.press('Escape')
    expect(sent(page)).toHaveLength(1)
    expect(focused()).toContain('Test in prod')
    await page.click(inRow(page, 'dwh', 'Test in prod'))
    await later(600)
    await page.press('Enter')
    expect(sent(page).map(({ body }) => (body as { confirmed?: string[] }).confirmed)).toEqual([undefined, undefined, ['It uses profile shop, which is a production profile.']])
    expect(notice(page)).toContain('dwh is good: it logged in and answered')
  })
  it('that failed says the code, why, and what to do about it', async () => {
    const { world, answers } = server()
    world.ends = ENDED['lost-file']
    const page = await show('vault', { answers })
    await page.click(inRow(page, 'lost-file', 'Test'))
    expect(notice(page)).toContain('lost-file failed its test (FILE_NOT_FOUND): the database file of profile')
    expect(notice(page)).toContain('toft vault edit lost-file --settings path=FILE')
  })
  it('that was stopped before its end is not said to be good', async () => {
    const { world, answers } = server()
    world.ends = { ...ENDED.tills, status: 'killed', errors: null, report: null } as never
    const page = await show('vault', { answers })
    await page.click(inRow(page, 'tills', 'Test'))
    expect(notice(page)).toContain('tills failed its test (CALL_STOPPED)')
    expect(notice(page)).not.toContain('is good')
  })
  it('is started once by two quick presses', async () => {
    const page = await show('vault', server())
    const button = inRow(page, 'tills', 'Test')
    button.click()
    button.click()
    await settled()
    expect(sent(page)).toHaveLength(1)
  })
  it('that could not start says why, and can be tried again', async () => {
    const page = await show('vault', server(), { [`POST ${LEVEL}/commands/vault.test/start`]: refused(503, 'LEVEL_BUSY', 'another call of this level still runs', 'Try again.') })
    await page.click(inRow(page, 'tills', 'Test'))
    expect(notice(page)).toContain('another call of this level still runs')
    expect(inRow(page, 'tills', 'Test').getAttribute('aria-disabled')).toBeNull()
  })
})

describe('a copy', () => {
  it('is asked for by the profile’s name alone, says how long it stays, and that it was taken off', async () => {
    const { world, answers } = server()
    const page = await show('vault', { answers })
    await page.click(inRow(page, 'partner', 'Copy secret'))
    expect(sent(page).map(({ path, body }) => [path, body])).toEqual([[`${LEVEL}/vault/profile/partner/copy`, {}]])
    expect(notice(page)).toContain('The secret of partner is on the clipboard for 30 s, and shown nowhere')
    await later(10_000)
    expect(inRow(page, 'partner', 'Copied').textContent).toContain('Copied: 20 s')
    world.clip = { ...world.clip, state: 'cleared', left_s: 0 }
    await later(3000)
    expect(notice(page)).toContain('The clipboard was cleared: partner’s secret is no longer on it')
    expect(inRow(page, 'partner', 'Copy secret').textContent).not.toContain('Copied')
    const asked = page.of('/vault/copied').length
    await later(10_000)
    expect(page.of('/vault/copied')).toHaveLength(asked) // nothing more is asked of one that ended
  })
  it('of a production one says so, and that something else was copied since', async () => {
    const { world, answers } = server([like('partner', { environment: 'prod' })])
    const page = await show('vault', { answers })
    await page.click(inRow(page, 'partner', 'Copy secret'))
    expect(notice(page)).toContain('The PRODUCTION secret of partner is on the clipboard')
    world.clip = { ...world.clip, state: 'changed' }
    await later(2500)
    expect(notice(page)).toContain('You copied something else since, so toft left the clipboard as it is')
  })
  it('ends without taking the place of another change’s Undo', async () => {
    const { world, answers } = server()
    const page = await show('vault', { answers })
    await page.click(inRow(page, 'partner', 'Copy secret'))
    changed('Moved a task', inPage('acme', 'something in the page was changed', async () => undefined))
    world.clip = { ...world.clip, state: 'cleared' }
    await later(2500)
    expect(notice(page)).toContain('Moved a task')
    expect(inRow(page, 'partner', 'Copy secret')).toBeTruthy()
  })
  it('still shows on a page that is opened while it is on the clipboard, and never says that it is off when nobody can tell', async () => {
    const { world, answers } = server()
    world.clip = { copy: 'C', profile: 'partner', field: 'secret', state: 'on', left_s: 12 }
    const page = await show('vault/partner', { answers })
    expect(page.the('.card', 'Secret').textContent).toContain('On the clipboard for 12 s more. Paste it where you need it. It stays out of clipboard history and cloud sync.')
    page.answers[`${LEVEL}/vault/copied`] = refused(503, 'CONSOLE_STOPPED', 'the console does not answer', 'Start it.')
    await later(20_000)
    expect(page.the('.vault-clip', '').textContent).toContain('toft can’t say whether partner’s secret is on the clipboard')
  })
  it('on a machine without a clipboard says what to do, and that nothing was copied', async () => {
    const page = await show('vault', server(), { [`POST ${LEVEL}/vault/profile/partner/copy`]: refused(503, 'CLIPBOARD_UNAVAILABLE', 'there is no clipboard that this process may use', 'Run it in a terminal of your own desktop.') })
    await page.click(inRow(page, 'partner', 'Copy secret'))
    expect(notice(page)).toContain('Run it in a terminal of your own desktop.')
    expect(notice(page)).not.toContain('is on the clipboard')
    expect(page.text).not.toContain('Copied:')
  })
  it('that nobody can tell of says so, and never that nothing is there', async () => {
    const words = ['toft can’t tell whether the secret of partner is on the clipboard', 'Copy something else now, so that it is not.'] as const
    const page = await show('vault/partner', server(), { [`POST ${LEVEL}/vault/profile/partner/copy`]: refused(500, 'CLIPBOARD_UNSURE', ...words) })
    await page.press('Alt+P')
    for (const said of words) expect(notice(page)).toContain(said)
    expect(page.the('.vault-clip', '').textContent).toContain('toft can’t say whether partner’s secret is on the clipboard: copy something else to be sure')
    expect(page.text).not.toContain('On the clipboard for')
    expect(page.of('/vault/copied')).toHaveLength(1) // nothing more is to be known of it
  })
  it('that was refused for another reason leaves the card as it was', async () => {
    const page = await show('vault/partner', server(), { [`POST ${LEVEL}/vault/profile/partner/copy`]: refused(500, 'CLIPBOARD_FAILED', 'the clipboard did not take the secret, and nothing of it is there', 'Try again.') })
    await page.press('Alt+P')
    expect(notice(page)).toContain('nothing of it is there')
    expect(page.all('.vault-clip')).toEqual([])
  })
  it('that ends with the terminal says so as long as it is there', async () => {
    const warnings = [{ code: 'COPY_ENDS_WITH_MAIN', message: 'what takes the secret off ends if the terminal does', hint: 'Keep that terminal open for the next 30 seconds.' }]
    const { answers, world } = server()
    const copied = answers[`POST ${LEVEL}/vault/profile/partner/copy`] as (asked?: Asked) => object
    const page = await show('vault/partner', { answers }, { [`POST ${LEVEL}/vault/profile/partner/copy`]: () => ({ ...copied(), warnings }) })
    await page.press('Alt+P')
    expect(notice(page).split('Keep that terminal open for the next 30 seconds.')).toHaveLength(2) // once
    await page.press('Alt+0') // there is something left to do, which that level's page says
    expect(notice(page)).toMatch(/^In acme: a (PRODUCTION )?secret is on the clipboard for 30 s, and shown nowhere\.\s+A page of acme says more here\./)
    expect(notice(page)).not.toContain('terminal')
    await page.press('Alt+2')
    await later(10_000) // the notice is gone by then
    expect(notice(page)).toBe('')
    expect(page.the('.vault-clip', '').textContent).toContain('Keep that terminal open')
    world.clip = { ...world.clip, state: 'cleared', left_s: 0 }
    await later(3000)
    expect(page.the('.vault-clip', '').textContent).not.toContain('Keep that terminal open')
  })
  it.each([
    ['of another secret', { copy: 'C-other', profile: 'dwh', field: 'secret', state: 'on' as const, left_s: 30 }, 'You copied something else since'],
    ['of none, as after a start anew', { copy: null, profile: null, field: null, state: null, left_s: 0 }, 'toft can’t say whether partner’s secret is on the clipboard'],
  ])('ends when the server tells %s', async (_, clip, words) => {
    const { world, answers } = server()
    const page = await show('vault', { answers })
    await page.click(inRow(page, 'partner', 'Copy secret'))
    world.clip = clip
    await later(2500)
    expect(notice(page)).toContain(words)
    expect(inRow(page, 'partner', 'Copy secret').textContent).not.toContain('Copied')
  })
  it('can’t be asked for on its page while one is made', async () => {
    const page = await show('vault/partner', server(), { [`POST ${LEVEL}/vault/profile/partner/copy`]: () => new Promise(() => undefined) })
    const button = page.the('.card button', 'Copy without showing')
    expect(button.getAttribute('aria-disabled')).toBeNull()
    await page.click(button)
    expect(button.getAttribute('aria-disabled')).toBe('true')
    expect(button.textContent).toContain('A change of it is being made')
  })
  it('is made once by two quick presses', async () => {
    const page = await show('vault', server())
    const button = inRow(page, 'partner', 'Copy secret')
    button.click()
    button.click()
    await settled()
    expect(sent(page)).toHaveLength(1)
  })
})

describe('the form of a new one', () => {
  async function filled(page: ShownPage): Promise<void> {
    await page.press('Alt+N')
    await page.fill('name', 'erp-prod')
    await page.fill('platform', 'oracle')
    await page.fill('tag', 'prod')
    await page.fill('dsn', 'db1:1521/ORCL')
    await page.fill('user', 'toft_reader')
  }
  it('asks for what its platform takes, sends the secret once, and shows it nowhere', async () => {
    const page = await show('vault', server())
    await filled(page)
    expect(dialog(page)).toContain('host:port/service, or a TNS alias. It never holds a login.')
    expect(dialog(page)).toContain('For this platform it is the password. Nothing you type shows, and it can’t be read back here.')
    expect(dialog(page)).toContain('Production: only a session opened in prod can use it.')
    expect(dialog(page)).toContain('confidential (default)')
    expect(dialog(page)).toContain('nothing typed')
    await page.fill('secret', SECRET)
    expect(dialog(page)).toContain('typed, hidden')
    expect(everywhere(page)).not.toContain(SECRET)
    await page.press('Ctrl+Enter')
    expect(sent(page).map(({ path, body }) => [path, body])).toEqual([[`${LEVEL}/vault`, {
      name: 'erp-prod', platform: 'oracle', tag: 'prod', settings: { dsn: 'db1:1521/ORCL', user: 'toft_reader' }, secret: SECRET,
    }]])
    expect(page.all('dialog')).toEqual([])
    expect(notice(page)).toContain('Added erp-prod. Test it to see that it answers')
    expect(everywhere(page)).not.toContain(SECRET)
    expect(location.pathname).toBe('/l/acme/vault/erp-prod')
    expect(page.the('h1', '').textContent).toBe('erp-prod')
  })
  it('has a field for the secret that shows nothing, not even how long it is', async () => {
    const page = await show('vault', server())
    await filled(page)
    await page.fill('secret', SECRET)
    expect(secretField(page).classList).toContain('no-ink')
    expect(page.the('.typed-hidden', '').textContent).toBe('typed, hidden')
    expect(secretField(page).getAttribute('aria-describedby')?.split(' ').map((id) => document.getElementById(id)?.textContent).join(' ')).toContain('typed, hidden')
    await page.fill('platform', 'sqlite')
    expect(page.all('input[type=password]')).toEqual([]) // it needs none
  })
  it('waits for a name, a platform and what the platform must have', async () => {
    const page = await show('vault', server())
    await page.press('Alt+N')
    const why = () => page.button('Add it').textContent
    expect(why()).toContain('Give it a name first')
    await page.fill('name', 'erp')
    expect(why()).toContain('Pick its platform first')
    await page.fill('platform', 'oracle')
    await page.fill('user', 'x')
    expect(why()).toContain('Give its dsn first')
    await page.press('Ctrl+Enter')
    expect(sent(page)).toEqual([])
    await page.fill('settings', 'port=1521') // it stands for nothing
    expect(why()).toContain('Give its dsn first')
    await page.fill('settings', 'host=db1')
    expect(why()).toContain('Give its service first')
    await page.fill('settings', 'host=db1\nservice=ORCL') // these two take its place
    await page.press('Ctrl+Enter')
    expect((sent(page)[0]?.body as { settings: object }).settings).toEqual({ user: 'x', host: 'db1', service: 'ORCL' })
  })
  it('says that a line is no setting when it is sent, and not that it lacks one', async () => {
    const page = await show('vault', server())
    await page.press('Alt+N')
    await page.fill('name', 'erp')
    await page.fill('platform', 'oracle')
    await page.fill('user', 'x')
    await page.fill('settings', 'host db1') // the dsn may be meant by it
    expect(page.button('Add it').textContent).not.toContain('first')
    await page.press('Ctrl+Enter')
    expect(page.the('.vault-field.wrong', '').textContent).toContain('A line here is no NAME=VALUE')
    expect(sent(page)).toEqual([])
  })
  it('changes one that lacks a setting, as it did before, and none that would lack one by it', async () => {
    const old = like('partner', { platform: 'oracle', environment: 'dev', settings: { host: 'db1', user: 'x' } })
    const page = await show('vault/partner', server([old]))
    await page.press('Alt+E')
    await page.fill('user', '')
    expect(dialog(page)).toContain('Give its user first')
    await page.fill('user', 'reader')
    expect(dialog(page)).not.toContain('Give its')
    await page.press('Ctrl+Enter')
    await later(600)
    await page.press('Enter', page.the('dialog[role=alertdialog]', ''))
    expect(sent(page)[0]?.body).toEqual({ settings: { user: 'reader' } })
  })
  it.each(LACKS as [string, Record<string, string>, string[]][])('says what a profile on %s with %j lacks, as the server does', (platform, settings, lacks) => {
    expect(lacking(VAULT.forms.platforms.find(({ name }) => name === platform), settings)).toEqual(lacks)
  })
  it('does not send a secret that a platform without one was given before', async () => {
    const page = await show('vault', server())
    await filled(page)
    await page.fill('secret', SECRET)
    await page.fill('platform', 'sqlite')
    await page.fill('path', 'C:/data/app.db')
    await page.press('Ctrl+Enter')
    expect(sent(page)[0]?.body).toEqual({ name: 'erp-prod', platform: 'sqlite', tag: 'prod', settings: { path: 'C:/data/app.db' } })
  })
  it('says a refusal at the field it is about, with what was typed still there', async () => {
    const { error } = REAL.vault.taken
    const page = await show('vault', server(), { [`POST ${LEVEL}/vault`]: refused(409, error.code, error.message, String(error.hint)) })
    await filled(page)
    await page.fill('secret', SECRET)
    await page.press('Ctrl+Enter')
    expect(page.the('.vault-field.wrong', '').textContent).toContain('is taken by `shop`')
    expect(document.activeElement).toBe(page.the('.vault-field.wrong input', ''))
    expect((document.activeElement as HTMLInputElement).value).toBe('erp-prod')
    expect(secretField(page).value).toBe(SECRET)
    expect(everywhere(page)).not.toContain(SECRET)
  })
  it('says at the field of a setting that it takes a number', async () => {
    const wrong = refused(400, 'SETTINGS_INVALID', '`user` is a whole number, 0 or more, and what was given is not', 'Give digits alone: --settings user=VALUE.')
    const page = await show('vault', server(), { [`POST ${LEVEL}/vault`]: wrong })
    await filled(page)
    await page.press('Ctrl+Enter')
    expect(page.the('.vault-field.wrong', '').textContent).toContain('is a whole number, 0 or more')
    expect((document.activeElement as HTMLInputElement).value).toBe('toft_reader')
  })
  it('says one that is about no field below them all', async () => {
    const page = await show('vault', server(), { [`POST ${LEVEL}/vault`]: refused(503, 'LEVEL_BUSY', 'another call still runs', 'Wait for it.') })
    await filled(page)
    await page.press('Ctrl+Enter')
    expect(page.the('dialog .error', '').textContent).toContain('Wait for it.')
    expect(page.button('Add it').getAttribute('aria-disabled')).toBeNull()
  })
  it('refuses a line that is no setting without repeating it, and one that is given twice', async () => {
    const page = await show('vault', server())
    await filled(page)
    await page.fill('settings', SECRET)
    await page.press('Ctrl+Enter')
    expect(page.the('.vault-field.wrong', '').textContent).toContain('A line here is no NAME=VALUE')
    await page.fill('settings', 'user=other')
    await page.press('Ctrl+Enter')
    expect(page.the('.vault-field.wrong', '').textContent).toContain('user is given twice')
    expect(sent(page)).toEqual([])
  })
  it('says which setting looks like a secret', async () => {
    const { error } = REAL.vault.in_settings
    const page = await show('vault', server(), { [`POST ${LEVEL}/vault`]: refused(400, error.code, error.message, String(error.hint)) })
    await filled(page)
    await page.fill('settings', `token=${SECRET}`)
    await page.press('Ctrl+Enter')
    expect(page.the('.vault-field.wrong', '').textContent).toContain('settings never hold a secret')
    expect(document.activeElement?.tagName).toBe('TEXTAREA')
  })
  it('gives the same as a command, and says only that there is a secret', async () => {
    const copied: string[] = []
    vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText: async (text: string) => void copied.push(text) } })
    const page = await show('vault', server(), { [`POST ${LEVEL}/vault/command`]: REAL.vault.command })
    await filled(page)
    await page.fill('secret', SECRET)
    await page.press('Alt+G')
    expect(sent(page).map(({ body }) => body)).toEqual([{ name: 'erp-prod', platform: 'oracle', tag: 'prod', settings: { dsn: 'db1:1521/ORCL', user: 'toft_reader' }, has_secret: true }])
    expect(copied).toEqual([REAL.vault.command.command])
    expect(notice(page)).toContain('It asks for the secret, typed hidden.')
    expect(dialog(page)).toContain('vault add --platform http')
    // of the secret it holds that there is one, and no more: another one makes the same command
    await page.fill('secret', `${SECRET}-2`)
    expect(dialog(page)).toContain('vault add --platform http')
    await page.fill('secret', '')
    expect(dialog(page)).not.toContain('vault add --platform http')
  })
  it('asks before a reload would lose what is typed, also once it is closed: until it is thrown away', async () => {
    const page = await show('vault', server())
    const asks = () => !window.dispatchEvent(new Event('beforeunload', { cancelable: true }))
    await page.press('Alt+N')
    expect(asks()).toBe(false)
    await page.fill('name', 'erp')
    expect(asks()).toBe(true)
    await page.press('Escape')
    expect(asks()).toBe(true)
    await page.click(page.button('Discard'))
    expect(asks()).toBe(false)
  })
})

describe('the page of one', () => {
  it('closes its form as soon as it is saved, and not when it has asked what there is now', async () => {
    const page = await show('vault/partner', server())
    await page.press('Alt+E')
    await page.fill('host', 'files2.example')
    await page.press('Ctrl+Enter')
    page.answers[`${LEVEL}/vault/profile/partner`] = () => new Promise(() => undefined)
    await later(500)
    await page.click(page.the('dialog[role=alertdialog] button', 'Save'))
    expect(notice(page)).toContain('Saved partner')
    expect(page.all('dialog')).toEqual([])
  })
  it('says no time of a test that ended before it began, as the clock was put back', async () => {
    const of = server()
    const last = VAULT.profiles.find(({ name }) => name === 'shop')?.last_test
    of.world.change('shop', { last_test: last && { ...last, finished_at: '2026-01-01T00:00:00+00:00' } })
    const page = await show('vault/shop', of)
    expect(page.the('.vault-verdict', '').textContent).toMatch(/okIt answered today/)
    expect(page.the('.vault-verdict', '').textContent).not.toContain('It took')
  })
  it('says when it last answered, what it is, and what names it, with the way there', async () => {
    const page = await show('vault/shop', server())
    expect(page.the('h1', '').textContent).toBe('shop')
    expect(page.text).toContain('This is acme’s live system. Only a session opened in prod can use it.')
    expect(page.the('.vault-verdict', '').textContent).toMatch(/okIt answered today \d\d:\d\d\./)
    expect(page.the('.vault-verdict', '').textContent).toContain('It took 7.0 s.')
    expect(page.the('.card', 'What names it').querySelector('a')?.getAttribute('href')).toBe('/l/acme/presets/one')
    expect(page.the('.card', 'Latest runs').textContent).toContain('vault.test')
    expect(page.the('.card', 'Secret').textContent).toContain('A file on this machine needs no login.')
    expect(page.all('.vault-list a').length).toBeGreaterThan(2)
    expect(sent(page)).toEqual([])
  })
  it('of one that failed says why and what to do, and gives it a secret from there', async () => {
    const page = await show('vault/dwh', server())
    expect(page.the('.vault-verdict [role=alert]', '').textContent).toContain('SECRET_UNAVAILABLE')
    expect(page.text).toContain('call_timeout_ms600000 instead of none')
    expect(page.text).toContain('the OS keyring has no entry for it. Give it again.')
    await page.press('Alt+S')
    expect(document.activeElement).toBe(secretField(page))
    await page.fill('secret', SECRET)
    await page.press('Ctrl+Enter')
    expect(dialog(page)).toContain('Save the changes to dwh?')
    await later(600)
    await page.press('Alt+Y') // it is production
    expect(sent(page).map(({ path, body }) => [path, body])).toEqual([[`${LEVEL}/vault/profile/dwh/edit`, { secret: SECRET }]])
    expect(notice(page)).toContain('Saved dwh. Test it to see that it still answers')
    expect(everywhere(page)).not.toContain(SECRET)
    expect(page.the('.card', 'Secret').textContent).toContain('It is the password, in the OS keyring.')
  })
  it('sends only what was changed, after it said what is replaced and what will use it', async () => {
    const page = await show('vault/shop', server())
    await page.press('Alt+E')
    expect(dialog(page)).toContain('You are changing a production profile')
    await page.fill('path', '/data/new.db')
    await page.fill('settings', 'mode=ro')
    await page.press('Ctrl+Enter')
    const asks = page.the('dialog[role=alertdialog]', '').textContent
    expect(asks).toContain('What you gave replaces its settings. toft keeps no copy of what it replaces, so this has no Undo.')
    expect(asks).toContain('2 things in acme name this profile, and will log in with what you gave from the next run on.')
    await later(600)
    await page.press('Escape')
    expect(sent(page)).toEqual([])
    expect((page.the('dialog input[placeholder*="app.db"]', '') as HTMLInputElement).value).toBe('/data/new.db')
    await page.press('Ctrl+Enter')
    await later(500)
    await page.click(page.button('Change production'))
    expect(sent(page)[0]?.body).toEqual({ settings: { path: '/data/new.db', mode: 'ro' } })
  })
  it('takes away a setting that was emptied, and a tag', async () => {
    const page = await show('vault/partner', server([like('partner', { environment: 'dev' })]))
    await page.press('Alt+E')
    await page.fill('port', '')
    await page.fill('tag', '')
    await page.press('Ctrl+Enter')
    await later(600)
    await page.press('Enter', page.the('dialog[role=alertdialog]', ''))
    expect(sent(page)[0]?.body).toEqual({ settings: { port: null }, tag: '' })
  })
  it('says what a terminal changed under it, in the form, in the question and in the notice', async () => {
    const at = server()
    const { world } = at
    const page = await show('vault/partner', at)
    await page.press('Alt+E')
    await page.fill('user', 'mine')
    world.change('partner', { settings: { ...of('partner').settings, user: 'theirs', host: 'moved.example' } })
    await later(16_000) // the page looks again
    expect(dialog(page)).toContain('The user was changed since you began. It says now: theirs')
    expect(page.all<HTMLInputElement>('dialog input').map(({ value }) => value)).toContain('moved.example') // nobody typed there
    world.change('partner', { settings: { ...of('partner').settings, user: 'theirs too', host: 'moved.example' } })
    await page.press('Ctrl+Enter')
    await later(600)
    expect(page.the('dialog[role=alertdialog]', '').textContent).toContain('It was changed since you began: its user was “theirs too”.')
    await page.press('Enter', page.the('dialog[role=alertdialog]', ''))
    expect(sent(page)[0]?.body).toEqual({ settings: { user: 'mine' } })
    expect(notice(page)).toContain('Saved partner. It was changed meanwhile: its user was “theirs too”. Test it')
  })
  it('sends nothing when nothing was changed', async () => {
    const page = await show('vault/partner', server())
    await page.press('Alt+E')
    expect(dialog(page)).toContain('set, and kept as it is')
    await later(500)
    await page.press('Ctrl+Enter')
    expect(sent(page)).toEqual([])
    expect(notice(page)).toContain('Nothing was changed in partner')
  })
  it('is archived with Del and a yes of its own, which says what will fail, and then says that it is', async () => {
    const page = await show('vault/shop', server())
    await page.press('Delete')
    expect(dialog(page)).toContain('Archive shop?')
    expect(dialog(page)).toContain('This can’t be undone: to use it again you add it again.')
    expect(dialog(page)).toContain('2 things in acme name it and will fail: one, two.')
    await later(600)
    await page.press('Enter')
    expect(sent(page)).toEqual([]) // Enter is no yes to this
    await page.press('Alt+Y')
    expect(sent(page).map(({ path, body }) => [path, body])).toEqual([[`${LEVEL}/vault/profile/shop/archive`, { id: of('shop').id }]])
    expect(location.pathname).toBe('/l/acme/vault')
    expect(page.all('[data-row]').map((one) => one.dataset.row)).not.toContain(of('shop').id)
    expect(notice(page)).toContain('Archived shop')
    expect(notice(page)).toContain("This can't be undone.")
    expect(notice(page)).not.toContain('Undo Alt')
    expect(document.activeElement).toBe(page.the('main', '')) // the start of the page that is there now
  })
  it('of an archived one says so, and does nothing with it', async () => {
    const page = await show(`vault/${of('old-dwh').id}`, server())
    expect(page.text).toContain('An archived profile can’t be brought back; its name is free')
    expect(page.all('button').map((one) => one.textContent).join()).not.toMatch(/Test|Edit|Copy without/)
  })
  it('that is out of date archives no other profile of its name, and shows what there is', async () => {
    const { world, answers } = server()
    const page = await show('vault/shop', { answers })
    world.change('shop', { id: 'ID-new' }) // archived and added again, in a terminal
    await page.press('Delete')
    await later(600)
    await page.press('Alt+Y')
    expect(notice(page)).toContain('the profile is another one than you saw')
    expect(location.pathname).toBe('/l/acme/vault/shop')
    expect(world.profiles.find(({ id }) => id === 'ID-new')?.archived_at).toBeNull()
  })
  it('says what could not be read of what may name it, on its page and before it is archived', async () => {
    const message = 'pipeline has 3 that can’t be read, and that may name the profile: pipeline one, pipeline two, pipeline three'
    const warnings = [{ code: 'NAMES_NOT_TOLD', message, hint: 'Look at each before you archive the profile: toft pipeline show NAME' }]
    const { answers } = server()
    const with_ = (name: string) => ({ ...(answers[`${LEVEL}/vault/profile/${name}`] as () => object)(), warnings })
    const page = await show('vault/partner', { answers }, { [`${LEVEL}/vault/profile/partner`]: () => with_('partner'), [`${LEVEL}/vault/profile/shop`]: () => with_('shop') })
    const card = () => page.the('.card', 'What names it').textContent
    expect(card()).toContain('Not everything here could be read: see the top of the page')
    expect(page.the('.not-answered', '').textContent).toContain(message)
    expect(page.text).not.toContain('Nothing saved in acme names it')
    await page.press('Delete')
    expect(dialog(page)).toContain('Not everything saved in acme could be read, so something may name it that is not told here')
    expect(dialog(page)).toContain(message)
    expect(dialog(page)).not.toContain('Nothing saved in acme names it')
    await later(600)
    await page.press('Escape')
    // also of one that something is known to name
    await page.click(page.the('nav a', 'Vault'))
    await page.click(page.link('shop'))
    expect(card()).toContain('Each fails when this profile stops working. Not everything here could be read')
    await page.press('Delete')
    expect(dialog(page)).toContain('2 things in acme name it and will fail: one, two.')
    expect(dialog(page)).toContain(message)
  })
  it('says that its secret goes with it only when it has one, and warns when it is still there', async () => {
    const warnings = [{ code: 'SECRET_NOT_DELETED', message: 'its secret is still in the OS keyring', hint: 'Remove it with your keyring’s tool.' }]
    const { answers, world } = server()
    const page = await show('vault/partner', { answers }, {
      [`POST ${LEVEL}/vault/profile/partner/archive`]: () => {
        world.change('partner', { archived_at: '2026-12-22T15:00:00Z', secret: 'deleted' })
        return { name: 'partner', id: of('partner').id, run_id: 'R', warnings }
      },
    })
    await page.press('Delete')
    expect(dialog(page)).toContain('and its secret is deleted from the OS keyring. This can’t be undone: to use it again you add it again, secret included.')
    expect(dialog(page)).toContain('Nothing saved in acme names it.')
    await later(500)
    await page.click(page.button('Archive it'))
    expect(notice(page)).toContain('Remove it with your keyring’s tool.')
    expect(notice(page)).not.toContain('its secret is deleted')
  })
  it('of one that is not there says so, with the close names and the way back', async () => {
    const page = await show('vault/dhw', server(), { [`${LEVEL}/vault/profile/dhw`]: refused(404, 'PROFILE_NOT_FOUND', REAL.vault.gone.error.message, String(REAL.vault.gone.error.hint)) })
    expect(page.text).toContain('acme has no profile “dhw”')
    expect(page.text).toContain('Did you mean `dwh`?')
    await page.click(page.link('See the profiles of acme'))
    expect(location.pathname).toBe('/l/acme/vault')
  })
  it('keeps what is typed in its form when the profile is archived elsewhere', async () => {
    const { world, answers } = server()
    const page = await show('vault/partner', { answers })
    await page.press('Alt+E')
    await page.fill('host', 'files2.example')
    world.change('partner', { archived_at: '2026-12-22T15:00:00Z' })
    await later(16_000)
    expect((page.the('dialog input[placeholder*="sftp.example"]', '') as HTMLInputElement).value).toBe('files2.example')
  })
  it('gives the focus back to the button whose key opened a question', async () => {
    const page = await show('vault/partner', server())
    ;(document.activeElement as HTMLElement).blur()
    await page.press('Delete')
    await later(600)
    await page.press('Escape')
    expect(focused()).toContain('Archive')
  })
  it('gives it back too when the server had to say first that it asks', async () => {
    const { answers } = server()
    const start = answers[`POST ${LEVEL}/commands/vault.test/start`] as (asked: Asked) => object
    const page = await show('vault/shop', { answers }, {
      [`POST ${LEVEL}/commands/vault.test/start`]: async (asked: Asked) => { await new Promise((ok) => { setTimeout(ok, 300) }); return start(asked) },
    })
    ;(document.activeElement as HTMLElement).blur()
    await page.press('Alt+K')
    await later(1000)
    expect(dialog(page)).toContain('Test the production profile?')
    await page.press('Escape')
    expect(focused()).toContain('Test in production')
  })
  it('asks nothing more once it is left', async () => {
    const page = await show('vault/partner', server())
    await page.click(page.the('nav a', 'Tools'))
    const asked = page.of('/vault/profile/partner').length
    await later(60_000)
    expect(page.of('/vault/profile/partner')).toHaveLength(asked)
  })
})

it('in Global says how many each level has, and nothing of them', async () => {
  const page = await open('/global/vault', { '/api/levels/acme/vault/count': { profiles: 6 }, '/api/levels/borealis/vault/count': { profiles: 1 } })
  expect(page.text).toContain('acme6 profiles')
  expect(page.text).toContain('borealis1 profile')
  expect(page.asked.filter(({ path }) => /vault(\/profile|$)/.test(path))).toEqual([])
})

describe('in words', () => {
  it('a level’s line says what needs a look, or that all answered', () => {
    const well = like('shop')
    expect(lineOf([], 'acme')).toBe('Where acme’s systems are, and who logs in to them.')
    expect(lineOf([well], 'acme')).toBe('1 profile in acme, for production. It answered its last test.')
    expect(lineOf([well, { ...well, environment: null }], 'acme')).toBe('2 profiles in acme, 1 of them for production. Every one answered its last test.')
    expect(lineOf([like('partner')], 'acme')).toBe('1 profile in acme, not for production. It was never tested.')
    expect(lineOf([like('dwh', { secret: 'not_set' })], 'acme')).toBe('1 profile in acme, for production. It failed its last test, has no secret.')
  })
  it('a profile says where it is by its settings, whatever its platform', () => {
    expect(aboutOf(like('api', { platform: 'postgres', settings: { host: 'db2', database: 'shop', user: 'me' } }))).toBe('postgres · db2/shop · me')
    expect(aboutOf(like('api', { platform: 'ews', settings: { server: 'mail.example', mailbox: 'a@b.example' } }))).toBe('ews · mail.example · a@b.example')
    expect(aboutOf(like('api', { platform: 'pdftools', settings: {} }))).toBe('pdftools')
  })
  it('needs a look: a failed or outdated test, or no secret; not one that needs none, nor an archived one', () => {
    expect(VAULT.profiles.filter(needsALook).map(({ name }) => name).sort()).toEqual(['api', 'dwh', 'lost-file', 'tills'])
    expect(needsALook(like('dwh', { archived_at: '2026-12-01T00:00:00Z' }))).toBe(false)
  })
  it('a test that was changed after tells that, not how it went; one that was stopped failed', () => {
    const last = of('shop').last_test
    expect(verdictOf(like('dwh', { changed: true }), false).pill).toBe('test again')
    expect(verdictOf(like('dwh', { changed: true }), true).pill).toBe('testing…')
    expect(verdictOf(like('shop', { last_test: last && { ...last, status: 'interrupted' } }), false).text).toContain('interrupted')
  })
  it('groups have those of another tag between dev and none', () => {
    const tags = [null, 'uat', 'prod', 'dev'].map((environment) => like('shop', { environment }))
    expect(groupsOf(tags, 'live').map(({ name }) => name)).toEqual(['Production', 'Development', 'uat', 'Any environment'])
  })
  it('of what names a profile the first three are said, and how many more', () => {
    expect(namedSaid(['a', 'b', 'c', 'd'], 9)).toBe('a, b, c and 6 more')
    expect(namedSaid(['a'], 1)).toBe('a')
  })
})
