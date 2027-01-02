// What keeps a notice from naming a thing of one level in another. Most of it is the types of `notices.ts`: a text that
// something was put into comes with its words for the other levels (`awayFrom`), or with null, which says that it names
// nothing. This reads the sources for what a type can't see: whether that null is true, a button that has a name in it,
// and a failure that the page composed itself.
import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { Failure } from '../src/api'
import { copyText } from '../src/copy'
import { actNow, awayFrom, changed, heard, hide, labelOn, notice, partly, show, tell, tellFailure, tellNotDone, wordsOn } from '../src/notices'
import { queueOf } from '../src/screens/library/copying'
import { inPage, takenBack } from '../src/undos'
import { close, open } from './page'

const SRC = join(__dirname, '../src')
const SOURCES = readdirSync(SRC, { recursive: true, encoding: 'utf-8' }).filter((name) => /\.(ts|vue)$/.test(name))
  .map((name) => ({ name: name.replaceAll('\\', '/'), text: readFileSync(join(SRC, name), 'utf-8') }))
/** How often each source has one, by its name: `a.ts: 2`. */
const counted = (found: (text: string) => number): string[] =>
  SOURCES.map(({ name, text }) => ({ name, n: found(text) })).filter(({ n }) => n).map(({ name, n }) => `${name}: ${n}`).sort()
/** What stands between the brackets that open at each `start`. */
function insideOf(text: string, start: string): string[] {
  const found: string[] = []
  for (let at = text.indexOf(start); at >= 0; at = text.indexOf(start, at + 1)) {
    let [depth, end] = [1, at + start.length]
    for (; depth && end < text.length; end++) depth += '{' === text[end] ? 1 : '}' === text[end] ? -1 : 0
    found.push(text.slice(at + start.length, end - 1))
  }
  return found
}

