// Undo for an hour: which change a press takes back, what it says, and what keeps one from going.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { effectScope, shallowRef } from 'vue'
import { Failure, post } from '../src/api'
import { openEditor } from '../src/editor/editor'
import { useFoot } from '../src/foot'
import { attempt, awayFrom, changed, hide, nextAct, tell, tellNotDone } from '../src/notices'
import { undoRun } from '../src/undoing'
import { changedSince, inPage, type Listed, takenBack } from '../src/undos'
import { type Answers, type Asked, callOf, callsTold, close, later, open, refused, settled, type ShownPage } from './page'

afterEach(close)
const text = (page: ShownPage) => page.all('.notice').map((one) => one.textContent?.replace(/\s+/g, ' ').trim()).join()

/** The console, with the changes that it lists of each level, the newest first; `back` has the runs
 * that were taken back, in order. */
const world = { of: {} as Record<string, Listed[]>, back: [] as string[], made: 0, says: {} as object }
let page: ShownPage
async function shown(answers: Answers = {}, address = '/l/acme/runs'): Promise<ShownPage> {
  Object.assign(world, { of: { acme: [], borealis: [] }, back: [], made: 0 })
  const lists = Object.fromEntries(['acme', 'borealis'].map((level) => [`/api/levels/${level}/changes`, () => ({ changes: world.of[level] })]))
  return (page = await open(address, { ...lists, ...answers }))
}
const UNDONE = () => ({ undone_before: true, warnings: [] })
interface More { level?: string; operation?: string; about?: string | null; others?: number; undoable?: boolean }
/** Something is changed in a level, by any page: the console lists it, and takes it back. */
function change({ level = 'acme', operation = 'artifacts.tag', about = 'sales', others = 0, undoable = true }: More = {}): Listed {
  const run = `R${(world.made += 1)}`
  const one = { run_id: run, operation, about, others, undoable, at: new Date(Date.now() + world.made).toISOString() }
  world.of[level] = [one, ...(world.of[level] ?? [])]
  page.answers[`POST /api/levels/${level}/changes/${run}/undo`] = ({ body }: Asked) => {
    const all = [run, ...(body as { with?: string[] }).with ?? []]
    if (all.every((one) => world.back.join(' ').split(' ').includes(one))) return UNDONE()
    world.back.push(all.join(' '))
    world.of[level] = (world.of[level] ?? []).filter(({ run_id }) => !all.includes(run_id))
    return world.says
  }
  return one
}
/** This page changes something, and says it as `what`. */
function make(what: string, more: More = {}, then?: () => void): Listed {
  const one = change(more)
  changed(what, takenBack('acme', { runs_made: [{ ...one, level: more.level ?? 'acme' }] }, then))
  return one
}
const refuse = (one: Listed, code: string, message: string, over = false) => {
  const its = `POST /api/levels/acme/changes/${one.run_id}/undo`
  const before = page.answers[its] ?? {}
  page.answers[its] = refused(409, code, message, 'Look at it.', { over })
  return () => { page.answers[its] = before }
}
/** Its answer comes when that is called. */
function slowly(name: string): () => Promise<void> {
  const answer = page.answers[name] ?? {}
  let give: () => void = () => undefined
  page.answers[name] = (asked: Asked) => new Promise((done) => {
    give = () => done(typeof answer === 'function' ? answer(asked) : answer)
  })
  return async () => { give(); await settled() }
}
const goTo = async (address: string) => {
  window.history.pushState(null, '', address)
  window.dispatchEvent(new PopStateEvent('popstate'))
  await later(500)
}
/** The notice of the change goes: its button and Ctrl+Z beside it would take that one back. */
const gone = () => later(7000)

