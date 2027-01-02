// What each key does at one press, on every page of the console and in what opens there. The keys are
// the pages' own registrations, and the last test holds them to the sources, both ways: a button that a
// page has only after something was done gets a line in `FURTHER` (states.ts), or nobody saw it. That a
// key is registered at all, acts.test.ts reads. A harm under a yes with no question is seen by neither.
import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, expect, it, vi } from 'vitest'
import { type Act, ACTS, HARMS } from '../src/acts'
import type * as Forms from '../src/forms'
import type * as Keys from '../src/keys'
import { shownKeys } from '../src/keys'
import { meant } from '../src/letters'
import { onTop } from '../src/modal'
import { addresses } from './addresses'
import { formOf, REAL } from './answers'
import { filesWith, registered, saysOf, SOURCES, wordsKey, written } from './buttons'
import { type Answers, later, open, settled, type ShownPage, undoneBy } from './page'
import { FURTHER, leave, type State } from './states'
import { forms, live, seen } from './watched'

vi.mock('../src/keys', async (original) => (await import('./watched')).watching(await original<typeof Keys>()))
vi.mock('../src/forms', async (original) => (await import('./watched')).watchingForms(await original<typeof Forms>()))

const STATES: State[] = [...addresses.map((one) => ({ ...one, name: one.address, go: () => undefined })), ...FURTHER]
/** Those that start or write something at one press, with no question and no Undo: why each may. By
 * its file, as the same act elsewhere may do more. */
const AT_ONCE: Record<string, string> = {
  'screens/daily/CarryBox.vue leaveThem': '“Look again” brings them back',
  'screens/documents/UnkeptBox.vue add': 'a new one is made beside what there is',
  'screens/inbox/SortCard.vue dryRun': 'it changes nothing',
  'screens/lakes/ColumnsTab.vue summarize': 'it reads',
  'screens/lakes/ContractTab.vue check': 'it reads',
  'screens/lakes/TablePage.vue check': 'it reads',
  'screens/notebooks/NotebooksPage.vue openInCode': 'it opens a window',
  'screens/notebooks/NotebooksPage.vue startLab': 'it writes nothing, and “Stop” ends it',
  'screens/pipelines/PipelinesPage.vue add': 'it starts JupyterLab, where one is made',
  'screens/projects/ActionsCard.vue lint': 'it reads',
  'screens/projects/ActionsCard.vue run': 'Alt+R only runs, and its button says what',
  'screens/projects/ProjectPage.vue openInCode': 'it opens a window',
  'screens/queries/NamesOf.vue loadNames': 'it reads names alone, and the server has it ask before production',
  'screens/queries/NamesOf.vue stopReading': 'it ends a read, and the names from before stay',
  'screens/runtimes/RuntimePage.vue run': 'it reads',
  'screens/runtimes/RuntimesPage.vue run': 'it reads',
  'screens/runs/RunPage.vue run': 'a call that loses something is asked about first',
  'screens/storage/DoctorPage.vue run': 'it reads',
  'screens/search/RunForm.vue dryRun': 'it changes nothing',
  'screens/tasks/TaskTable.vue dryRun': 'it changes nothing',
  'screens/storage/SizesNote.vue countAgain': 'it reads',
  'screens/tools/ToolsPage.vue getZip': 'a zip is made beside what there is, and toft drops it after 7 days',
  'screens/tools/RowMenu.vue getZip': 'as on its line',
  'screens/tools/ZipCard.vue getZip': 'as in the list',
  'screens/tools/ZipGoing.vue stopReading': 'what came stays, and the zip can be asked for again',
  'screens/tools/ZipSteps.vue stopReading': 'what came stays, and the zip can be asked for again',
  'screens/vault/ProfilePage.vue check': 'it reads',
  'screens/vault/SecretCard.vue copySecret': 'it writes the clipboard, for half a minute',
}
/** What the server says where no state has a word on it: it takes each change, and can take it back. */
const SAYS: [asked: RegExp, answer: Answers[string]][] = [
  [/^POST .*\/pages\/(un)?pin$/, () => ({ name: 'sales', place: 1, ...undoneBy() })],
  [/^POST .*\/start$/, { problems: [], asks: [], started: 'Z', warnings: [] }],
  [/^POST .*\/zips$/, { started: 'ZIP', warnings: [] }],
  [/^\/api\/.*\/started\/ZIP$/, REAL.zips.made],
  [/^\/api\/.*\/started\/(Z|undefined)?$/, () => ({ ended: true, run_id: 'RZ', status: 'success', report: { cleared: true }, errors: [], warnings: [], ...undoneBy() })],
  [/^\/api\/levels\/acme\/commands\/[\w.]+$/, formOf('storage.trash')],
  [/^POST .*\/commands\/[\w.]+\/command$/, REAL.command],
  [/^\/api\/.*\/projects\/form$/, REAL.projects.form],
  [/^POST .*\/(start|rerun|run)\/days$/, { today: '2026-12-22', now: '2026-12-22', dates: [{ name: 'day', word: '@yesterday', day: '2026-12-21' }] }],
  [/^POST .*\/queries\/.*\/draft$/, REAL.queries.typed.drafted],
  [/^POST .*\/daily\/carry$/, () => ({ ...REAL.daily.carried, ...undoneBy() })],
  [/^POST .*\/add_sections$/, () => ({ ...REAL.documents.missing, ...undoneBy() })],
  [/^POST .*\/make_task$/, () => ({ ...REAL.in_text.task_made, ...undoneBy() })],
  [/^POST .*\/tasks\/status$/, () => ({ ...REAL.tasks.done, ...undoneBy() })],
  [/^POST .*\/tasks\/[^/]+\/update$/, () => ({ ...REAL.tasks.renamed, ...undoneBy() })],
  [/^POST .*\/vault\/.*\/copy$/, REAL.vault.copied],
  [/^POST .*\/(?!undo$|seen$|draft$|binds$)[^/]+$/, () => undoneBy()],
]
/** What was sent and taken, but for what only looks, or keeps what is typed or how a screen was left. */
const taken: string[] = []
const LOOKS =
  /\/(visit|seen|draft|place|aside|binds|look|plan|facts|remember|left|command|days|scan|next|end|line|worked)$|\/screens\//

