// Screen 33, Backups: the list, and making, restoring, pruning and deleting one: each shows what a
// dry run says first, and is made in its operation's form.
import { afterEach, describe, expect, it } from 'vitest'
import { createApp } from 'vue'
import type { Started } from '../src/screens/search/form'
import RunForm from '../src/screens/search/RunForm.vue'
import { heard, underWay, watched, watchOver } from '../src/screens/storage/backups'
import type { Backup } from '../src/screens/storage/shapes'
import { formOf, REAL } from './answers'
import { type Answers, callOf, callsTold, close, focused, goTo, later, madeBy, open, refused, type ShownPage, START } from './page'

afterEach(close)
const LEVEL = '/api/levels/acme'
const AT = '/l/acme/storage/backups'
const { backups: LISTED, plans: PLANS } = REAL.storage
const [first] = LISTED.backups as [Backup]
const PASSPHRASE = 'correct horse'
const listed = (backups: object[] = [first]) => ({ [`${LEVEL}/storage/backups`]: { ...LISTED, backups } })
const asked = (page: ShownPage, operation: string) =>
  page.of(`/commands/${operation}/start`, 'POST').map(({ body }) => body as { params: Record<string, unknown>; confirmed?: string[] })
const ASKS = ['It takes the place of the level.']

/** The operation's form, its dry run (`dry`), and what a call of it came to (`done`). */
function call(operation: 'backup.create' | 'backup.restore' | 'backup.prune', dry: Partial<Started>, done: Partial<Started> = {}, asks: string[] = []): Answers {
  return {
    [`${LEVEL}/commands/${operation}`]: formOf(operation),
    [`POST ${LEVEL}/commands/${operation}/start`]: ({ body }) => {
      const { params, confirmed } = body as { params: Record<string, unknown>; confirmed?: string[] }
      if (params.dry_run) return { problems: [], asks: [], started: `${operation}-dry` }
      return asks.length && !confirmed ? { problems: [], asks, started: null } : { problems: [], asks: [], started: operation }
    },
    [`${LEVEL}/started/${operation}-dry`]: { operation, ended: true, run_id: 'D', warnings: [], errors: [], status: 'success', ...dry },
    [`${LEVEL}/started/${operation}`]: { operation, ended: true, run_id: 'R', warnings: [], errors: [], status: 'success', ...done },
  }
}
const typeSecrets = async (page: ShownPage, ...texts: string[]) => {
  const fields = page.all<HTMLInputElement>('.form-box input').filter((field) => field.type !== 'checkbox')
  expect(fields).toHaveLength(texts.length)
  for (const [at, text] of texts.entries()) {
    const field = fields[at] as HTMLInputElement
    field.value = text
    field.dispatchEvent(new Event('input', { bubbles: true }))
  }
  await later(1)
}
const notice = (page: ShownPage) => page.the('.notice', '').textContent ?? ''

it('says how one ended that was started from another form, which is gone', async () => {
  const its = { operation: 'backup.create' }
  const { now, answers } = callsTold(callOf('X', its))
  const page = await open('/l/acme/runs', { ...answers, [`${LEVEL}/started/X`]: { ...PLANS.made, ended: false } })
  void watchOver('acme', 'backup.create', 'X')
  await later(2000)
  page.answers[`${LEVEL}/started/X`] = PLANS.made
  now.calls = [callOf('X', { ...its, status: 'success' })]
  await later(6000)
  expect(page.text).toContain('backup.create ended well.')
})