describe('Ctrl+Z and Alt+Z', () => {
  it('take back the newest change, say which, and then the one before it', async () => {
    await shown()
    make('Moved to raw.')
    make('Renamed it.')
    await later(10_000)
    expect(text(page)).toBe('') // its notice is long gone
    await page.press('Ctrl+Z')
    expect(world.back).toEqual(['R2'])
    expect(text(page)).toContain('Undone: Renamed it.')
    await page.press('Alt+Z')
    expect(world.back).toEqual(['R2', 'R1'])
    await page.press('Ctrl+Z')
    expect(world.back).toHaveLength(2)
    expect(text(page)).toContain('Nothing to undo in acme')
  })
  it('go no further back than ten changes, nor than an hour', async () => {
    await shown()
    for (let nth = 1; nth <= 12; nth += 1) make(`Change ${nth}.`)
    for (let press = 0; press < 11; press += 1) await page.press('Ctrl+Z')
    expect(world.back).toEqual([12, 11, 10, 9, 8, 7, 6, 5, 4, 3].map((nth) => `R${nth}`))
  })
  it('forget a change of the page after an hour', async () => {
    await shown()
    const back = vi.fn(async () => undefined)
    changed('Left it out.', inPage('acme', 'something in the page was changed', back))
    await gone()
    vi.setSystemTime(Date.now() + 3_600_000)
    await page.press('Ctrl+Z')
    expect(back).not.toHaveBeenCalled()
    expect(text(page)).toContain('Nothing to undo')
  })
  it('take back the runs of one act together, the last one first', async () => {
    await shown()
    const runs = [change(), change()].map((one) => ({ ...one, level: 'acme' }))
    changed('Made a design, and linked it.', takenBack('acme', { runs_made: runs }))
    await page.press('Ctrl+Z')
    expect(world.back).toEqual(['R2 R1'])
  })
  it('say of many how many are as they were, and how many are gone for good', async () => {
    await shown()
    for (const [more, words] of [
      [{ artifacts: 6, gone: 0 }, '6 artifacts are as they were.'], [{ artifacts: 1, gone: 2 }, '1 artifact is as it was. 2 were removed for good since.'],
      [{ documents: 5, gone: 1 }, '5 documents are as they were. 1 was removed for good since.'],
    ] as const) {
      world.says = more
      make('Changed many.')
      await page.press('Ctrl+Z')
      expect(text(page)).toContain(`Undone: Changed many. ${words}`)
    }
    world.says = {}
  })
  it('name one of many that a page without words for it changed, and how many more', async () => {
    await shown()
    change({ operation: 'artifacts.tag_many', about: 'Note 28', others: 5 })
    await page.press('Ctrl+Z')
    expect(text(page)).toContain('Undone: artifacts.tag_many of Note 28 and 5 more')
  })
  it('take back what is about a tenant itself, in no level', async () => {
    await shown({ 'POST /api/tenants/changes/T1/undo': () => { world.back.push('T1'); return {} } }, '/global')
    changed('Archived borealis.', takenBack('acme', { runs_made: [{ run_id: 'T1', level: null, operation: 'tenant.archive', at: new Date().toISOString(), undoable: true }] }))
    await gone()
    await page.press('Ctrl+Z')
    expect(world.back).toEqual(['T1'])
    expect(text(page)).toContain('Undone: Archived borealis.')
  })
  it('do nothing in a text field, whose own undo it is; elsewhere in a form they do', async () => {
    await shown({}, '/l/acme/artifacts')
    make('One.')
    await later(10_000)
    const field = page.all<HTMLInputElement>('input[type=search], input:not([type])')[0] as HTMLInputElement
    field.focus()
    for (const keys of ['Ctrl+Z', 'Alt+Z']) await page.press(keys)
    expect([world.back, text(page)]).toEqual([[], ''])
    field.blur()
    await page.press('Ctrl+Z')
    expect(world.back).toEqual(['R1'])
  })
  it('take back what the notice shows with Alt+Z in a field too, as its button does', async () => {
    await shown({}, '/l/acme/artifacts')
    make('One.')
    await settled()
    const field = page.all<HTMLInputElement>('input[type=search], input:not([type])')[0] as HTMLInputElement
    field.focus()
    await page.press('Ctrl+Z')
    expect(world.back).toEqual([])
    const named = () => page.button('Undo').querySelector('.keys:not(.focused)')?.textContent
    expect(named()).toBeUndefined() // Ctrl+Z is the field's own, and Alt+Z switches a Vietnamese keyboard
    field.blur()
    await settled()
    expect(named()).toBe('CtrlZ')
    field.focus()
    await page.press('Alt+Z')
    expect(world.back).toEqual(['R1'])
  })
  it('wait until a question over the page is answered', async () => {
    await shown()
    make('One.')
    await page.press('Ctrl+K')
    await page.press('Ctrl+Z', document.body)
    expect(world.back).toEqual([])
  })
  it('have the page show what there is, once its own change is taken back, and once another’s is', async () => {
    await shown()
    const then = vi.fn()
    make('One.', {}, then)
    await page.press('Ctrl+Z')
    expect(then).toHaveBeenCalledTimes(1)
    change()
    await gone()
    const before = page.of('/acme/runs').length
    await page.press('Ctrl+Z')
    expect(page.of('/acme/runs').length).toBe(before + 1)
  })
})

