// What keeps a notice from naming a thing of one level in another. Most of it is the types of `notices.ts`: a text that
// something was put into comes with its words for the other levels (`awayFrom`), which take nothing that is put into them,
// and so does its button (`nextAct`). This reads the sources for what a type can't see: whether what says that it names
// nothing does so (`NAMES_NOTHING`, `namesNothing`), words of its own for each level (`wordsBy`), and a failure that the page composed itself.
import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { Failure, get, type Issue } from '../src/api'
import { copyText } from '../src/copy'
import { actNow, attempt, awayFrom, changed, failedFrom, heard, hide, labelOn, NAMES_NOTHING, nextAct, notice, partly, show, tell, tellFailure, tellNotDone, wordsOn } from '../src/notices'
import { queueOf } from '../src/screens/library/copying'
import { inPage, takenBack } from '../src/undos'
import { close, open } from './page'

const SRC = join(__dirname, '../src')
const SOURCES = readdirSync(SRC, { recursive: true, encoding: 'utf-8' }).filter((name) => /\.(ts|vue)$/.test(name))
  .map((name) => ({ name: name.replaceAll('\\', '/'), text: readFileSync(join(SRC, name), 'utf-8') }))
/** How often each source has one, by its name: `a.ts: 2`. */
const counted = (found: (text: string) => number): string[] =>
  SOURCES.map(({ name, text }) => ({ name, n: found(text) })).filter(({ n }) => n).map(({ name, n }) => `${name}: ${n}`).sort()
/** What stands between the brackets that each `start` ends with. */
function insideOf(text: string, start: string): string[] {
  const [opens, closes] = start.endsWith('{') ? '{}' : '()'
  const found: string[] = []
  for (let at = text.indexOf(start); at >= 0; at = text.indexOf(start, at + 1)) {
    let [depth, end] = [1, at + start.length]
    for (; depth && end < text.length; end++) depth += opens === text[end] ? 1 : closes === text[end] ? -1 : 0
    found.push(text.slice(at + start.length, end - 1))
  }
  return found
}

/** What says so in a source: one of the three makers that take anything, or null in the place of a level. */
const SAME = /\b(?:NAMES_NOTHING|namesNothing|wordsBy)\b/g
const TAKE_A_LEVEL = ['awayFrom', 'failedFrom', 'tellNotDone', 'takenBack'] // first of all
const withoutImports = (text: string) => text.replace(/^import [^;]*? from '.*'$/gm, '')
const sameIn = (text: string): number => (withoutImports(text).match(SAME)?.length ?? 0)
  + TAKE_A_LEVEL.flatMap((name) => insideOf(text, `${name}(`)).filter((given) => /^\s*null\b/.test(given)).length
  + insideOf(text, 'copyText(').filter((given) => /,\s*null,?\s*$/.test(given)).length // last of all