describe('the backups of a level', () => {
  it('says what of a backup is encrypted, and what can be read without the passphrase', async () => {
    const page = await open(AT, listed([first]))
    const said = page.text.replace(/\s+/g, ' ')
    expect(said).toContain('Only the passwords and other secrets in it are encrypted, with a passphrase you choose: whoever can read the folder can read the rest.')
    expect(said).toContain('toft keeps the passphrase nowhere: without it a restore brings back everything but the logins’ passwords and keys.')
  })
  it('says of one that lost a part, and of one dated later than now, that it does not count', async () => {
    const page = await open(AT, listed([{ ...first, whole: false, gone: 'files.jsonl' }, { ...first, name: 'acme-x', ahead: true }]))
    const [lost, ahead] = page.all('table.backups tbody tr')
    expect(lost?.textContent).toContain('not whole any more')
    expect(lost?.textContent).not.toContain('lacks')
    expect(lost?.querySelector('.pill')?.getAttribute('title')).toBe('Gone from its folder: files.jsonl. It can’t be restored.')
    expect(ahead?.textContent).toContain('dated later than now')
  })
  it('shows each with when it was made, its size and what it holds, and where they go', async () => {
    const other = { ...first, name: 'acme-2026-12-20T0805-replaced', replaced: true, secrets: 3, files: 1234 }
    const page = await open(AT, listed([first, other, { ...first, name: 'acme-x', whole: false, left_out: 2, elsewhere: true }]))
    const rows = page.all('table.backups tbody tr').map((row) => row.textContent)
    expect(rows).toHaveLength(3)
    expect(rows[0]).toMatch(/256\.0 KiB.*\d+ catalogs · 0 files/)
    expect(rows[0]).not.toMatch(/Delete|replaced|elsewhere/)
    expect(rows[1]).toMatch(/replaced by a restore.*1,234 files · 3 secrets \(encrypted\).*Delete/)
    expect(rows[2]).toMatch(/made elsewhere.*lacks 2/)
    expect(page.text).toContain('/home/me/.toft-backups')
    expect(page.text).toContain('prune keeps the last 10')
    expect(page.the('.tabs a', 'Backups').textContent).toContain('3')
    expect(page.text).toContain('Storage, Doctor and backups')
  })
  it('says what to do when there are none, and offers nothing in an archived level', async () => {
    const page = await open(AT)
    expect(page.text).toContain('No backups of acme yet')
    expect(page.text).toContain('toft --tenant acme backup create')
    close()
    const levels = START.levels.map((one) => (one.name === 'acme' ? { ...one, status: 'archived' } : one))
    const archived = await open(AT, { '/api/start': { ...START, levels }, ...listed() })
    expect(archived.button('Back up now').getAttribute('aria-disabled')).toBe('true')
    expect(archived.all('table.backups button')).toHaveLength(0)
  })
  it('shows a name as the text it is, and the first fifty until more are asked for', async () => {
    const page = await open(AT, listed(Array.from({ length: 60 }, (_, at) => ({ ...first, name: `<img src=x>${at}` }))))
    expect(page.all('table.backups img')).toHaveLength(0)
    expect(page.all('table.backups tbody tr')).toHaveLength(50)
    await page.press('Alt+M')
    expect(page.all('table.backups tbody tr')).toHaveLength(60)
  })
  it('counts them on the other tabs too, and says nothing there of a folder that can’t be read', async () => {
    const page = await open('/l/acme/storage', { [`${LEVEL}/storage/backups`]: refused(400, 'PATH_IN_SOURCE_TREE', 'it is in a checkout', 'Move it.') })
    expect(page.text).not.toContain('it is in a checkout')
    close()
    const own = await open(AT, { [`${LEVEL}/storage/backups`]: refused(400, 'PATH_IN_SOURCE_TREE', 'it is in a checkout', 'Move it.') })
    expect(own.text).toMatch(/it is in a checkout.*Move it\./)
  })
})