describe('a press that is refused', () => {
  it('says why a change is not taken back that something later changed, and goes on to the one before', async () => {
    await shown()
    make('One.')
    refuse(make('Two.'), 'CHANGED_SINCE', "it can't be undone any more: its title was changed since", true)
    await page.press('Ctrl+Z')
    expect(text(page)).toMatch(/Not undone: Two\. It can't be undone any more: its title was changed since.*Ctrl\+Z again takes back the change before it/)
    await later(20_000)
    expect(text(page)).toContain('Not undone') // until it is read
    await page.press('Ctrl+Z')
    expect(world.back).toEqual(['R1'])
  })
  it('says that a change may be undone when the answer got lost, and tries it again', async () => {
    await shown()
    const one = make('One.')
    const its = `POST /api/levels/acme/changes/${one.run_id}/undo`
    const answer = page.answers[its] ?? {}
    page.answers[its] = () => { throw new TypeError('Failed to fetch') }
    await page.press('Ctrl+Z')
    expect(text(page)).toMatch(/^Maybe undone: One\. ?The connection broke before the console said what came of this\. It may be done or not: .*Ctrl\+Z again tries it once more\./)
    page.answers[its] = answer
    await page.press('Ctrl+Z')
    expect(world.back).toEqual(['R1'])
  })
  it('tries the same change again unless the console said that it is over', async () => {
    await shown()
    make('One.')
    const free = refuse(make('Two.'), 'CATALOG_BUSY', 'something else writes in work.sqlite')
    await page.press('Ctrl+Z')
    expect(text(page)).toMatch(/Not undone: Two\..*Ctrl\+Z again tries it once more\./)
    expect(text(page)).not.toContain('the change before it')
    await page.press('Ctrl+Z')
    expect(world.back).toEqual([])
    free()
    await page.press('Ctrl+Z')
    expect(world.back).toEqual(['R2'])
  })
  it('does so of a change in the page alone', async () => {
    await shown()
    make('One.')
    changed('Left it out.', inPage('acme', 'something in the page was changed', () => Promise.reject(changedSince('it is typed in again'))))
    await page.press('Ctrl+Z')
    expect(text(page)).toContain("Not undone: Left it out. It can't be undone any more: it is typed in again")
    await page.press('Ctrl+Z')
    expect(world.back).toEqual(['R1'])
  })
  it('passes a text that was thrown away while another one is typed in its place, until that one went too', async () => {
    await shown()
    make('One.')
    await later(10)
    let isTyped = true
    changed('Discarded the edit.', inPage('acme', 'something in the page was changed', async () => {
      if (isTyped) throw new Failure({ code: 'EDITED_SINCE', message: 'an edit of it that began since is not saved', hint: 'Discard that edit first, or go on with it.' })
      world.back.push('the edit')
    }))
    await page.press('Ctrl+Z')
    expect(text(page)).toMatch(/Not undone: Discarded the edit\. An edit of it that began since is not saved\..*Ctrl\+Z again takes back the change before it/)
    await page.press('Ctrl+Z')
    expect(world.back).toEqual(['R1'])
    isTyped = false
    await later(10)
    make('Saved the other edit.')
    await page.press('Ctrl+Z')
    await page.press('Ctrl+Z')
    expect(world.back).toEqual(['R1', 'R2', 'the edit'])
  })
  it('names no change before it when there is none', async () => {
    await shown()
    refuse(make('One.'), 'CHANGED_SINCE', 'its title was changed since', true)
    await page.press('Ctrl+Z')
    expect(text(page)).toContain('Not undone: One.')
    expect(text(page)).not.toContain('Ctrl+Z again')
  })
  it('changes nothing when the level can’t say what was changed last', async () => {
    await shown()
    make('One.')
    await gone()
    const list = page.answers['/api/levels/acme/changes']
    page.answers['/api/levels/acme/changes'] = refused(503, 'CATALOG_BUSY', 'something else writes in runs.sqlite', 'Try again.')
    await page.press('Ctrl+Z')
    expect(world.back).toEqual([])
    expect(text(page)).toContain("Nothing was undone: toft can't tell now what was changed last. Something else writes in runs.sqlite. Try again.")
    page.answers['/api/levels/acme/changes'] = list ?? {}
    await page.press('Ctrl+Z')
    expect(world.back).toEqual(['R1'])
  })
  it('follows an undo that takes long to its end, and says why it failed', async () => {
    await shown()
    const one = make('Made a backup.')
    let ended = false
    page.answers[`POST /api/levels/acme/changes/${one.run_id}/undo`] = { started: 'S' }
    page.answers['/api/levels/acme/started/S'] = () => (ended
      ? { ended: true, operation: 'backup.delete', run_id: 'R9', status: 'failed', report: null, warnings: [], errors: [{ code: 'FILE_BUSY', message: 'a program has it open', hint: 'Close it.' }] }
      : { ended: false, operation: 'backup.delete', run_id: 'R9', status: 'running' })
    await page.press('Ctrl+Z')
    expect(text(page)).toContain('Undoing…')
    ended = true
    page.answers['/api/calls'] = { calls: [] }
    await later(5000)
    expect(text(page)).toMatch(/Not undone: Made a backup\. A program has it open\. Close it\. Ctrl\+Z again tries it once more/)
  })
})

describe('an undo whose answer was lost', () => {
  /** The console takes it back, and no word of that arrives, after `ms`, until this is called. */
  function lose(its: string, ms = 0): () => void {
    const does = page.answers[its] ?? {}
    let isDone = false
    page.answers[its] = async (asked: Asked) => {
      if (!isDone && typeof does === 'function') does(asked)
      isDone = true // the page asks once more with the same key, which does nothing more
      if (ms) await new Promise((over) => setTimeout(over, ms))
      throw new TypeError('Failed to fetch')
    }
    return () => { page.answers[its] = does }
  }
  const undoOf = ({ run_id }: Listed, level = 'acme') => `POST /api/levels/${level}/changes/${run_id}/undo`

  it('is what the next press is about: when it was done, that press says so and does no other', async () => {
    await shown()
    make('One.')
    const found = lose(undoOf(make('Two.')))
    await page.press('Ctrl+Z')
    expect([world.back, text(page)]).toEqual([['R2'], expect.stringMatching(/^Maybe undone: Two\..*Ctrl\+Z again tries it once more\./)])
    found()
    await page.press('Ctrl+Z')
    expect([world.back, text(page)]).toEqual([['R2'], expect.stringMatching(/^Undone already: Two\. ?Ctrl\+Z again takes back the change before it\./)])
    await later(60_000)
    expect(text(page)).toContain('Undone already') // until it is read
    await page.press('Ctrl+Z')
    expect(world.back).toEqual(['R2', 'R1'])
  })
  it('is so too by the button of its notice, and of what the page has to do itself after it', async () => {
    await shown()
    make('One.')
    const [two, isBack] = [change(), vi.fn()]
    changed('Two.', takenBack('acme', { runs_made: [{ ...two, level: 'acme' }] }, undefined, async (undo) => { await undo(); isBack() }))
    await settled()
    const found = lose(undoOf(two))
    page.button('Undo').click()
    await settled()
    expect(text(page)).toContain('Maybe undone: Two.')
    expect(isBack).not.toHaveBeenCalled()
    found()
    await page.press('Alt+Z')
    expect([world.back, text(page)]).toEqual([['R2'], expect.stringContaining('Undone already: Two.')])
    expect(isBack).toHaveBeenCalledTimes(1) // the text that was saved is a draft again, say
  })
  it.each([['/l/acme/runs', ''], ['/l/borealis/runs', ' in acme'], ['/global/runs', ' in acme']])('is so of a change that the console tells of, also from %s', async (address, where) => {
    await shown()
    change()
    const found = lose(undoOf(change()))
    await page.press('Ctrl+Z')
    expect([world.back, text(page)]).toEqual([['R2'], expect.stringContaining('Maybe undone: artifacts.tag of sales')])
    await goTo(address)
    make('Of borealis.', { level: 'borealis' }) // this page's own, which any page goes back through
    await gone()
    found()
    await page.press('Ctrl+Z') // that one is made since
    expect(world.back).toEqual(['R2', 'R3'])
    await page.press('Ctrl+Z')
    expect([world.back, text(page)]).toEqual([['R2', 'R3'], expect.stringContaining(`Undone already${where}: artifacts.tag`)])
  })
  it('is so on the page of its run, though others were changed after it, and of a run that no press comes to', async () => {
    await shown()
    const one = make('One.')
    make('Two.')
    await gone()
    const by = { run_id: 'T1', level: 'acme', operation: 'docs.save', at: new Date(Date.now() - 60_000).toISOString(), undoable: true } // in a terminal
    page.answers['POST /api/levels/acme/changes/T1/undo'] = () => { world.back.push('T1'); return {} }
    for (const [run, said, done] of [[{ ...one, level: 'acme' }, 'One.', ['R1']], [by, 'docs.save of Beta, today', ['R1', 'T1']]] as const) {
      const found = lose(`POST /api/levels/acme/changes/${run.run_id}/undo`)
      await undoRun(run, 'Beta', () => undefined)
      expect([world.back, text(page)]).toEqual([done, expect.stringContaining(`Maybe undone: ${said}`)])
      found()
      if (run === by) page.answers['POST /api/levels/acme/changes/T1/undo'] = UNDONE()
      await page.press('Ctrl+Z')
      expect([world.back, text(page)]).toEqual([done, expect.stringMatching(new RegExp(`Undone already: ${said}.*Ctrl\\+Z again takes back the last change\\.`))])
    }
    await page.press('Ctrl+Z')
    expect(world.back).toEqual(['R1', 'T1', 'R2'])
  })
  it('is so of what is about a tenant itself', async () => {
    const its = 'POST /api/tenants/changes/T1/undo'
    await shown({ [its]: () => { world.back.push('T1'); return {} } }, '/global')
    changed('Archived borealis.', takenBack('acme', { runs_made: [{ run_id: 'T1', level: null, operation: 'tenant.archive', at: new Date().toISOString(), undoable: true }] }))
    lose(its)
    await page.press('Ctrl+Z')
    expect(text(page)).toContain('Maybe undone: Archived borealis.')
    page.answers[its] = UNDONE()
    await page.press('Ctrl+Z')
    expect([world.back, text(page)]).toEqual([['T1'], expect.stringContaining('Undone already: Archived borealis.')])
  })
  it('is nothing to a second press that was made before its words came', async () => {
    await shown()
    make('One.')
    const two = make('Two.')
    const found = lose(undoOf(two), 1000)
    await page.press('Ctrl+Z')
    await page.press('Ctrl+Z')
    expect(text(page)).toContain('Ctrl+Z was pressed again')
    await later(5000)
    expect([world.back, text(page)]).toEqual([['R2'], expect.stringContaining('Maybe undone: Two.')])
    found()
    const answers = slowly(undoOf(two))
    await page.press('Ctrl+Z')
    await page.press('Ctrl+Z')
    await answers()
    expect([world.back, text(page)]).toEqual([['R2'], expect.stringContaining('Undone already: Two.')])
  })
  it('comes after what was changed since, which is said first when another tab did it', async () => {
    await shown()
    make('One.')
    const found = lose(undoOf(make('Two.')))
    await page.press('Ctrl+Z')
    found()
    await later(10)
    change({ operation: 'docs.rename', about: 'Theirs' })
    await page.press('Ctrl+Z')
    expect([world.back, text(page)]).toEqual([['R2'], expect.stringMatching(/something newer was changed meanwhile\. ?Ctrl\+Z again takes back: docs\.rename of Theirs/)])
    await page.press('Ctrl+Z')
    expect(world.back).toEqual(['R2', 'R3'])
    await page.press('Ctrl+Z')
    expect([world.back, text(page)]).toEqual([['R2', 'R3'], expect.stringContaining('Undone already: Two.')])
    await page.press('Ctrl+Z')
    expect(world.back).toEqual(['R2', 'R3', 'R1'])
  })
  it('may have been done as long as nobody can tell, also over an hour later', async () => {
    await shown()
    const two = make('Two.')
    lose(undoOf(two))
    await page.press('Ctrl+Z')
    page.answers[undoOf(two)] = refused(503, 'CATALOG_BUSY', 'something else writes in runs.sqlite', 'Try again.')
    await page.press('Ctrl+Z')
    expect(text(page)).toMatch(/^Maybe undone: Two\. ?Something else writes in runs\.sqlite\. Try again\. Ctrl\+Z again tries it once more\./)
    vi.setSystemTime(Date.now() + 3_600_000)
    make('Three.')
    await later(10)
    page.answers[undoOf(two)] = refused(404, 'CHANGE_NOT_FOUND', 'no change to undo by that run here', 'Each once and for an hour.', { over: true })
    await page.press('Ctrl+Z')
    await page.press('Ctrl+Z')
    expect([world.back, text(page)]).toEqual([['R1', 'R2'], expect.stringMatching(/^Maybe undone: Two\. ?No change to undo by that run here\./)])
    await page.press('Ctrl+Z')
    expect(text(page)).toContain('Nothing to undo')
  })
})

describe('the focus', () => {
  const on = (type: string) => {
    const field = document.body.appendChild(document.createElement('input'))
    field.type = type
    field.focus()
    return field
  }
  it.each(['checkbox', 'radio', 'button', 'submit', 'reset', 'range', 'color', 'file'])('on a field that takes no text (%s) leaves the key to the page', async (type) => {
    await shown()
    make('Renamed it.')
    const field = on(type)
    await page.press('Ctrl+Z')
    field.remove()
    expect(world.back).toEqual(['R1'])
  })
  it.each(['text', 'search', 'number', 'date'])('in a field that is typed in (%s) keeps its own undo', async (type) => {
    await shown()
    make('Renamed it.')
    const field = on(type)
    await page.press('Ctrl+Z')
    field.remove()
    expect(world.back).toEqual([])
  })
})

describe('what was changed by another tab, or before the page was loaded again', () => {
  it('shows what there is after it, of what the page asks by itself, and leaves what is typed there', async () => {
    await shown({}, '/l/acme/designs/new')
    change()
    await later(10_000)
    page.asked.length = 0
    await page.press('Ctrl+Z')
    expect(world.back).toEqual(['R1'])
    const again = page.asked.map(({ path }) => path).filter((path) => !path.includes('/changes') && path !== '/api/calls')
    expect(again).toEqual(['/api/start', '/api/levels/acme/pages', '/api/levels/acme/runs/counts']) // not the words of a form, which it asked once
  })
  it('is taken back in its own level, the newest first of all', async () => {
    await shown()
    change({ operation: 'work.update', about: null })
    make('One.')
    change({ operation: 'docs.set_stage', about: 'Orders <b>design' })
    await gone()
    await page.press('Ctrl+Z')
    expect(world.back).toEqual(['R3'])
    expect(text(page)).toMatch(/Undone: docs\.set_stage of Orders <b>design, today \d\d:\d\d/)
    await page.press('Ctrl+Z')
    await page.press('Ctrl+Z')
    expect(world.back).toEqual(['R3', 'R2', 'R1'])
    await page.press('Ctrl+Z')
    expect(text(page)).toContain('Nothing to undo')
  })
  it('is left alone from another level, and from Global, also once its own was asked', async () => {
    for (const [address, name] of [['/l/borealis/runs', 'Borealis'], ['/global/runs', '']] as const) {
      await shown()
      make('Mine.')
      change({ about: 'theirs' })
      await gone()
      await page.press('Ctrl+Z') // it is R2, of another tab, and the page has heard of it now
      change({ about: 'theirs' })
      const free = refuse(world.of.acme?.[0] as Listed, 'CATALOG_BUSY', 'busy')
      await page.press('Ctrl+Z')
      free()
      window.history.pushState(null, '', address)
      window.dispatchEvent(new PopStateEvent('popstate'))
      await later(1000)
      await page.press('Ctrl+Z')
      expect(world.back, name).toEqual(['R2', 'R1'])
      await page.press('Ctrl+Z')
      expect(world.back, name).toHaveLength(2)
      expect(text(page)).toContain('Nothing to undo')
      close()
    }
  })
  it('is that tab’s alone when a call of it ended meanwhile, also elsewhere', async () => {
    for (const [mine, undone] of [[true, ['R1']], [false, []]] as const) {
      await shown({ 'POST /api/levels/acme/commands/storage.create/start': { started: 'S1' } }, '/l/borealis/runs')
      if (mine) await post('/api/levels/acme/commands/storage.create/start', {})
      const one = change({ operation: 'storage.create', about: 'raw' })
      Object.assign(page.answers, callsTold(callOf('S1', { operation: 'storage.create', status: 'success', run_id: one.run_id, runs_made: [{ ...one, level: 'acme' }] })).answers)
      await later(20_000)
      hide()
      await page.press('Ctrl+Z')
      expect(world.back).toEqual(undone)
      close()
    }
  })
  it('is this page’s own once the call that it started says so, though the level said it first', async () => {
    await shown({ 'POST /api/levels/acme/commands/storage.create/start': { started: 'S1' } })
    await post('/api/levels/acme/commands/storage.create/start', {})
    const one = change({ operation: 'storage.create', about: 'raw' })
    const free = refuse(one, 'CATALOG_BUSY', 'busy')
    await page.press('Ctrl+Z') // the level tells of it, before the call has ended here
    free()
    Object.assign(page.answers, callsTold(callOf('S1', { operation: 'storage.create', status: 'success', run_id: one.run_id, runs_made: [{ ...one, level: 'acme' }] })).answers)
    window.history.pushState(null, '', '/global/runs')
    window.dispatchEvent(new PopStateEvent('popstate'))
    await later(20_000)
    await page.press('Ctrl+Z')
    expect(world.back).toEqual(['R1'])
  })
  it('is over once another tab took it back, or the page of its run', async () => {
    await shown()
    make('One.')
    make('Two.')
    await gone()
    world.of.acme = world.of.acme?.filter(({ run_id }) => run_id !== 'R2') ?? []
    await page.press('Ctrl+Z')
    expect(world.back).toEqual(['R1'])
  })
  it('is said to be undone already on the page of its run, where nobody asked before', async () => {
    await shown()
    const one = make('One.')
    make('Two.')
    await page.press('Ctrl+Z')
    page.answers['POST /api/levels/acme/changes/R1/undo'] = UNDONE() // another tab did
    await undoRun({ ...one, level: 'acme' }, 'sales', () => undefined)
    expect(text(page)).toMatch(/^Undone already: One\. ?Hide/)
  })
  it('that another tab undid has nothing of this page’s own after it: that tab did it', async () => {
    await shown()
    const [one, isBack] = [change(), vi.fn()]
    changed('One.', takenBack('acme', { runs_made: [{ ...one, level: 'acme' }] }, undefined, async (undo) => { await undo(); isBack() }))
    page.answers[`POST /api/levels/acme/changes/${one.run_id}/undo`] = UNDONE()
    await undoRun({ ...one, level: 'acme' }, 'sales', () => undefined)
    expect(text(page)).toContain('Undone already: One.')
    expect(isBack).not.toHaveBeenCalled()
  })
  it('is told on the page of its run in the words of the page that made it, and is over there too', async () => {
    await shown()
    make('One.')
    const two = make('Two.')
    refuse(two, 'CHANGED_SINCE', 'something changed it since', true)
    await gone()
    await undoRun({ ...two, level: 'acme' }, 'sales', () => undefined)
    expect(text(page)).toContain('Not undone: Two.')
    await page.press('Ctrl+Z')
    expect(world.back).toEqual(['R1'])
  })
  it('says on the page of its run what Ctrl+Z takes back, which is the last change and not the one before it', async () => {
    await shown()
    make('One.')
    const two = make('Two.')
    change({ about: 'theirs' }) // which this page has not heard of
    await later(1000)
    refuse(two, 'CHANGED_SINCE', 'something changed it since', true)
    await undoRun({ ...two, level: 'acme' }, 'sales', () => undefined)
    expect(text(page)).toMatch(/^Not undone: Two\..* Ctrl\+Z takes back the last change\./)
    await page.press('Ctrl+Z')
    expect(world.back).toEqual(['R3'])
  })
  it('is taken back on the page of its run all the same, when Undo is pressed there again', async () => {
    await shown()
    const [other, newest] = [change(), change()]
    const free = refuse(other, 'NOTEBOOK_OPEN', 'JupyterLab has a.ipynb open, where cells of it may not be saved')
    const press = () => undoRun({ ...other, level: 'acme' }, 'a.ipynb', () => undefined)
    await press()
    expect(text(page)).toMatch(/may not be saved\. Look at it\. Undo again undoes it all the same\./) // Ctrl+Z is for the newest
    free()
    await press()
    expect(page.of(`/${other.run_id}/undo`, 'POST').map(({ body }) => body)).toEqual([{}, { sure: true }])
    await gone()
    await page.press('Ctrl+Z')
    expect(world.back).toEqual([other.run_id, newest.run_id])
  })
  it('goes back without those of its runs that were taken back on their own pages', async () => {
    await shown()
    const [one, two] = [change(), change()]
    changed('Added two.', takenBack('acme', { runs_made: [one, two].map((run) => ({ ...run, level: 'acme' })) }))
    await undoRun({ ...one, level: 'acme' }, 'sales', () => undefined)
    await goTo('/global/runs') // where no level says what there is
    await page.press('Ctrl+Z')
    expect(world.back).toEqual(['R1', 'R2'])
  })
  it('does not hide what this page made while it asked', async () => {
    await shown()
    make('One.')
    await gone()
    const answered = slowly('/api/levels/acme/changes')
    await page.press('Ctrl+Z')
    const one = change()
    world.of.acme = world.of.acme?.filter((other) => other !== one) ?? [] // the answer was on its way
    changed('Two.', takenBack('acme', { runs_made: [{ ...one, level: 'acme' }] }))
    await answered()
    expect(world.back).toEqual(['R2'])
  })
})

describe('a newer change that nothing takes back', () => {
  it('is said first, with what the next press takes back', async () => {
    await shown()
    change({ about: 'Alpha' })
    change({ operation: 'docs.save', about: 'Beta', undoable: false })
    await page.press('Ctrl+Z')
    expect(world.back).toEqual([])
    expect(text(page)).toMatch(/Nothing was undone: the last change can't be\. docs\.save of Beta, today \d\d:\d\d\. ?Ctrl\+Z again takes back: artifacts\.tag of Alpha, today \d\d:\d\d\./)
    await later(60_000)
    expect(text(page)).toContain('Nothing was undone') // until it is read
    await page.press('Ctrl+Z')
    expect(world.back).toEqual(['R1'])
  })
  it('costs one press, however many there are, and is said once', async () => {
    await shown()
    make('One.')
    make('Two.')
    for (const about of ['a', 'b', 'c', 'd', 'e']) change({ operation: 'docs.save', about, undoable: false })
    await gone()
    await page.press('Ctrl+Z')
    expect(text(page)).toMatch(/the last 5 changes can't be\. docs\.save of e, today \S+ docs\.save of d, today \S+ And 3 more\. ?Ctrl\+Z again takes back: Two\./)
    expect(text(page)).not.toContain('of c')
    await page.press('Ctrl+Z')
    await page.press('Ctrl+Z')
    expect(world.back).toEqual(['R2', 'R1'])
  })
  it('is said too when this page made it', async () => {
    await shown()
    make('One.')
    make('Saved a version.', { undoable: false })
    await settled()
    expect(text(page)).toContain("Saved a version. This can't be undone.")
    await page.press('Ctrl+Z')
    expect(world.back).toEqual([])
    expect(text(page)).toContain("the last change can't be. Saved a version.")
    await page.press('Ctrl+Z')
    expect(world.back).toEqual(['R1'])
  })
  it('is all there is to say when nothing before it can be', async () => {
    await shown()
    change({ undoable: false })
    await page.press('Ctrl+Z')
    expect(text(page)).toContain('Nothing before that can be undone.')
    await page.press('Ctrl+Z')
    expect(text(page)).toContain('Nothing to undo in acme')
  })
  it('is said anew of one that came meanwhile, and so is any other change', async () => {
    await shown()
    change()
    change({ undoable: false })
    await page.press('Ctrl+Z')
    change({ operation: 'runs.cancel', undoable: false })
    await page.press('Ctrl+Z')
    expect(text(page)).toContain('the last change can\'t be. runs.cancel')
    change({ operation: 'work.update', about: 'a task' })
    await page.press('Ctrl+Z') // another tab made it since: the reader was told of R1
    expect(world.back).toEqual([])
    expect(text(page)).toMatch(/something newer was changed meanwhile\. ?Ctrl\+Z again takes back: work\.update of a task/)
    await page.press('Ctrl+Z')
    expect(world.back).toEqual(['R4'])
  })
})

describe('a press while something is on its way', () => {
  it('is for the change that is being sent', async () => {
    await shown()
    make('One.')
    await gone()
    page.answers['POST /api/levels/acme/tag'] = () => ({ runs_made: [{ ...change(), level: 'acme' }] })
    const answered = slowly('POST /api/levels/acme/tag')
    let said: object = {}
    void attempt(async () => (said = await post('/api/levels/acme/tag'))).then(() => changed('Two.', takenBack('acme', said)))
    await settled()
    await page.press('Ctrl+Z')
    await later(3000)
    expect([world.back, text(page)]).toEqual([[], expect.stringContaining('Undoing…')])
    await answered()
    expect(world.back).toEqual(['R2'])
    expect(text(page)).toContain('Undone: Two.')
  })
  it('is for it while it is made ready too, also when the notice offers to undo the one before', async () => {
    await shown()
    make('One.')
    await settled()
    page.answers['POST /api/levels/acme/tag'] = () => ({ runs_made: [{ ...change(), level: 'acme' }] })
    let ready: () => void = () => undefined
    let said: object = {}
    void attempt(async () => {
      await new Promise<void>((done) => { ready = done }) // what was typed is kept first, say
      said = await post('/api/levels/acme/tag')
    }).then(() => changed('Two.', takenBack('acme', said)))
    await settled()
    await page.press('Ctrl+Z')
    expect(world.back).toEqual([])
    ready()
    await settled()
    expect(world.back).toEqual(['R2'])
  })
  it('waits no longer than 20 s, and then changes nothing', async () => {
    await shown()
    make('One.')
    await gone()
    slowly('POST /api/levels/acme/tag')
    void attempt(() => post('/api/levels/acme/tag'))
    await page.press('Ctrl+Z')
    await later(21_000)
    expect(world.back).toEqual([])
    expect(text(page)).toContain('Nothing was undone: a change is still being made')
  })
  it('is said at once, also a second one, which is for the change before', async () => {
    await shown()
    make('One.')
    make('Two.')
    const answered = slowly('POST /api/levels/acme/changes/R2/undo')
    await page.press('Ctrl+Z')
    expect(text(page)).toContain('Undoing…')
    await later(10_000)
    expect(text(page)).toContain('Undoing…') // as long as it takes
    await page.press('Ctrl+Z')
    expect(text(page)).toContain('Ctrl+Z was pressed again: the change before it is next.')
    expect(world.back).toEqual([])
    await answered()
    expect(world.back).toEqual(['R2', 'R1'])
    expect(text(page)).toContain('Undone: One.')
  })
  it('is nothing once the one before it said something to read', async () => {
    await shown()
    make('One.')
    const two = make('Two.')
    refuse(two, 'CHANGED_SINCE', 'its title was changed since', true)
    const answered = slowly('POST /api/levels/acme/changes/R2/undo')
    await page.press('Ctrl+Z')
    await page.press('Ctrl+Z')
    await answered()
    expect(world.back).toEqual([])
    expect(text(page)).toContain('Not undone: Two.')
    await page.press('Ctrl+Z')
    expect(world.back).toEqual(['R1'])
  })
})

describe('on a page of another level, and in Global', () => {
  it.each(['/l/borealis/runs', '/global/runs'])('%s: says the operation, the level and the time, and no name', async (address) => {
    await shown()
    make('Tagged Zebra with quagga.', { about: 'Zebra' })
    make('Renamed Zebra.', { operation: 'docs.rename', about: 'Zebra' })
    await settled()
    await goTo(address) // with the notice of it still there
    expect(text(page)).toMatch(/In acme: docs\.rename, today \d\d:\d\d\./)
    expect(page.shown).not.toMatch(/Zebra|quagga/)
    await page.press('Ctrl+Z')
    expect(world.back).toEqual(['R2'])
    expect(text(page)).toMatch(/Undone in acme: docs\.rename, today \d\d:\d\d\./)
    expect(page.shown).not.toMatch(/Zebra|quagga/)
    await goTo('/l/acme/runs')
    expect(text(page)).toContain('Undone: Renamed Zebra.')
  })
  it('says why a change was not taken back in its own level alone', async () => {
    await shown()
    make('Tagged Zebra.', { about: 'Zebra' })
    refuse(world.of.acme?.[0] as Listed, 'CHANGED_SINCE', 'Zebra has other tags now', true)
    await goTo('/l/borealis/runs')
    await page.press('Ctrl+Z')
    expect(text(page)).toMatch(/Not undone in acme: artifacts\.tag, today \d\d:\d\d\. ?A page of acme can show why\./)
    expect(page.shown).not.toContain('Zebra')
  })
  it('names what can’t be taken back by its operation and level', async () => {
    await shown()
    make('Tagged Zebra.', { about: 'Zebra' })
    make('Saved Zebra.', { operation: 'docs.save', about: 'Zebra', undoable: false })
    await goTo('/l/borealis/runs')
    await page.press('Alt+H')
    await page.press('Ctrl+Z')
    expect(text(page)).toMatch(/the last change can't be\. docs\.save, today \d\d:\d\d\. It was in acme\. ?Ctrl\+Z again takes back in acme: artifacts\.tag, today \d\d:\d\d\./)
    expect(page.shown).not.toContain('Zebra')
  })
  it('says of what was only in the page no more than that', async () => {
    await shown()
    changed('Left out the note of Zebra.', inPage('acme', 'a note was left out', async () => undefined))
    await goTo('/l/borealis/runs')
    expect(text(page)).toMatch(/In acme: a note was left out, today \d\d:\d\d\./)
    expect(page.shown).not.toContain('Zebra')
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
  it('is read out again in another level only where it says other words there', async () => {
    const page = await shown()
    const read = (how = 'polite') => page.all(`[aria-live=${how}].hidden`)[0]?.firstElementChild
    const show = async (say: () => void) => { say(); await settled() }
    const act = nextAct('Open the run', () => undefined)
    await show(() => tell('Copied the command.', { act }))
    const once = read()
    expect(once?.textContent).toBe('Copied the command. Alt+D: Open the run.')
    for (const keys of ['Alt+3', 'Alt+0', 'Alt+2']) { await page.press(keys); expect(read()).toBe(once) }
    await show(() => tell('Copied the command.', { act })) // another one, in the same words
    expect(read()).not.toBe(once)
    // one that says something else there is read, and not twice where two levels say the same of it
    await show(() => tellNotDone('acme', { code: 'X', message: 'the run is over', level: 'acme' }, 'The run', 'stopped', { act }))
    const first = read('assertive')
    expect(first?.textContent).toContain('The run was not stopped')
    await page.press('Alt+3')
    const away = read('assertive')
    expect(away).not.toBe(first)
    expect(away?.textContent).toContain('In acme: what you sent was not done.')
    await page.press('Alt+0')
    expect(read('assertive')).toBe(away)
    await page.press('Alt+2')
    expect(read('assertive')?.textContent).toContain('The run was not stopped')
  })
  it('is not read out again when its reader came to a field, or left one, before the next level', async () => {
    const page = await shown()
    const read = () => page.all('[aria-live=polite].hidden')[0]?.firstElementChild
    changed('Archived beta', { level: null, runs: [{ run_id: 'R1', level: null, operation: 'tenant.archive', at: new Date().toISOString(), undoable: true }], undoable: true, back: async () => undefined })
    await settled()
    const once = [read(), read()?.textContent]
    expect(once[1]).toContain('Archived beta')
    const field = document.createElement('input')
    document.body.append(field)
    field.focus()
    await page.press('Alt+3')
    expect([read(), read()?.textContent]).toEqual(once)
    field.blur()
    await page.press('Alt+0')
    expect([read(), read()?.textContent]).toEqual(once)
    field.remove()
  })
  it('is read out in another level with the button as that is called there', async () => {
    const page = await shown()
    tell('It ran on sales.', { act: nextAct('Pick sales', () => undefined, 'acme', 'Pick where it ran'), on: awayFrom('acme', 'it ran elsewhere.') })
    await settled()
    const read = () => page.all('[aria-live=polite].hidden')[0]?.textContent
    expect(read()).toBe('It ran on sales. Alt+D: Pick sales.')
    await page.press('Alt+3')
    expect(read()).toBe('In acme: it ran elsewhere. Alt+D: Pick where it ran.')
  })
  it('says elsewhere no failure of what a page does after an Undo, which a level has its words of', async () => {
    const page = await shown()
    make('One.')
    const run = { run_id: 'R1', level: 'acme', operation: 'docs.save', at: new Date().toISOString(), undoable: true }
    await undoRun(run, 'Beta', () => Promise.reject(new Failure({ code: 'X', message: 'Beta is gone', hint: 'Look for Beta.', level: 'acme' })))
    await settled()
    expect(text(page)).toContain('Nothing was undone Beta is gone. Look for Beta.')
    for (const keys of ['Alt+3', 'Alt+0']) {
      await page.press(keys)
      expect(text(page)).toContain('In acme: nothing was undone. A page of acme says why here.')
      expect(text(page)).not.toContain('Beta')
    }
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
  it('gives way to the buttons that stay at the foot of the window, as they come and while they stay', async () => {
    const page = await shown()
    const at = (top: number) => ({ top, bottom: top + 30, left: 0, right: 500 }) as DOMRect
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      return this.matches('.notice') ? at(this.parentElement?.classList.contains('up') ? 60 : 690) : at(this.matches('[data-foot]') ? 700 : -900)
    })
    const isUp = () => page.the('.notice-place', '').classList.contains('up')
    tell('Copied')
    await settled()
    expect(isUp()).toBe(false)
    const foot = document.body.appendChild(document.createElement('section'))
    foot.dataset.foot = ''
    try {
      foot.dispatchEvent(new Event('input', { bubbles: true })) // a row was ticked
      await settled()
      expect(isUp()).toBe(true)
      tell('Copied again')
      await settled()
      expect(isUp()).toBe(true)
    } finally {
      foot.remove()
    }
  })
  it('gives way to a bar that comes under it, or grows, with no key and no press on the page', async () => {
    const page = await shown()
    const at = (top: number) => ({ top, bottom: top + 30, left: 0, right: 500 }) as DOMRect
    let foot = 800 // under the notice
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      return this.matches('.notice') ? at(this.parentElement?.classList.contains('up') ? 60 : 690) : at(this.matches('[data-foot]') ? foot : -900)
    })
    const bar = document.body.appendChild(document.createElement('section'))
    bar.dataset.foot = ''
    const scope = effectScope()
    const its = shallowRef<HTMLElement | null>(null)
    scope.run(() => { useFoot(() => its.value) })
    const isUp = () => page.the('.notice-place', '').classList.contains('up')
    try {
      tell('Copied')
      await settled()
      expect(isUp()).toBe(false)
      foot = 700
      its.value = bar
      await settled()
      expect(isUp()).toBe(true)
    } finally {
      scope.stop()
      bar.remove()
    }
  })
  it('gives way to the line that is typed in, not to the whole editor, and stays where it went', async () => {
    const page = await shown()
    const box = document.body.appendChild(document.createElement('div'))
    const editor = openEditor({ box, text: 'one\ntwo', name: 'Text of Plan', readOnly: false, typed: () => undefined, untaken: () => undefined, follow: () => undefined })
    const tree = box.shadowRoot as ShadowRoot & { getSelection?: () => unknown }
    const at = (top: number, bottom = top + 20) => ({ top, bottom, left: 0, right: 500 }) as DOMRect
    let [line, caret] = [at(300, 760), at(320) as DOMRect | undefined] // a paragraph of many rows
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      if (this.matches('.notice')) return at(...(this.parentElement?.classList.contains('up') ? [60, 90] : [690, 720]) as [number, number])
      return this.matches('.cm-activeLine') ? line : at(0, 760) // the editor is as tall as its page
    })
    tree.getSelection = () => ({ collapse: () => undefined, rangeCount: 1, getRangeAt: () => ({ getClientRects: () => (caret ? [caret] : []) }) })
    const up = async () => {
      document.dispatchEvent(new Event('input'))
      await settled()
      return page.the('.notice-place', '').classList.contains('up')
    }
    const letters = async () => [await up(), await up(), await up()]
    try {
      tree.querySelector<HTMLElement>('.cm-content')?.focus()
      tell('Copied')
      expect(await letters()).toEqual([false, false, false]) // it is written far above
      caret = at(700)
      expect(await letters()).toEqual([true, true, true])
      caret = at(65)
      expect(await letters()).toEqual([false, false, false])
      ;[line, caret] = [at(695), undefined] // an empty line has a cursor and no text
      expect(await letters()).toEqual([true, true, true])
      delete tree.getSelection // a browser that does not say
      line = at(0, 760)
      expect(new Set(await letters()).size).toBe(1) // no place is free: it stays in one
    } finally {
      editor.close()
      box.remove()
    }
  })
})