afterEach(() => { live.clear(); leave() })

/** The page in this state, once a second change need not wait for the first. */
async function there(state: State): Promise<ShownPage> {
  live.clear()
  leave()
  const page = await open(state.address, typeof state.answers === 'function' ? state.answers() : state.answers, state.typed)
  const { answers } = page
  Object.defineProperty(page, 'answers', { value: new Proxy(answers, { get: (_, name: string) => answers[name] ?? SAYS.find(([asked]) => asked.test(name))?.[1] }) })
  const { fetch } = globalThis
  vi.stubGlobal('fetch', async (path: string, init: RequestInit = {}) => {
    const answer = await fetch(path, init)
    if (init.method === 'POST' && answer.ok && !LOOKS.test(path)) taken.push(path)
    return answer
  })
  await vi.dynamicImportSettled()
  await settled()
  await state.go(page)
  await later(500)
  expect(page.threw(), state.name).toBeNull()
  return page
}
/** The buttons that can be reached: those of the box on top, when one is open. */
const buttonsOf = (page: ShownPage) => page.all<HTMLButtonElement>('button').filter((one) => !one.closest('header, nav') && (!onTop.value || onTop.value.contains(one)))
const asked = (page: ShownPage) => page.all('[role=alertdialog], dialog').length
const undos = (page: ShownPage) => page.all('.notice').filter((one) => one.textContent?.includes('Undo')).map((one) => one.textContent).join()
/** What came of a press: a question, a form or an Undo; or else what the server took all the same. */
async function pressed(page: ShownPage, press: () => Promise<void>): Promise<'asks' | 'undo' | 'nothing' | 'at once'> {
  const [open, had] = [asked(page), undos(page)]
  taken.length = 0
  await press()
  await later(500)
  if (asked(page) > open) return 'asks'
  if (undos(page) && undos(page) !== had) return 'undo'
  return taken.length ? 'at once' : 'nothing'
}
const isHarm = (act: Act) => HARMS.some((one) => one === act)
/** A question's own yes and no, and a form's: the button says what it does, whatever that is. */
const ANSWERS: readonly Act[] = ['confirm', 'doIt', 'yes', 'cancel', 'open']
const been = new Set<State>()
const came = new Map<string, Set<string>>()
/** Each button that was drawn: its key, and what it says. */
const drawn = new Set<string>()
/** The small forms that were there, each by where it keeps what is typed in it: what its reader reads over it,
 * or on its button when it has no head, and the files that have one. */