describe('making a backup', () => {
  it('shows a dry run first, then takes the passphrase twice, and can be undone', async () => {
    const page = await open(AT, {
      ...listed(), ...call('backup.create', PLANS.create, { ...PLANS.made, ...madeBy('R', { operation: 'backup.create' }) }),
      [`POST ${LEVEL}/changes/R/undo`]: { started: 'X' },
      [`${LEVEL}/started/X`]: { operation: 'backup.delete', ended: true, run_id: 'X', warnings: [], errors: [], status: 'success', report: {} },
    })
    await page.press('Alt+B')
    await later(500)
    expect(asked(page, 'backup.create').map(({ params }) => params)).toEqual([{ dry_run: true }])
    const plan = page.the('.plan', '').textContent
    expect(plan).toMatch(/dry run.*It holds.*\d+ catalogs.*It skips.*temp scopes and the trash/)
    expect(plan).not.toContain('promote word') // personal has none
    expect(focused()).not.toBe('')
    await typeSecrets(page, PASSPHRASE, 'another')
    await page.press('Ctrl+Enter')
    expect(page.text).toContain('the two are not the same')
    expect(asked(page, 'backup.create')).toHaveLength(1)
    await typeSecrets(page, PASSPHRASE, PASSPHRASE)
    await page.press('Ctrl+Enter')
    await later(1000)
    expect(asked(page, 'backup.create').at(-1)?.params).toEqual({ passphrase: PASSPHRASE })
    expect(notice(page)).toContain('Backed up acme as personal-2026-12-22T1400 (backup.create).')
    expect(page.shown + new XMLSerializer().serializeToString(document.body) + JSON.stringify([{ ...localStorage }, { ...sessionStorage }]) + location.href).not.toContain(PASSPHRASE)
    await page.press('Alt+Z')
    await later(1000)
    expect(page.of('/changes/R/undo', 'POST')).toHaveLength(1)
    expect(notice(page)).toContain('Undone: ')
  })
  it('holds the form back until the dry run has said something, and shows why one failed', async () => {
    let ended = false
    const errors = [{ code: 'DISK_FULL', message: 'there is no room', hint: 'Free some.', field: null }]
    const page = await open(AT, {
      ...listed(), ...call('backup.create', {}),
      [`${LEVEL}/started/backup.create-dry`]: () => ({ operation: 'backup.create', ended, run_id: 'D', warnings: [], errors: ended ? errors : [], status: ended ? 'failed' : undefined, report: {} }),
    })
    await page.press('Alt+B')
    await later(500)
    expect(page.the('.form-box', '').textContent).toContain('Seeing what it would do')
    expect(page.all('.form-box .run-form')).toHaveLength(0)
    ended = true
    await later(3000)
    expect(page.the('.form-box', '').textContent).toMatch(/DISK_FULL.*there is no room.*Free some\./)
    expect(page.all('.form-box .run-form')).toHaveLength(0)
    await page.press('Escape')
    expect(page.all('.form-box')).toHaveLength(0)
  })
})

