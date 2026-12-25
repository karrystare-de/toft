// Undo for an hour: which change a press takes back, what it says, and what keeps one from going.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Failure } from '../src/api'
import { changed, hide, tell } from '../src/notices'
import { changedSince } from '../src/undos'
import { type Answers, type Asked, close, later, open, refused, settled, type ShownPage } from './page'

afterEach(close)
const ACME = '/api/levels/acme'
const text = (page: ShownPage) => page.all('.notice').map((one) => one.textContent?.replace(/\s+/g, ' ').trim()).join()
/** Make a change that is said as `what`; what was taken back, in order, is in `back`. */
const back: string[] = []
const make = (what: string, level: string | null = 'acme') => changed(what, { level, back: async () => void back.push(what) })
const shown = (answers: Answers = {}, address = '/l/acme/runs') => {
  back.length = 0
  return open(address, answers)
}
const made = (run_id: string, operation: string, about: string | null, at: string) => ({ run_id, operation, about, at })

describe('Ctrl+Z and Alt+Z', () => {
  it('take back the newest change, say which, and then the one before it', async () => {
    const page = await shown()
    make('Moved to raw.')
    make('Renamed it.')
    await later(10_000)
    expect(text(page)).toBe('') // its notice is long gone
    await page.press('Ctrl+Z')
    expect(back).toEqual(['Renamed it.'])
    expect(text(page)).toContain('Undone: Renamed it.')
    await page.press('Alt+Z')
    expect(back).toEqual(['Renamed it.', 'Moved to raw.'])
    await page.press('Ctrl+Z')
    expect(back).toHaveLength(2)
    expect(text(page)).toContain('Nothing to undo')
  })
  it('go no further back than ten changes, nor than an hour', async () => {
    const page = await shown()
    for (let nth = 1; nth <= 12; nth += 1) make(`Change ${nth}.`)
    for (let press = 0; press < 11; press += 1) await page.press('Ctrl+Z')
    expect(back).toEqual([12, 11, 10, 9, 8, 7, 6, 5, 4, 3].map((nth) => `Change ${nth}.`))
    make('Another.')
    await later(7000) // its notice goes
    vi.setSystemTime(Date.now() + 3_600_000)
    await page.press('Ctrl+Z')
    expect(back).toHaveLength(10)
  })
  it('take two back for two quick presses, one after the other', async () => {
    const page = await shown()
    make('One.')
    let over: () => void = () => {}
    changed('Two.', { level: 'acme', back: () => new Promise<void>((done) => { over = () => { back.push('Two.'); done() } }) })
    await page.press('Ctrl+Z')
    await page.press('Ctrl+Z')
    expect(back).toEqual([])
    over()
    await settled()
    expect(back).toEqual(['Two.', 'One.'])
  })
  it('say why a change is not taken back that something later changed, and go on to the one before', async () => {
    const page = await shown()
    make('One.')
    changed('Two.', { level: 'acme', back: () => Promise.reject(changedSince('its title was changed again')) })
    await page.press('Ctrl+Z')
    expect(text(page)).toMatch(/Not undone: Two\. It can't be undone any more: its title was changed again.*Ctrl\+Z again takes back the change before it/)
    await later(20_000)
    expect(text(page)).toContain('Not undone') // until it is read
    await page.press('Ctrl+Z')
    expect(back).toEqual(['One.'])
  })
  it('try the same change again when the console did not answer', async () => {
    let up = false
    const page = await shown()
    make('One.')
    const busy = new Failure({ code: 'LEVEL_BUSY', message: 'something else writes in acme', hint: 'Wait.' })
    changed('Two.', { level: 'acme', back: () => (up ? Promise.resolve(back.push('Two.')) : Promise.reject(busy)) })
    page.answers[`${ACME}/changes`] = () => refused(503, 'LEVEL_BUSY', 'something else writes in acme', 'Wait.')
    await page.press('Ctrl+Z')
    expect(text(page)).toContain('Not undone: Two.')
    expect(text(page)).not.toContain('the change before it')
    up = true
    await page.press('Ctrl+Z')
    expect(back).toEqual(['Two.'])
  })
  it('do nothing in a text field, whose own undo it is; elsewhere in a form they do', async () => {
    const page = await shown({}, '/l/acme/artifacts')
    make('One.')
    await later(10_000)
    const field = page.all<HTMLInputElement>('input[type=search], input:not([type])')[0] as HTMLInputElement
    field.focus()
    for (const keys of ['Ctrl+Z', 'Alt+Z']) await page.press(keys)
    expect([back, text(page)]).toEqual([[], ''])
    field.blur()
    await page.press('Ctrl+Z')
    expect(back).toEqual(['One.'])
  })
  it('take back what the notice shows with Alt+Z in a field too, as its button does', async () => {
    const page = await shown({}, '/l/acme/artifacts')
    make('One.')
    await settled()
    const field = page.all<HTMLInputElement>('input[type=search], input:not([type])')[0] as HTMLInputElement
    field.focus()
    await page.press('Ctrl+Z')
    expect(back).toEqual([])
    expect(page.button('Undo').textContent).toContain('CtrlZ') // Alt+Z switches a Vietnamese keyboard
    await page.press('Alt+Z')
    expect(back).toEqual(['One.'])
  })
  it('take back what another tab changed here, or this one before it was loaded again', async () => {
    let of: string[] = []
    const undo = ({ path }: Asked) => { of.push(path.split('/').at(-2) ?? ''); return {} }
    const page = await shown({
      [`${ACME}/changes`]: { changes: [
        made('R8', 'docs.set_stage', 'Orders <b>design', '2026-12-22T14:58:00Z'),
        made('R7', 'work.update', null, '2026-12-22T14:57:00Z'),
      ] },
      [`POST ${ACME}/changes/R8/undo`]: undo, [`POST ${ACME}/changes/R7/undo`]: undo,
    })
    make('One.')
    await page.press('Ctrl+Z')
    expect([back, of]).toEqual([['One.'], []])
    await page.press('Ctrl+Z')
    expect(of).toEqual(['R8'])
    expect(text(page)).toMatch(/Undone: docs\.set_stage of Orders <b>design, at \d\d:58/)
    await page.press('Ctrl+Z')
    expect(of).toEqual(['R8', 'R7'])
    of = []
    await page.press('Ctrl+Z')
    expect(of).toEqual([])
    expect(text(page)).toContain('Nothing to undo')
  })
  it('go past a change that was taken back in another tab, or on the page of its run', async () => {
    const page = await shown({ [`${ACME}/changes`]: { changes: [made('R7', 'work.update', null, '2026-12-22T14:57:00Z')] } })
    const by = (run: string) => changed(run, { level: 'acme', run, back: async () => void back.push(run) })
    for (const run of ['R7', 'R8']) by(run)
    await later(7000) // the notice of R8 is gone: its button would undo that one
    let asked: (() => void) | undefined
    const answer = page.answers[`${ACME}/changes`]
    page.answers[`${ACME}/changes`] = () => new Promise((done) => { asked = () => done(answer) })
    await page.press('Ctrl+Z')
    by('R9') // made while the console was asked, so it can't say it
    asked?.()
    await settled()
    expect(back).toEqual(['R9'])
    page.answers[`${ACME}/changes`] = answer ?? {}
    await page.press('Ctrl+Z')
    expect(back).toEqual(['R9', 'R7']) // R8 is over
  })
  it('name the level of a change that was made in another one, and undo it there', async () => {
    const page = await shown({}, '/l/borealis/runs')
    make('Moved to raw.')
    await page.press('Ctrl+Z')
    expect(back).toEqual(['Moved to raw.'])
    expect(text(page)).toContain('Undone in acme: Moved to raw.')
  })
  it('ask the page what there is now, once a change of another tab is taken back', async () => {
    const page = await shown({
      [`${ACME}/changes`]: { changes: [made('R8', 'artifacts.tag', 'sales', '2026-12-22T14:58:00Z')] },
      [`POST ${ACME}/changes/R8/undo`]: {},
    })
    const before = page.of('/acme/runs').length
    await page.press('Ctrl+Z')
    expect(page.of('/acme/runs').length).toBe(before + 1)
  })
  it('wait until a question over the page is answered', async () => {
    const page = await shown()
    make('One.')
    await page.press('Ctrl+K')
    await page.press('Ctrl+Z', document.body)
    expect(back).toEqual([])
  })
})

describe('a notice', () => {
  const over = (page: ShownPage, what: 'mouseenter' | 'mouseleave') => page.the('.notice', '').dispatchEvent(new Event(what))
  it('stays while the mouse is on it, and goes when that has left', async () => {
    const page = await shown()
    tell('Copied')
    await later(5000)
    over(page, 'mouseenter')
    await later(60_000)
    expect(text(page)).toContain('Copied')
    over(page, 'mouseleave')
    await later(5000)
    expect(text(page)).toContain('Copied')
    await later(1500)
    expect(text(page)).toBe('')
  })
  it('stays while the focus is on it, whatever the mouse does', async () => {
    const page = await shown()
    tell('Copied')
    await settled()
    page.button('Hide').focus()
    over(page, 'mouseenter')
    over(page, 'mouseleave')
    await later(60_000)
    expect(text(page)).toContain('Copied')
    page.link('Tasks').focus()
    await later(6500)
    expect(text(page)).toBe('')
  })
  it('that takes the place of one the mouse was on goes in its time', async () => {
    const page = await shown()
    tell('Copied')
    await settled()
    over(page, 'mouseenter')
    hide() // it is gone from under the mouse, which leaves nothing
    await settled()
    tell('Again')
    await later(6500)
    expect(text(page)).toBe('')
  })
  it('waits while nobody sees the page', async () => {
    const page = await shown()
    const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(true)
    tell('Copied')
    await later(60_000)
    expect(text(page)).toContain('Copied')
    hidden.mockReturnValue(false)
    document.dispatchEvent(new Event('visibilitychange'))
    await later(5000)
    expect(text(page)).toContain('Copied')
    await later(1500)
    expect(text(page)).toBe('')
  })
  it('is read out once, by a place that was there before it, without its buttons', async () => {
    const page = await shown()
    const [polite, urgent] = ['polite', 'assertive'].map((how) => page.all(`[aria-live=${how}].hidden`)) as [HTMLElement[], HTMLElement[]]
    expect([polite.length, urgent.length]).toEqual([1, 1])
    make('Renamed it.')
    await settled()
    expect([polite[0]?.textContent, urgent[0]?.textContent]).toEqual(['Renamed it. Ctrl+Z takes it back.', ''])
    expect(page.all('.notice[role=status], .notice[role=alert]')).toEqual([])
    const first = polite[0]?.firstElementChild
    make('Renamed it.') // the same words are said again
    await settled()
    expect(polite[0]?.firstElementChild).not.toBe(first)
  })
  it('gives way to the field that is typed in', async () => {
    const page = await shown({}, '/l/acme/artifacts')
    const field = page.all<HTMLInputElement>('input[type=search], input:not([type])')[0] as HTMLInputElement
    const at = (top: number) => ({ top, bottom: top + 30, left: 0, right: 500 }) as DOMRect
    field.getBoundingClientRect = () => at(700)
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      return this.matches('.notice') ? at(this.parentElement?.classList.contains('up') ? 60 : 690) : at(-900)
    })
    field.focus()
    tell('Copied')
    await settled()
    expect(page.the('.notice-place', '').classList.contains('up')).toBe(true)
    hide()
    field.blur()
    tell('Copied')
    await settled()
    expect(page.the('.notice-place', '').classList.contains('up')).toBe(false)
  })
})