/** What says so in the source: null in the place of the words for elsewhere, or of the level. */
const SAME = /\bon: null\b|\b(?:copyText|tellFailure)\(.*, null\)|\b(?:tellNotDone|awayFrom)\(null\b/g
/** Each place that says the same in every level though something was put into it, and what that is. Before you add one: a
 * title, a name of a task, file, table, query, profile or tag, a path and a server's own words are a level's own. */
const SAYS_THE_SAME: Record<string, string> = {
  'App.vue: 3': 'what the address asks of the page; which kind of draft is kept; that the level takes no changes',
  'components/DataGrid.vue: 2': 'how many texts are asked for; how many rows are too many to copy',
  'components/TextForm.vue: 3': 'which field of the form: “description”, say',
  'lazy.ts: 1': 'which part of the page was not loaded',
  'look.ts: 1': 'the look, which is Personal’s in every level',
  'notices.ts: 1': 'the function itself, of a text that nothing was put into',
  'onelines.ts: 1': 'how many lines became one',
  'pinning.ts: 1': 'that the level takes no changes',
  'poll.ts: 1': 'of what the page that is open asks',
  'rows.ts: 1': 'how many rows are shown',
  'screens/documents/bringing.ts: 1': 'why a text takes no file: it is read-only, and why that is',
  'screens/documents/printing.ts: 1': 'how many pictures are missing',
  'screens/notebooks/NotebooksPage.vue: 1': 'the level',
  'screens/promote/PromotePage.vue: 1': 'how many things, and the level',
  'screens/promote/store.ts: 1': 'how many findings or names there are',
  'screens/queries/QueryPage.vue: 1': 'the number of a revision',
  'screens/runs/RunsPage.vue: 1': 'the level',
  'screens/schedule/WeekGrid.vue: 1': 'why an entry is fixed: its level, or that it is Personal’s',
  'screens/tasks/TaskBoard.vue: 1': 'why a task is fixed: its level, or that it is Personal’s or archived',
  'screens/tenants/NewTenant.vue: 1': 'the command that makes a tenant',
  'screens/tenants/OwnWords.vue: 2': 'the tenant',
  'screens/tenants/tenants.ts: 2': 'the tenant',
  'screens/today/UpdateBox.vue: 1': 'how many lines were copied',
  'screens/tools/NoForm.vue: 1': 'the words that start a tool, which every level has',
  'screens/tools/ToolsPage.vue: 3': 'a tool, and the words that start it',
  'screens/tools/zips.ts: 4': 'a kit, which is the same in every level, and its zip',
  'screens/vault/ProfileForm.vue: 1': 'which fields the command lacks',
  'shell/GoTo.vue: 1': 'how many pages are pinned',
  'shell/PageKeys.vue: 1': 'why the page can’t be pinned: its level',
  'shell/QuickLists.vue: 1': 'what kind of thing is pinned',
  'undoing.ts: 2': 'that an undo is on its way; the level that has nothing to undo',
}
/** Each failure that the page composed without its level, and what was put into it. */
const OF_NO_LEVEL: Record<string, string> = {
  'api.ts: 2': 'which part of the page was not loaded; that toft was updated',
  'screens/documents/bringing.ts: 1': 'how many links and files: an Undo says it in words of its own (`undoing.ts`)',
  'screens/search/form.ts: 1': 'an operation and a size',
  'screens/search/started.ts: 1': 'an operation and how it ended',
  'undos.ts: 1': 'why an Undo is not done, which it says in its own level alone (`undoing.ts`)',
}

describe('the sources', () => {
  it('say the same in every level only where nothing of one is named', () => {
    expect(counted((text) => text.match(SAME)?.length ?? 0)).toEqual(Object.keys(SAYS_THE_SAME).sort())
  })
  it('give a failure that the page composes the level of what it names', () => {
    const lacks = (one: string) => /\$\{|\bmessage\s*[,}]|\bmessage: [a-z]/.test(one) && !/^\s*\.\.\.|(?:^|,)\s*level(?:,|:|\s*$)/.test(one)
    expect(counted((text) => insideOf(text, 'new Failure({').filter(lacks).length)).toEqual(Object.keys(OF_NO_LEVEL).sort())
  })
  it('have other words for a button with a name in it', () => {
    const acts = SOURCES.flatMap(({ name, text }) => insideOf(text, '{ label: `').filter((one) => one.includes('run:')).map((one) => ({ name, one })))
    expect(acts.length).toBeGreaterThan(0)
    expect(acts.filter(({ one }) => one.includes('${') && !one.includes('elsewhere:')).map(({ name }) => name)).toEqual([])
  })
})

describe('the words of a notice', () => {
  const hers: string = 'Plan of Ana' // no text that stands as it is in the source
  const at = (here: string | null) => notice.value && wordsOn(notice.value, here)
  beforeEach(() => open('/l/acme/runs', {}))
  afterEach(() => { hide(); close() })

  it('can’t be left out by who puts something into a text: this is what the types refuse', () => {
    const undo = inPage('acme', 'something in the page was changed', async () => {})
    const failure = new Failure({ code: 'X', message: hers })
    tell('Copied.') // a text as it stands needs none
    // @ts-expect-error a text with something in it, and no word of the other levels
    tell(`Copied ${hers}.`)
    // @ts-expect-error the same in its hint
    tell('Copied.', { hint: `It is ${hers}.` })
    // @ts-expect-error the same of a change whose Undo is not known
    changed(`Renamed ${hers}`, undefined)
    changed(`Renamed ${hers}`, undo) // the Undo has its level
    // @ts-expect-error what a change in the page alone is called in the other levels, with a name in it
    inPage('acme', `${hers} was discarded`, async () => {})
    // @ts-expect-error the answer alone, which does not say its level when no run was made
    const unsaid = () => takenBack({})
    expect(unsaid).toThrow()
    // @ts-expect-error a notice of its own
    show({ text: hers })
    // @ts-expect-error a failure that other words were put into has lost its level
    tellFailure({ ...failure, message: `${hers} was not saved: ${failure.message}` })
    tellFailure(failure) // as it came it has it
    // @ts-expect-error what to do with a text that is copied, which the refusal says
    void copyText(hers, 'it', `Here it is: ${hers}`).catch(() => {})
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
  it('on its button are others too, where that has a name', () => {
    const act = { label: `Pick ${hers}`, elsewhere: { level: 'acme', label: 'Pick where it ran' }, run: () => undefined }
    expect(['acme', 'borealis', null].map((here) => labelOn(act, here))).toEqual([`Pick ${hers}`, 'Pick where it ran', 'Pick where it ran'])
    expect(labelOn({ label: 'Open the run', run: () => undefined }, null)).toBe('Open the run')
    actNow() // none is there: nothing happens
  })
})