describe('restoring one', () => {
  const restoring = (dry: Partial<Started> = {}, done: Partial<Started> = {}) => ({
    ...listed(), ...call('backup.restore', { ...PLANS.restore, ...dry }, { report: { name: first.name, replaced_level: 'acme-then-replaced' }, ...done }, ASKS),
  })
  it('shows what it would put back, asks, and says where the level as it was is kept', async () => {
    const page = await open(AT, restoring())
    await page.click(page.the('table.backups button', 'Restore'))
    await later(500)
    expect(asked(page, 'backup.restore').map(({ params }) => params)).toEqual([{ name: first.name, dry_run: true }])
    expect(page.the('.plan', '').textContent).toMatch(/It would put back.*\d+ catalogs.*It leaves.*the level as it is now: it is kept/)
    await typeSecrets(page, PASSPHRASE) // the backup it is about can't be changed: it has no field
    await page.press('Ctrl+Enter')
    await later(700)
    expect(page.the('.confirm', '').textContent).toContain(ASKS[0])
    expect(page.the('.confirm', '').textContent).toContain(first.name)
    expect(page.shown).not.toContain(PASSPHRASE)
    await page.press('Enter')
    await later(1000)
    expect(asked(page, 'backup.restore').at(-1)).toMatchObject({ params: { name: first.name, passphrase: PASSPHRASE }, confirmed: ASKS })
    expect(notice(page)).toMatch(/Restored acme from personal-2026-12-22T1400 \(backup\.restore\)\. As it was, it is kept as acme-then-replaced/)
    expect(page.of('/storage/scopes').length).toBeGreaterThan(1) // what there is now shows
  })
  it('says first what one that is not whole lacks, and asks whether to restore it all the same', async () => {
    const lacks = { code: 'BACKUP_LEFT_OUT', message: '1 file(s) or folder(s) do not come back: raw/link', hint: null }
    const page = await open(AT, { ...restoring({ warnings: [lacks] }), ...listed([{ ...first, whole: false, left_out: 1 }]) })
    await page.click(page.the('table.backups button', 'Restore'))
    await later(500)
    expect(page.the('.plan', '').textContent).toContain(lacks.message)
    const box = page.the('.form-box .param', '--incomplete').querySelector<HTMLInputElement>('input') as HTMLInputElement // it shows, not only under Options
    expect(box.checked).toBe(false)
    await page.click(box)
    await typeSecrets(page, PASSPHRASE)
    await page.press('Ctrl+Enter')
    await later(700)
    await page.press('Enter')
    await later(1000)
    expect(asked(page, 'backup.restore').at(-1)?.params).toEqual({ name: first.name, passphrase: PASSPHRASE, incomplete: true })
  })
  it('does not ask that of a whole one', async () => {
    const page = await open(AT, restoring())
    await page.click(page.the('table.backups button', 'Restore'))
    await later(500)
    expect(page.the('.form-box', '').textContent).toContain('Options (1)')
    expect(page.the('.form-box', '').textContent).not.toContain('--incomplete')
  })
  describe('without its passphrase', () => {
    const HOLDS = { ...(PLANS.restore.report as { holds: object }).holds, secrets: ['crm', 'erp', 'mail'], needs_secret: ['old'] }
    const LEFT = {
      ...PLANS.restore_without,
      report: { ...PLANS.restore_without.report, holds: HOLDS, secrets_here: ['erp'], without_secret: ['crm', 'mail'], secrets_untold: ['web'] },
      warnings: [{ code: 'NEEDS_SECRET', message: '2 profile(s) would be left without the secret they need: crm, mail', hint: 'toft vault edit crm --secret -' }],
    }
    const HELD = { ...PLANS.restore, report: { ...PLANS.restore.report, holds: HOLDS } }
    const RESTORE = `${LEVEL}/commands/backup.restore/start`
    /** A dry run says what this one asks for, once `answered` says so. */
    const answers = (answered: (without: boolean) => boolean = () => true): Answers => {
      const own = restoring() as Answers
      return {
        ...own,
        [`POST ${RESTORE}`]: (request) => {
          const { dry_run: dry, without_secrets: without } = (request.body as { params: Record<string, unknown> }).params
          if (dry) return { problems: [], asks: [], started: without ? 'dry-without' : 'dry-with' }
          return (own[`POST ${RESTORE}`] as (request: unknown) => object)(request)
        },
        [`${LEVEL}/started/dry-with`]: () => (answered(false) ? HELD : { ...HELD, ended: false }),
        [`${LEVEL}/started/dry-without`]: () => (answered(true) ? LEFT : { ...LEFT, ended: false }),
      }
    }
    const tick = (page: ShownPage) => page.the('.form-box input[type=checkbox]', '') as HTMLInputElement
    const plan = (page: ShownPage) => page.the('.plan', '').textContent
    const hidden = (page: ShownPage) => page.all<HTMLInputElement>('.form-box input').filter(({ type }) => type !== 'checkbox')

    it('puts the passphrase away for a tick, says who needs their secret again, and restores', async () => {
      const page = await open(AT, answers())
      await page.click(page.the('table.backups button', 'Restore'))
      await later(500)
      expect(plan(page)).toMatch(/It would put back.*the secret of each profile: crm, erp, mail/)
      expect(plan(page)).toContain('whose secret was gone when it was made: old')
      const calls = asked(page, 'backup.restore').length
      await typeSecrets(page, 'half remembered')
      await later(500)
      expect(asked(page, 'backup.restore')).toHaveLength(calls) // no look is made with what is typed
      await page.click(tick(page))
      await later(500)
      expect(hidden(page)).toHaveLength(0)
      expect(plan(page)).toMatch(/It would put back.*no secret: no password or key.*It leaves.*this computer has: erp.*need their secret set again: crm, mail/)
      expect(plan(page)).toContain('whose secret the OS keyring tells nothing of: web')
      expect(plan(page)).not.toContain('Seeing what it would do')
      expect(plan(page)).not.toMatch(/the secret of each profile|when it was made/)
      expect(plan(page)).toMatch(/NEEDS_SECRET.*toft vault edit crm --secret -/)
      expect(asked(page, 'backup.restore').at(-1)?.params).toEqual({ name: first.name, without_secrets: true, dry_run: true })
      await page.press('Ctrl+Enter')
      await later(700)
      await page.press('Enter')
      await later(1000)
      expect(asked(page, 'backup.restore').at(-1)?.params).toEqual({ name: first.name, without_secrets: true })
      expect(notice(page)).toContain('Restored acme from')
    })
    it('says over the form what a tick that was left does, once the form has it again', async () => {
      const page = await open(AT, answers())
      const restore = async () => {
        await page.click(page.the('table.backups button', 'Restore'))
        await later(1000)
      }
      await restore()
      await page.click(tick(page))
      await page.press('Escape')
      await restore()
      expect([tick(page).checked, plan(page)]).toEqual([true, expect.stringContaining('no secret: no password or key')])
    })
    it('tells the page above the form nothing of what is hidden', () => {
      const told: unknown[] = []
      const at = document.createElement('div')
      const form = createApp(RunForm, { level: 'acme', form: formOf('backup.restore'), at: ['commands', 'backup.restore', 'start'], filled: { name: first.name }, shown: ['without_secrets'], onTyped: (now: unknown) => told.push(now) })
      form.mount(at)
      const field = at.querySelector('input[type=password]') as HTMLInputElement
      field.value = 'half remembered'
      field.dispatchEvent(new Event('input', { bubbles: true }))
      form.unmount()
      expect(told).toEqual([{ name: first.name }])
    })
    it('has the empty field again when the tick is taken away, and says what comes back then', async () => {
      const page = await open(AT, answers())
      await page.click(page.the('table.backups button', 'Restore'))
      await later(500)
      await typeSecrets(page, 'half remembered')
      await page.click(tick(page))
      await later(500)
      await page.click(tick(page))
      await later(500)
      expect(hidden(page).map(({ value }) => value)).toEqual([''])
      expect(plan(page)).toContain('the secret of each profile: crm, erp, mail')
    })
    it('asks for no passphrase twice that a tick put away', async () => {
      const form = formOf('backup.restore')
      const twice = { ...form, fields: form.fields.map((field) => (field.name === 'passphrase' ? { ...field, confirm: true } : field)) }
      const page = await open(AT, { ...answers(), [`${LEVEL}/commands/backup.restore`]: twice })
      await page.click(page.the('table.backups button', 'Restore'))
      await later(500)
      await typeSecrets(page, 'half remembered', 'half')
      await page.click(tick(page))
      await later(500)
      await page.press('Ctrl+Enter')
      await later(700)
      expect(page.text).not.toContain('the two are not the same')
      expect(asked(page, 'backup.restore').at(-1)?.params).toEqual({ name: first.name, without_secrets: true })
    })
    it('says why a later look failed, and nothing of it once the next one is there', async () => {
      const held = { code: 'BACKUP_IN_USE', message: 'a program holds it', hint: 'Close it.' }
      const page = await open(AT, { ...answers(), [`${LEVEL}/started/dry-without`]: { ...LEFT, status: 'failed', report: null, warnings: [], errors: [held] } })
      await page.click(page.the('table.backups button', 'Restore'))
      await later(500)
      await page.click(tick(page))
      await later(500)
      expect(plan(page)).toContain('a program holds it')
      expect(plan(page)).not.toContain('It would put back')
      await page.click(tick(page))
      await later(500)
      expect(plan(page)).toContain('It would put back')
      expect(plan(page)).not.toContain('a program holds it')
    })
    it('shows the plan of what is ticked now, though an earlier one is answered last', async () => {
      let slow = false
      const page = await open(AT, answers((without) => !without || !slow))
      await page.click(page.the('table.backups button', 'Restore'))
      await later(500)
      slow = true
      await page.click(tick(page))
      await later(300)
      expect(page.the('.plan', '').getAttribute('aria-busy')).toBe('true')
      expect(plan(page)).toContain('Seeing what it would do now')
      expect(tick(page).checked).toBe(true) // the form stays where it is meanwhile
      await page.click(tick(page))
      await later(500)
      slow = false
      await later(3000)
      expect(plan(page)).toContain('the secret of each profile: crm, erp, mail')
      expect(plan(page)).not.toContain('need their secret set again')
    })
    it('offers no tick for a level that was set aside without its secrets, and its row says so', async () => {
      const aside = { ...first, name: 'acme-then-replaced', replaced: true, secrets: 0, needs_passphrase: false }
      const page = await open(AT, { ...answers(), ...listed([aside]) })
      expect(page.the('table.backups tbody tr', '').textContent).toContain('no secrets, so no passphrase')
      await page.click(page.the('table.backups button', 'Restore'))
      await later(500)
      expect(page.all('.form-box input[type=checkbox]')).toHaveLength(0)
    })
    it('is the only way for one that lost its secrets alone', async () => {
      const page = await open(AT, { ...answers(), ...listed([{ ...first, whole: false, gone: 'secrets.tftvault' }]) })
      expect(page.the('table.backups .pill', '').getAttribute('title')).toBe(
        'Gone from its folder: secrets.tftvault. It can only be restored without the logins’ passwords and keys.')
      await page.click(page.the('table.backups button', 'Restore'))
      await later(500)
      expect(asked(page, 'backup.restore').map(({ params }) => params)).toEqual([{ name: first.name, without_secrets: true, dry_run: true }])
      expect(plan(page)).toContain('need their secret set again: crm, mail')
      expect(hidden(page)).toHaveLength(0)
      await page.press('Ctrl+Enter')
      await later(700)
      await page.press('Enter')
      await later(1000)
      expect(asked(page, 'backup.restore').at(-1)?.params).toEqual({ name: first.name, without_secrets: true })
    })
    it('says so on the page before anything is pressed', async () => {
      const page = await open(AT, listed())
      expect(page.text).toContain('without it a restore brings back everything but the logins’ passwords and keys')
      expect(page.text).not.toMatch(/can’t be restored/)
    })
  })
  it('counts the promote words a backup has, and says when some go, before it and after', async () => {
    const [report, taken] = [PLANS.restore.report as { holds: object }, { code: 'PROMOTE_WORDS_TAKEN_OFF', message: '2 word(s) go', hint: 'toft tenant undo-settings acme RUN' }]
    const held = { ...report, holds: { ...report.holds, settings: { promote_words: 3 } } }
    const page = await open(AT, restoring({ report: held, warnings: [taken] }, { warnings: [taken, { code: 'OTHER', message: 'more', hint: null }] }))
    await page.click(page.the('table.backups button', 'Restore'))
    await later(500)
    expect(page.the('.plan', '').textContent).toMatch(/It would put back.*3 promote words.*It leaves.*2 word\(s\) go/)
    await typeSecrets(page, PASSPHRASE)
    await page.press('Ctrl+Enter')
    await later(700)
    await page.press('Enter')
    await later(1000)
    expect(page.text).toMatch(/2 word\(s\) go \(and 1 more: its run has them all\).*toft tenant undo-settings acme RUN/)
  })
  it('says how far it is while it runs, also to a reader who left and came back', async () => {
    let now: Partial<Started> = { ended: false, progress: null }
    const page = await open(AT, { ...restoring(), [`${LEVEL}/started/backup.restore`]: () => ({ operation: 'backup.restore', run_id: null, warnings: [], ...now }) })
    await page.click(page.the('table.backups button', 'Restore'))
    await later(500)
    await typeSecrets(page, PASSPHRASE)
    await page.press('Ctrl+Enter')
    await later(700)
    await page.press('Enter')
    expect(page.the('.note', '').textContent).toMatch(/Restoring acme….*The pages of acme wait/)
    now = { ended: false, progress: { done: 1024, total: 4096 } }
    await page.click(page.the('.tabs a', 'Usage'))
    await later(5000)
    await page.click(page.the('.tabs a', 'Backups'))
    expect(page.the('.note', '').textContent).toContain('Restoring acme: 1.0 KiB of 4.0 KiB (25%)')
    expect(page.button('Back up now').getAttribute('aria-disabled')).toBe('true')
    now = { ended: true, status: 'success', report: { name: 'x', replaced_level: 'y' }, errors: [] }
    await later(6000)
    expect(page.all('.note')).toHaveLength(0)
    expect(notice(page)).toContain('Restored acme from x')
  })
  it('leaves nothing of what its level could not answer meanwhile', async () => {
    let now: Partial<Started> = { ended: false }
    let held = false
    const unless = (answer: object) => () => (held ? refused(503, 'LEVEL_BUSY', 'backup.restore has this level to itself', 'Wait.') : answer)
    const page = await open(AT, {
      ...restoring(),
      [`${LEVEL}/storage/scopes`]: unless({ scopes: [], personal: [], trash: { entries: 0, bytes: 0, oldest: null }, left: 0 }),
      [`${LEVEL}/storage/doctor`]: unless({ look: null }),
      [`${LEVEL}/storage/backups`]: unless({ ...LISTED, backups: [first] }),
      [`${LEVEL}/started/backup.restore`]: () => ({ operation: 'backup.restore', run_id: null, warnings: [], ...now }),
    })
    await page.click(page.the('table.backups button', 'Restore'))
    await later(500)
    await typeSecrets(page, PASSPHRASE)
    await page.press('Ctrl+Enter')
    await later(700)
    held = true
    await page.press('Enter')
    await later(16_000)
    expect(page.of('/storage/scopes').length).toBeGreaterThan(1) // asked meanwhile, and not answered
    expect(page.all('[role=alert]')).toHaveLength(0) // its own restore is what it waits for: no error
    expect(page.all('.not-answered')).toHaveLength(0) // nor anything to ask again
    expect(page.all('.note').map((note) => note.textContent)).toEqual([expect.stringMatching(/Restoring acme….*The pages of acme wait/)])
    await page.click(page.the('.tabs a', 'Usage'))
    await later(16_000)
    expect(page.all('[role=alert]')).toHaveLength(0)
    expect(page.all('.note').map((note) => note.textContent)).toEqual([expect.stringMatching(/Restoring acme….*The pages of acme wait/)])
    await page.click(page.the('.tabs a', 'Backups'))
    held = false
    now = { ended: true, status: 'success', report: { name: 'x', replaced_level: 'y' }, errors: [] }
    for (let tries = 0; tries < 60 && !page.shown.includes('Restored acme'); tries += 1) await later(100)
    await later(500)
    expect(page.shown).toContain('Restored acme')
    expect(page.all('[role=alert]').map((said) => said.textContent)).toEqual([])
  })
  it('asks again at once for what a page of its level shows, as it ends', async () => {
    let now: Partial<Started> = { ended: false }
    let held = false
    const TASK = `${LEVEL}/tasks/T`
    const page = await open(AT, {
      ...restoring(),
      [TASK]: () => (held ? refused(503, 'LEVEL_BUSY', 'backup.restore has this level to itself', 'Wait.') : refused(404, 'TASK_NOT_FOUND', 'no such task', 'Look at the list.')),
      [`${LEVEL}/started/backup.restore`]: () => ({ operation: 'backup.restore', run_id: null, warnings: [], ...now }),
    })
    await page.click(page.the('table.backups button', 'Restore'))
    await later(500)
    await typeSecrets(page, PASSPHRASE)
    await page.press('Ctrl+Enter')
    await later(700)
    held = true
    await page.press('Enter')
    await goTo('/l/acme/tasks/T')
    await later(500)
    expect(page.text).not.toContain('This task is not here any more')
    held = false
    now = { ended: true, status: 'success', report: { name: 'x', replaced_level: 'y' }, errors: [] }
    for (let tries = 0; tries < 60 && !page.shown.includes('Restored acme'); tries += 1) await later(100)
    await later(200)
    expect(page.text).toContain('This task is not here any more') // and not 15 s later
  })
  it('asks again as it ends for what a page asks but once', async () => {
    let now: Partial<Started> = { ended: false }
    let held = false
    const page = await open(AT, {
      ...restoring(),
      [`${LEVEL}/documents`]: () => (held ? refused(503, 'LEVEL_BUSY', 'backup.restore has this level to itself', 'Wait.') : { documents: [], total: 0 }),
      [`${LEVEL}/started/backup.restore`]: () => ({ operation: 'backup.restore', run_id: null, warnings: [], ...now }),
    })
    await page.click(page.the('table.backups button', 'Restore'))
    await later(500)
    await typeSecrets(page, PASSPHRASE)
    await page.press('Ctrl+Enter')
    await later(700)
    held = true
    await page.press('Enter')
    await goTo('/l/acme/documents')
    await later(500)
    expect(page.of('/acme/documents')).toHaveLength(1) // refused, and nothing asks it again by the clock
    held = false
    now = { ended: true, status: 'success', report: { name: 'x', replaced_level: 'y' }, errors: [] }
    for (let tries = 0; tries < 60 && !page.shown.includes('Restored acme'); tries += 1) await later(100)
    await later(200)
    expect(page.of('/acme/documents')).toHaveLength(2)
  })
  it('says so when a level it does not restore is busy', async () => {
    const page = await open(AT, { ...listed(), [`${LEVEL}/storage/backups`]: () => refused(503, 'LEVEL_BUSY', 'another call still runs', 'Wait.') })
    await later(500)
    expect(page.all('[role=alert]').map((said) => said.textContent).join()).toContain('LEVEL_BUSY')
  })
  it('shows who is in its way, and a passphrase that is wrong', async () => {
    const issue = { code: 'LEVEL_IN_USE', message: 'job 01X runs', hint: 'Wait for it.' }
    const wrong = { status: 'failed', report: {}, errors: [{ code: 'EXPORT_NOT_DECRYPTED', message: 'the passphrase is not the one', hint: 'Type it again.', field: null }] }
    const page = await open(AT, restoring({ warnings: [issue] }, wrong))
    await page.click(page.the('table.backups button', 'Restore'))
    await later(500)
    expect(page.the('.plan', '').textContent).toMatch(/LEVEL_IN_USE.*job 01X runs.*Wait for it\./)
    await typeSecrets(page, 'nope')
    await page.press('Ctrl+Enter')
    await later(700)
    await page.press('Enter')
    await later(1000)
    expect(notice(page)).toMatch(/backup\.restore failed: the passphrase is not the one.*Type it again\./)
  })
})