const readOn = new Map<string, Set<string>>()
/** A line of a page that doesn't say what it is `of`, and the screens that it was on. */
const ofNothing = new Map<string, Set<string>>()
const formNames = new Set<string>()
const formFiles = new Set<string>()
/** What a button says, or a key with no button: the keys that say so. */
const keysOf = new Map<string, Set<string>>()

it.each(STATES)('$name: a key that ends or replaces something asks, or leaves an Undo', { timeout: 30_000 }, async (state) => {
  let page = await there(state)
  /** Each of those here, and the button that brings it. */
  const harms = new Map<string, string | null>()
  const wrong: string[] = []
  const look = (by: string | null) => {
    for (const { file, act, can, button, does } of live) {
      const one = button?.()
      const [says, key] = [one ? saysOf(one) : does?.() ?? '', ACTS[act]]
      // what a notice offers is on the notice's key, whatever it is
      if (![...ANSWERS, 'undoToo', 'keysToo', 'noticeAct'].includes(act) && says) keysOf.set(says, (keysOf.get(says) ?? new Set()).add(key))
      if (!one || onTop.value && !onTop.value.contains(one)) continue
      const rule = wordsKey(says)
      drawn.add(`${shownKeys(key).join('+')} ${says}`)
      if (!ANSWERS.includes(act) && (rule ?? key) !== key) wrong.push(`“${says}” is on ${key}, not on ${rule}`)
      if (isHarm(act) && can() && !harms.has(`${file} ${act}`)) harms.set(`${file} ${act}`, by)
    }
  }
  const lookAtForms = () => {
    for (const { file, address, at } of forms) {
      formFiles.add(file)
      const [, name, of] = JSON.parse(address) as [unknown, unknown, unknown]
      formNames.add(String(name))
      const head = at()?.closest('dialog')?.getAttribute('aria-label')?.replace(/\d+/g, 'N').replace(/^Dry run/, 'Run') // the run after a dry one has what was typed for that
      const does = [...at()?.querySelectorAll<HTMLButtonElement>('button.main') ?? []].map(saysOf).join()
      // a line of a page says only on its button what it is for: whatever it is about, that is one thing
      const its = head ? address : JSON.stringify((JSON.parse(address) as unknown[]).slice(0, 2))
      readOn.set(its, (readOn.get(its) ?? new Set()).add(head ?? does))
      if (!head && !of) ofNothing.set(its, (ofNothing.get(its) ?? new Set()).add(location.pathname.split('/')[3] ?? ''))
    }
  }
  look(null)
  lookAtForms()
  const at = location.pathname + location.search
  for (const says of new Set(buttonsOf(page).map(saysOf))) {
    const button = buttonsOf(page).find((one) => saysOf(one) === says)
    if (!button) continue // it went with one before it
    const { act, file } = [...live].find((one) => one.button?.() === button) ?? {}
    const how = await pressed(page, () => page.click(button))
    expect(page.threw(), says).toBeNull()
    if (act && how === 'at once' && !ANSWERS.includes(act) && !AT_ONCE[`${file} ${act}`]) wrong.push(`“${says}” (${file} ${act}) sends at once: ${taken.join()}`)
    look(says)
    lookAtForms()
    if (location.pathname + location.search !== at) page = await there(state)
    else if (onTop.value || page.all('.menu').length) await page.press('Escape')
  }
  for (const [one, by] of harms) {
    page = await there(state)
    const opener = buttonsOf(page).find((button) => saysOf(button) === by)
    if (opener) await page.click(opener)
    meant() // the reader left the field that the state may have typed in
    const how = await pressed(page, () => page.press(ACTS[one.split(' ')[1] as Act], document.body))
    expect(how, `${one}, after “${by}”`).not.toBe('at once')
    came.set(one, (came.get(one) ?? new Set()).add(how))
  }
  expect([...new Set(wrong)]).toEqual([])
  been.add(state)
})

it('what says the same has the same key on every page', () => {
  expect(been.size, 'the tests above').toBe(STATES.length)
  expect([...keysOf].filter(([, keys]) => keys.size > 1).map(([says, keys]) => [says, ...keys])).toEqual([])
})
it('each button and each key of the sources was there, and each that ends something was pressed', () => {
  expect(been.size, 'the tests above, each of which opens a page').toBe(STATES.length)
  const wants = new Set([...written('KeyButton', 'ChoiceRow', 'CheckRow'), ...registered()].flatMap(({ file, acts }) => acts.map((act) => `${file} ${act}`)))
  expect(wants.size).toBeGreaterThan(300)
  expect([...wants].filter((one) => !seen.has(one))).toEqual([])
  expect([...seen].filter((one) => !wants.has(one)), 'on a page, and not read in its source').toEqual([])
  expect(Object.keys(ACTS).filter((act) => ![...seen].some((one) => one.endsWith(` ${act}`)))).toEqual([])
  const did = (one: string) => came.get(one)?.has('asks') || came.get(one)?.has('undo')
  expect([...wants].filter((one) => isHarm(one.split(' ')[1] as Act) && !did(one))).toEqual([])
})