/** How many failures of a source the page composed without saying a level, or made of something that is not written there. */
function ofNoLevel(text: string): number {
  const isComposed = (given: string) => /\$\{|\bmessage\s*[,}]|\bmessage: [a-z]/.test(given)
  const hasLevel = (given: string) => /^\{\s*\.\.\.|[{,]\s*level(?:,|:(?! null\b)|\s*\}?$)/.test(given)
  const lacks = (given: string) => (given.startsWith('{') ? isComposed(given) && !hasLevel(given) : !/^[A-Z][A-Z_]+$/.test(given))
  return insideOf(text, 'new Failure(').filter((given) => lacks(given.trim())).length
}
/** Each place that says the same in every level though something was put into it, or words of its own, and what that
 * is. Before you add one: a title, a name of a task, file, table, query, profile or tag, a path and a server's own
 * words are a level's own. */
const SAYS_THE_SAME: Record<string, string> = {
  'App.vue: 3': 'what the address asks of the page; which kind of draft is kept; that the level takes no changes',
  'components/DataGrid.vue: 2': 'how many texts are asked for; how many rows are too many to copy',
  'components/TextForm.vue: 3': 'which field of the form: “description”, say',
  'following.ts: 1': 'how calls ended, which `ends.ts` says for each level',
  'forms.ts: 1': 'whether what is typed is kept, and what kind of it is not',
  'lazy.ts: 1': 'which part of the page was not loaded',
  'look.ts: 1': 'the look, which is Personal’s in every level',
  'notices.ts: 11': 'the makers themselves, a text that nothing was put into, and what `undos.ts` says of a change',
  'onelines.ts: 1': 'how many lines became one',
  'pinning.ts: 1': 'that the level takes no changes',
  'poll.ts: 1': 'why a page got no answer that is of no level: the console does not answer, say',
  'rows.ts: 1': 'how many rows are shown',
  'screens/documents/bringing.ts: 1': 'why a text takes no file: it is read-only, and why that is',
  'screens/documents/printing.ts: 1': 'how many pictures are missing',
  'screens/notebooks/NotebooksPage.vue: 1': 'the level',
  'screens/promote/PromotePage.vue: 1': 'how many things, and the level',
  'screens/promote/store.ts: 1': 'how many findings or names there are',
  'screens/queries/QueryPage.vue: 1': 'the number of a revision',
  'screens/queries/ScratchPage.vue: 2': 'whether its cursor was closed and production asks again: the profiles in its own level alone',
  'screens/runs/RunsPage.vue: 1': 'the level',
  'screens/runs/again.ts: 2': 'an operation',
  'screens/runs/cancel.ts: 1': 'an operation',
  'screens/schedule/WeekGrid.vue: 1': 'why an entry is fixed: its level, or that it is Personal’s',
  'screens/search/CallBox.vue: 5': 'an operation',
  'screens/tasks/TaskBoard.vue: 1': 'why a task is fixed: its level, or that it is Personal’s or archived',
  'screens/tenants/NewTenant.vue: 1': 'the command that makes a tenant',
  'screens/tenants/OwnWords.vue: 2': 'the tenant',
  'screens/tenants/tenants.ts: 5': 'the tenant',
  'screens/today/UpdateBox.vue: 1': 'how many lines were copied',
  'screens/today/started.ts: 1': 'what kind of thing ran, and how that ended',
  'screens/tools/NoForm.vue: 1': 'the words that start a tool, which every level has',
  'screens/tools/ToolsPage.vue: 3': 'a tool, and the words that start it',
  'screens/tools/zips.ts: 4': 'a kit, which is the same in every level, and its zip',
  'screens/vault/ProfileForm.vue: 1': 'which fields the command lacks',
  'screens/vault/clipboard.ts: 1': 'how many seconds a secret stays, and that it is one of production',
  'screens/weekly/NotesCard.vue: 1': 'the number of a week',
  'shell/GoTo.vue: 1': 'how many pages are pinned',
  'shell/PageKeys.vue: 1': 'why the page can’t be pinned: its level',
  'shell/QuickLists.vue: 1': 'what kind of thing is pinned',
  'undoing.ts: 5': 'that an undo is on its way; that there is nothing to undo; what `undos.ts` says of a change in each level',
}
/** Each failure that the page composed without its level, or made of what it did not write here, and what that is. */
const OF_NO_LEVEL: Record<string, string> = {
  'api.ts: 6': 'the console itself: that it does not answer, lets nobody in or was updated, and which part of the page was not loaded',
  'screens/documents/bringing.ts: 1': 'how many links and files: an Undo says it in words of its own (`undoing.ts`)',
  'screens/documents/keeper.ts: 1': 'of its document: it goes above the page with words for the other levels',
  'screens/library/sending.ts: 1': 'of its file: one of two that stand as they are',
  'screens/search/form.ts: 1': 'an operation and a size',
  'screens/search/started.ts: 2': 'an operation and how it ended; what the console said of it, which has its level',
  'undoing.ts: 1': 'what the console said of it, which has its level',
  'undos.ts: 1': 'why an Undo is not done, which it says in its own level alone (`undoing.ts`)',
}

describe('the sources', () => {
  it('say the same in every level only where nothing of one is named', () => {
    expect(counted(sameIn)).toEqual(Object.keys(SAYS_THE_SAME).sort())
  })
  it('give a failure that the page composes the level of what it names', () => {
    expect(counted(ofNoLevel)).toEqual(Object.keys(OF_NO_LEVEL).sort())
  })
  it('are read for both however somebody writes it', () => {
    const same = [
      "tell(said, { on: isNew ? awayFrom(level, 'a file was added.') : NAMES_NOTHING })", 'const on = NAMES_NOTHING\ntell(said, { on })',
      'awayFrom(level, namesNothing(`${title} was added.`))', 'show({ text, on: wordsBy(level, () => ({ text })) })',
      "tellNotDone(\n  null, failure,\n  title, 'saved',\n)", "copyText(\n  text, 'it',\n  `Here it is: ${text}`,\n  null,\n)", 'takenBack( null, answer)',
    ]
    for (const one of same) expect([one, sameIn(one)]).toEqual([one, 1])
    for (const one of ["import { NAMES_NOTHING, tell } from '../notices'", "awayFrom(level, 'a file was added.', null)", "takenBack(level, answer, () => null)"]) expect([one, sameIn(one)]).toEqual([one, 0])
    const lacks = ['new Failure(words)', 'new Failure({ code, message })', "new Failure({ code: 'X', message: `${title} is there` })", "new Failure({\n  code: 'X', message: title, level: null,\n})"]
    for (const one of lacks) expect([one, ofNoLevel(one)]).toEqual([one, 1])
    for (const one of ['new Failure(NOT_KEPT)', 'new Failure({ ...failure, message: title })', 'new Failure({ code, message, level })', "new Failure({ code: 'X', message: 'Nothing was sent.' })"]) expect([one, ofNoLevel(one)]).toEqual([one, 0])
  })
})

describe('the words of a notice', () => {
  const hers: string = 'Plan of Ana' // no text that stands as it is in the source
  const at = (here: string | null) => notice.value && wordsOn(notice.value, here)
  beforeEach(() => open('/l/acme/runs', {}))
  afterEach(() => { hide(); close() })

  it('can’t be left out by who puts something into a text: this is what the types refuse', () => {
    const undo = inPage('acme', 'a document was renamed', async () => {})
    const failure = new Failure({ code: 'X', message: hers })
    const issue = { code: 'X', message: `${hers} is busy` }
    const run = () => undefined
    /** Nobody calls it: the check of the types reads it. */
    const refused = () => {
      // @ts-expect-error a text with something in it, and no word of the other levels
      tell(`Copied ${hers}.`)
      // @ts-expect-error the same in its hint
      tell('Copied.', { hint: `It is ${hers}.` })
      // @ts-expect-error a warning, which may have a name in it
      tell('Copied.', { warnings: [issue] })
      // @ts-expect-error the same of a change whose Undo is not known
      changed(`Renamed ${hers}`, undefined)
      // @ts-expect-error a notice of its own
      show({ text: hers })
      // @ts-expect-error null, which says nothing of why
      tell(`Copied ${hers}.`, { on: null })
      // @ts-expect-error a function of its own that says the same
      tell(`Copied ${hers}.`, { on: () => null })
      // @ts-expect-error a name in the words for the other levels
      awayFrom('acme', `${hers} was copied.`)
      // @ts-expect-error the same from a variable
      awayFrom('acme', hers)
      // @ts-expect-error the same in the hint there
      awayFrom('acme', 'a document was copied.', `It is ${hers}.`)
      // @ts-expect-error the same where something failed
      failedFrom('acme', `${hers} was not copied.`)
      // @ts-expect-error what else its reader wants to know in every level
      tellNotDone('acme', failure, hers, 'saved', { rest: `${hers} is on this page only.` })
      // @ts-expect-error what a change in the page alone is called in the other levels
      inPage('acme', `${hers} was discarded`, async () => {})
      // @ts-expect-error the answer alone, which does not say its level when no run was made
      takenBack({})
      // @ts-expect-error a button with a name in it, and no other one for the other levels
      nextAct(`Open ${hers}`, run)
      // @ts-expect-error the same from a variable
      nextAct(hers, run)
      // @ts-expect-error a name in that other one
      nextAct(`Open ${hers}`, run, 'acme', `Open ${hers} there`)
      // @ts-expect-error a button that did not come from there
      tell('Copied.', { act: { label: 'Open it', run } })
      // @ts-expect-error a failure that other words were put into has lost its level
      tellFailure({ ...failure, message: `${hers} was not saved: ${failure.message}` })
      // @ts-expect-error what to do with a text that is copied, which the refusal says
      void copyText(hers, 'it', `Here it is: ${hers}`)
    }
    expect(refused).toBeTypeOf('function')
    tell('Copied.') // a text as it stands needs none
    changed(`Renamed ${hers}`, undo) // the Undo has its level
    tellFailure(failure) // as it came it has it
    nextAct(`Open ${hers}`, run, 'acme', 'Open it')
  })
  it('of what has no level are the same everywhere: that the console stopped, say', () => {
    tellFailure(new Failure({ code: 'CONSOLE_STOPPED', message: 'the console does not answer', hint: 'Start it again.' }))
    for (const here of ['acme', 'borealis', null]) expect(at(here)).toMatchObject({ text: 'the console does not answer', hint: 'Start it again.' })
  })
  it('say whether something is left to do, in every level', () => {
    const undo = inPage('acme', 'something in the page was changed', async () => {})
    const issue = { code: 'X', message: `${hers} is busy`, hint: `Close ${hers}.`, level: 'acme' }
    const says: [() => void, string, string | null][] = [
      [() => changed(`Renamed ${hers}`, undefined, { on: awayFrom('acme', 'a document was renamed.', 'Reload its page.') }), 'In acme: a document was renamed.', 'Reload its page.'],
      [() => partly('acme', `Not all of ${hers}`, [issue], undo), '', 'Not all of it was done. A page of acme says why here.'],
      [() => partly('acme', `Not all of ${hers}`, [issue]), 'In acme: not all of it was done.', 'A page of acme says why here.'],
      [() => heard(`${hers} was typed on elsewhere`, 'acme', async () => {}), 'In acme: what was open there was changed elsewhere.', 'Undo has back what was here, for as long as this shows.'],
      [() => tellNotDone('acme', issue, hers, 'saved', { rest: 'It is on this page only.' }), 'In acme: what you sent was not done.', 'A page of acme says why here. It is on this page only.'],
      [() => tellNotDone('acme', { ...issue, unsure: true }, hers, 'saved'), 'In acme: what you sent may be done or not.', 'A page of acme says why here.'],
    ]
    for (const [say, text, hint] of says) {
      say()
      expect(JSON.stringify(at('acme'))).toContain(hers)
      for (const here of ['borealis', null]) {
        const there = at(here)
        expect([JSON.stringify(there).includes(hers), there?.hint]).toEqual([false, hint])
        expect(there?.text).toContain(text)
      }
      hide()
    }
  })
  it('of a change that made no run are of its level too: of what was answered, and of files that all were there', async () => {
    close()
    await open('/l/acme/runs', {})
    for (const undo of [takenBack('acme', {}), queueOf('acme').unadd([], 'gone')]) {
      changed(`Saved ${hers}`, undo)
      expect(at('acme')?.text).toBe(`Saved ${hers}`)
      for (const here of ['borealis', null]) expect(at(here)).toMatchObject({ text: expect.stringMatching(/^In acme: something was changed, /) as string, hint: "This can't be undone." })
    }
  })
  it('say in another level that there is more, once, and never what: of each way to warn', () => {
    const more = 'A page of acme says more here.'
    const warned = { code: 'W', message: `${hers} has no owner`, hint: 'Give it one.', level: 'acme' }
    const mine = { code: 'W', message: `${hers} is a folder`, hint: 'Give the files in it.' } // that the page made, and says no level of
    const undo = inPage('acme', 'a document was renamed', async () => {})
    const ways: [() => void, hint: string][] = [
      [() => tell(`Saved ${hers}`, { warnings: [warned], on: awayFrom('acme', 'a file was saved.') }), more],
      [() => tell(`Saved ${hers}`, { warnings: [mine], on: awayFrom('acme', 'a file was saved.', 'Look at it there.') }), `Look at it there. ${more}`],
      [() => changed(`Saved ${hers}`, undo, { warnings: [warned, mine] }), more],
      [() => changed(`Saved ${hers}`, undefined, { warnings: [mine], on: awayFrom('acme', 'a file was saved.') }), more],
      [() => tell('Saved.', { warnings: [warned], on: NAMES_NOTHING }), more],
      [() => partly('acme', `Not all of ${hers}`, [mine]), 'A page of acme says why here.'],
      [() => partly('acme', `Not all of ${hers}`, [mine, warned], undo), 'Not all of it was done. A page of acme says why here.'],
    ]
    for (const [say, hint] of ways) {
      say()
      expect(at('acme')?.warnings?.map(({ message }) => message).join()).toContain(hers)
      for (const here of ['borealis', null]) {
        expect(at(here)).toMatchObject({ hint, warnings: [] })
        expect(JSON.stringify(at(here))).not.toContain(hers)
      }
      hide()
    }
    // one of no level stays, as does one of the level that is open
    tell(`Saved ${hers}`, { on: awayFrom('acme', 'a file was saved.'), warnings: [{ code: 'V', message: 'toft is old', level: null }, { ...warned, level: 'borealis' }] })
    expect(at('borealis')?.warnings?.map(({ message }) => message)).toEqual(['toft is old', `${hers} has no owner`])
    expect(at(null)).toMatchObject({ text: 'In acme: a file was saved.', hint: 'A page of borealis says more here.', warnings: [{ message: 'toft is old' }] })
  })
  it('of what an answer says went wrong are of the level that was asked: also of one that came with the rest', async () => {
    close()
    await open('/global', { '/api/levels/acme/started/S1': { ended: true, errors: [{ code: 'X', message: `${hers} is busy`, hint: `Close ${hers}.` }], warnings: [{ code: 'W', message: hers }] } })
    const { errors: [error], warnings } = await get<{ errors: [Issue]; warnings: Issue[] }>('/api/levels/acme/started/S1')
    expect([error.level, warnings[0]?.level]).toEqual(['acme', 'acme'])
    expect(await attempt(() => Promise.reject(new Failure(error)))).toBe(false)
    expect([at('acme')?.text, at(null)?.text]).toEqual([`${hers} is busy`, 'In acme: something was not done.'])
  })
  it('on its button are others too, where that has a name', () => {
    const act = nextAct(`Pick ${hers}`, () => undefined, 'acme', 'Pick where it ran')
    expect(['acme', 'borealis', null].map((here) => labelOn(act, here))).toEqual([`Pick ${hers}`, 'Pick where it ran', 'Pick where it ran'])
    expect(labelOn(nextAct('Open the run', () => undefined), null)).toBe('Open the run')
    actNow() // none is there: nothing happens
  })
})