describe('pruning', () => {
  it('lists what goes and what stays, and asks', async () => {
    const report = { ...PLANS.prune.report, deleted: 1, backups: [{ ...first, name: 'acme-old' }] }
    const page = await open(AT, { ...listed(), ...call('backup.prune', { report }, { report }, ['They can’t be brought back.']) })
    await page.click(page.button('Prune…'))
    await later(500)
    expect(page.the('.plan', '').textContent).toMatch(/It deletes.*acme-old · 256\.0 KiB.*It keeps \(keep_last = 10\).*the newest 1/)
    await page.press('Ctrl+Enter')
    await later(700)
    await page.press('Enter')
    await later(1000)
    expect(notice(page)).toContain('Pruned 1 backup (backup.prune). Deleted backups can’t be restored.')
  })
  it('offers nothing to run when there is nothing to delete', async () => {
    const page = await open(AT, { ...listed(), ...call('backup.prune', PLANS.prune) })
    await page.click(page.button('Prune…'))
    await later(500)
    expect(page.the('.plan', '').textContent).toMatch(/It deletesnothing/)
    expect(page.all('.form-box .run-form')).toHaveLength(0)
  })
})

describe('what is heard of a call that is watched over', () => {
  const now = (ended: boolean) => ({ operation: 'backup.restore', ended, run_id: null, warnings: [] })
  it('is of that call alone, and nothing once it ended', () => {
    underWay.set('acme', { what: 'backup.restore', id: 'S2', now: now(false) })
    heard('acme', 'S1', now(true)) // an earlier one's, late
    expect(watched('acme', 'S2')).toEqual(now(false))
    expect(watched('acme', 'S1')).toBeUndefined()
    heard('acme', 'S2', now(true))
    heard('acme', 'S2', now(false)) // asked before its end, and answered after it
    expect(underWay.size).toBe(0)
  })
})