it('two small forms, or one that is opened in two ways, keep what is typed at two addresses', () => {
  expect(been.size, 'the tests above').toBe(STATES.length)
  expect([...readOn].filter(([, says]) => says.size > 1).map(([at, says]) => [at, ...says])).toEqual([])
  expect([...readOn.values()].flatMap((says) => [...says])).toEqual(expect.arrayContaining(['Re-run artifacts.describe', 'Change and run artifacts.describe again', 'New scope', 'New project in acme', 'Rename', 'Restore', 'Restore as this']))
  expect([...ofNothing].filter(([, screens]) => screens.size > 1).map(([at, screens]) => [at, ...screens]), 'it says what it is `of`').toEqual([])
  const NOT_SEEN = 'nobody saw it: a state in FURTHER shows it, also one that is behind a menu'
  expect(filesWith(/\buseForm(<\w+>)?\(/).filter((file) => !formFiles.has(file)), NOT_SEEN).toEqual([])
  const named = Object.values(SOURCES).filter((source) => !/\buseDrafted\b/.test(source)).flatMap((source) => [...source.matchAll(/\bform(?:=|: )["']([a-z]\w*[. ][\w .]+)["']/g)].map(([, name = '']) => name))
  expect(named.length).toBeGreaterThan(15)
  expect(named.filter((name) => !formNames.has(name)), NOT_SEEN).toEqual([])
})

/** Every README, but those of what is installed: the page's own, the one for who builds a screen, and the
 * modules', which name a button of their page here and there. Not `?raw`: see acts.test.ts. */
const ROOT = join(__dirname, '../..')
const READMES = ['README.md', 'console/README.md', ...['src/toft', 'plugins', 'toolkit'].flatMap((folder) => readdirSync(join(ROOT, folder), { recursive: true, encoding: 'utf-8' })
  .filter((path) => /(^|[\\/])README\.md$/.test(path) && !/node_modules|\.venv/.test(path)).map((path) => `${folder}/${path.replaceAll('\\', '/')}`))]
  .map((path) => ({ path, text: readFileSync(join(ROOT, path), 'utf-8').replace(/\s+/g, ' ') }))
const NAMED = /\*\*([^*]+)\*\* \(((?:`[^`]+`\+?)+)[);,]/g
it('a button that a README names with its key has that key', () => {
  expect(been.size, 'the tests above').toBe(STATES.length)
  const all = new Set(Object.values(ACTS).map((keys) => shownKeys(keys).join('+')))
  const named = READMES.flatMap(({ text }) => [...text.matchAll(NAMED)]
    .map(([, says = '', keys = '']) => ({ says: says.replace(/…$/, ''), keys: keys.replaceAll('`', '') })).filter(({ keys }) => all.has(keys)))
  expect(named.length).toBeGreaterThan(50)
  const plain = (said: string) => said.replace(/’/g, '\'')
  const wrong = named.filter(({ says, keys }) => ![...drawn].some((one) => plain(one).startsWith(`${keys} ${plain(says)}`)))
  expect(wrong.map(({ says, keys }) => `${says} is on ${[...new Set([...drawn].filter((one) => one.includes(` ${says}`)).map((one) => one.split(' ')[0]))].join(' or ') || 'no button'}, not on ${keys}`)).toEqual([])
})
it('no other README names a key of a page but beside its button, so that the test above reads it', () => {
  // the capture window is no page, and its keys are its own: tests/unit/capture/test_words.py holds its README to them
  const others = READMES.filter(({ path }) => !/console\/README\.md$/.test(path) && path !== 'src/toft/capture/README.md')
  expect(others.length).toBeGreaterThan(15)
  const left = others.flatMap(({ path, text }) => [...text.replace(NAMED, '').matchAll(/`?\b(Alt|F(?:[1-9]|1[0-2]))\b`?(\s?\+\s?`?[^\s`,.;)]+)?/g)].map(([keys]) => `${path}: ${keys}`))
  expect(left).toEqual([])
})
