// What the page says of a change whose answer got lost for good, so that nobody can tell whether it
// was made (`lost.test.ts` has how it asks again before that): not that nothing was changed. The
// screens' own tests have it of a line, a form, files, a capture and an Undo.
import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, describe, expect, it } from 'vitest'
import { createApp } from 'vue'
import { Failure } from '../src/api'
import { notice, tellNotDone } from '../src/notices'
import { useRefused } from '../src/changes'
import { followAt } from '../src/screens/search/started'
import { close, open, refused, settled } from './page'

afterEach(close)
const AT = '/api/levels/acme'
const said = () => notice.value?.text

describe('a notice', () => {
  const why = { code: 'CONSOLE_STOPPED', message: 'why', hint: 'how' }
  it('of what was not done says so, in the words of its page where it has any', () => {
    tellNotDone('acme', why, 'The entry', 'saved')
    expect(notice.value).toMatchObject({ failed: true, text: 'The entry was not saved: why', hint: 'how' })
    tellNotDone('acme', why, 'The project', 'made', { not: 'No project was made' })
    expect(notice.value).toMatchObject({ text: 'No project was made: why' })
  })
  it('says that it may be done or not when nobody can tell, whatever words its page has', () => {
    for (const words of [[], [{ not: 'No project was made' }]] as [{ not: string }?][]) {
      tellNotDone('acme', new Failure({ ...why, unsure: true }), 'The project', 'made', ...words)
      expect(notice.value).toMatchObject({ failed: true, text: 'The project may be made or not: why', hint: 'how' })
    }
  })
  it('has those words from every form that was left', async () => {
    await open('/l/acme/runs', {})
    let refuse: ReturnType<typeof useRefused>['refuse'] = () => undefined
    const app = createApp({ setup() { ({ refuse } = useRefused(() => 'acme')); return () => null } })
    app.mount(document.createElement('div'))
    app.unmount()
    refuse(new Failure({ ...why, unsure: true }), 'A project', 'started from “T”', 'No project was started from “T”')
    await settled()
    expect(said()).toBe('A project may be started from “T” or not: why')
  })
  /** The few that may say it by themselves: nothing is changed there, a lost answer is asked for until it
   * comes, and this is said of what the console refused, or they have other words for one that is lost. */
  const OF_THEIR_OWN = [
    'components/DataGrid.vue', 'notices.ts', 'screens/documents/SaveLine.vue', 'screens/inbox/underway.ts', 'screens/queries/RenameQuery.vue',
  ]
  it('of a failure says nowhere by itself that it was not done', () => {
    const src = join(__dirname, '../src')
    const names = readdirSync(src, { recursive: true, encoding: 'utf-8' }).filter((name) => /\.(ts|vue)$/.test(name))
    const words = [ // in a text of the script, and in a template
      /`[^`]*\b(?:not|no|nothing|still)\b[^`]*: \$\{(?:[\w.?]*\.)?message\}/i,
      /\b(?:not|no|nothing|still)\b[^{}"`]*:(?:<\/b>)? <SaidWords :text="(?:[\w.?]*\.)?message"/i,
    ]
    const says = (name: string) => words.some((one) => one.test(readFileSync(join(src, name), 'utf-8')))
    expect(names.filter(says).map((name) => name.replaceAll('\\', '/')).sort()).toEqual(OF_THEIR_OWN)
  })
})

it('a call that was started and can’t be followed is not said to have failed', async () => {
  await open('/l/acme/runs', { [`${AT}/started/S1`]: refused(404, 'STARTED_UNKNOWN', 'no such call', 'Look at Runs.') })
  const why = await followAt(`${AT}/started/S1`, 'S1', () => true).catch((error: unknown) => error as Failure)
  expect(why).toMatchObject({ code: 'STARTED_UNKNOWN', message: 'no such call', unsure: true })
})
