// One act has one key on every screen: what `src/acts.ts` must keep to, and every button of the
// console, as its template names its act. What registers on each page is tested in tests/pressed.test.ts.
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import lab from '../public/lab.js?raw'
import { type Act, ACTS, ALONE, HANDED, HARMS, LEVELS, MENU, SHARED, SHELL, TABLE } from '../src/acts'
import { shownKeys } from '../src/keys'
import { BROWSERS, hearing, KEY_OF_WORDS, listeners, literalsOf, registered, wordsKey, written } from './buttons'

/** All that the page is made of, but for the table of its keys. */
const SOURCES = Object.entries(import.meta.glob<string>(['../src/**/*.vue', '../src/**/*.ts', '!../src/acts.ts'], { query: '?raw', import: 'default', eager: true }))
it('writes the keys of a pin, of Global and of a level out nowhere but in the table of the keys', () => {
  const code = (text: string) => text.replace(/\/\*[^]*?\*\/|<!--[^]*?-->|\/\/.*$/gm, '')
  const written = SOURCES.filter(([, text]) => /[^:]aria-keyshortcuts="|Alt\+[.0](?!\d)|Alt \{\{/.test(code(text))).map(([name]) => name)
  expect(written).toEqual([])
})

// not `?raw`: once this file is in vitest's cache, a change of the design alone has Vite refuse it, outside console/
const design = readFileSync(join(__dirname, '../../docs/superpowers/specs/2026-12-13-toft-design.md'), 'utf-8')

/** The rows of the design's table that comes after `heading`. */
function rowsAfter(heading: string): Map<string, string> {
  const [, after = ''] = design.split(heading)
  const [table = ''] = after.slice(after.indexOf('| Act | Key |')).split('\n\n')
  return new Map(table.split('\n').slice(2).map((row) => row.split('|').map((cell) => cell.trim())).map(([, act = '', key = '']) => [act, key]))
}
/** The keys that a cell of it names, in their order. */
const keysIn = (cell: string) => [...cell.matchAll(/(?:(?:Ctrl|Alt|Shift)\+)+(?:Space|\w+|\\|\.)|\b(?:Enter|Esc|Del|Space|F\d+|[A-Z])\b|\?/g)].map(([key]) => key)
const shown = (act: Act) => shownKeys(ACTS[act]).join('+')
const once = <T>(all: T[]) => [...new Set(all)]

/** Each row of the owner's table, with the acts that it is for; none: a later ticket has it, and its
 * keys are kept free (`FREE`). */
const OWNERS: Record<string, readonly (keyof typeof TABLE)[]> = {
  'Find or do anything': ['search'], 'Quick capture': ['capture'], 'Go to a screen': ['goTo'], 'Change the level': [...LEVELS], 'All keys of this page': ['keys', 'keysToo'],
  'To the filter of a list': ['filter'], 'Walk a list': [], 'Open a row; in a tab; beside': ['open', 'openInTab', 'openBeside'], 'Tick a row': [], 'Find inside this page': ['find'],
  'Do it: run, save a form': ['doIt'], 'Run or run again, from a page': ['run'], 'Keep a version': ['keepVersion'], Rename: ['rename'], 'Trash, archive, delete': ['remove'],
  'Clear the filters': ['clearFilters'], 'Show more rows': ['showMore'], Undo: ['undo', 'undoToo'], 'Fold or open the menu': ['foldMenu'],
}
const FREE = ['ArrowDown', 'ArrowUp', 'Space']
/** Each row of the second table: its first words, and its acts. */
const OTHERS: [row: string, ...acts: (keyof typeof SHARED)[]][] = [
  ['The yes of a question', 'confirm', 'cancel'], ['The yes that Enter must not give', 'yes'], ['New;', 'add', 'useHere'], ['Edit the text', 'edit', 'intoText', 'intoLab'], ['Focus mode', 'focusMode'],
  ['More actions', 'menu'], ['Copy the link;', 'copyLink', 'copyCall', 'copyText'], ['Add a link;', 'addLink', 'tag', 'initiative', 'pin'], ['Make a task', 'makeTask'], ['Set what was picked', 'setPicked'],
  ['Restore,', 'restore'], ['Compare,', 'compare'], ['Dry run,', 'dryRun'], ['Cancel what runs,', 'stop', 'stopReading'], ['Open its run;', 'openRun', 'openInCode'],
  ['Test code;', 'test', 'check'], ['Go on with mine;', 'mine', 'other', 'discard'], ['Save as a preset', 'savePreset'], ['Previous;', 'previous', 'next', 'newest'],
  ['Show everything', 'everything'], ['Columns;', 'columns', 'view', 'pickNone'], ['Open the filters', 'showFilters'], ['Filters:', 'kind', 'type', 'status', 'stage', 'level', 'when'],
]

describe('the keys', () => {
  it('are the owner’s in his table, and the keys of what is not there yet are free', () => {
    const rows = rowsAfter('### One set of keys')
    expect([...rows.keys()]).toEqual(Object.keys(OWNERS))
    for (const [row, cell] of rows) {
      const acts = OWNERS[row] ?? []
      if (acts.length) expect(once(keysIn(cell)), row).toEqual(row === 'Change the level' ? ['Alt+1'] : acts.map(shown))
    }
    expect(LEVELS.map(shown)).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9].map((at) => `Alt+${at}`))
    expect(Object.values(OWNERS).flat().sort()).toEqual(Object.keys(TABLE).sort())
    expect(Object.values(ACTS).filter((keys) => FREE.includes(keys))).toEqual([])
  })
  it('are those of the design’s second table for what several screens have', () => {
    const rows = [...rowsAfter('The acts that several screens have')]
    expect(rows.map(([row]) => OTHERS.findIndex(([start]) => row.startsWith(start)))).toEqual(OTHERS.map((_, at) => at))
    for (const [at, [row, cell]] of rows.entries()) expect(keysIn(cell), row).toEqual(once((OTHERS[at]?.slice(1) as Act[]).map(shown)))
    expect(OTHERS.flatMap(([, ...acts]) => acts).sort()).toEqual(Object.keys(SHARED).sort())
  })
  it('of the table and of the shell do nothing else anywhere', () => {
    const theirs = new Set<string>([...Object.values(TABLE), ...Object.values(SHELL)])
    expect(Object.entries({ ...SHARED, ...ALONE, ...MENU }).filter(([, keys]) => theirs.has(keys))).toEqual([
      ['confirm', 'Enter'], ['asTask', 'Alt+T'], // the owner's: in quick capture alone, where nothing is tried again
    ])
    const [table, shell] = [Object.values(TABLE), Object.values(SHELL)]
    expect(shell.filter((keys, at) => shell.indexOf(keys) < at || (table as string[]).includes(keys))).toEqual([])
    // a row and a form are not on one view
    expect(table.filter((keys, at) => table.indexOf(keys) < at)).toEqual(['Ctrl+Enter'])
    expect(Object.entries(ACTS).filter(([, keys]) => /\bDel(ete)?\b/.test(keys)).map(([act]) => act)).toEqual(['remove'])
  })
  it('are none that the browser keeps', () => {
    // F3 is the next one found there too, and it is the page's only while the words of a search are lit
    expect(Object.entries(ACTS).filter(([, keys]) => BROWSERS.includes(keys))).toEqual([['findNext', 'F3']])
  })
  it('are a letter alone only in an open menu, before a screen’s letter, and to follow a log', () => {
    expect(Object.entries(ACTS).filter(([act, keys]) => /^[A-Z]$/.test(keys) && !(act in MENU))).toEqual([['goTo', 'G'], ['follow', 'F']])
  })
  it('that JupyterLab hands over are those that the console says it does', () => {
    const [, names = ''] = /function nameOf\([\s\S]*?\{([\s\S]*?)\n {2}\}/.exec(lab) ?? []
    const said = [...names.matchAll(/'((?:Ctrl|Alt)\+[^']+|F\d+)'/g)].map(([, keys]) => keys).sort()
    expect(once(said)).toEqual(once(HANDED.map((act) => ACTS[act] as string)).filter((keys) => !/\d$/.test(keys) || keys === 'F1').sort())
  })
})

describe('every button', () => {
  const all = written('KeyButton')
  it('has the key that its words have everywhere', () => {
    expect(all.length).toBeGreaterThan(300)
    const wrong = all.flatMap((one) => {
      const { acts } = one
      const words = literalsOf(one.words)
      // the yes of a form or a question says what it does, and is on Enter or Ctrl+Enter
      if (!acts.length || acts.some((act) => ['confirm', 'doIt', 'yes', 'cancel'].includes(act))) return []
      return words.flatMap((said) => {
        const rule = wordsKey(said)
        return rule && !acts.some((act) => ACTS[act] === rule) ? [`${one.file}: “${said}” is ${acts.join(' or ')}, not ${rule}`] : []
      })
    })
    expect(wrong).toEqual([])
  })
  it('of the table’s acts says so, so no other act is behind that key', () => {
    for (const [keys, rule] of KEY_OF_WORDS) {
      const acts = Object.keys(TABLE).filter((act) => ACTS[act as Act] === keys)
      const theirs = all.filter((one) => one.acts.some((act) => acts.includes(act)))
      expect(theirs.length, keys).toBeGreaterThan(0)
      for (const one of theirs) expect(literalsOf(one.words).some((said) => rule.test(said)), `${one.file}: “${one.words}” is on ${keys}`).toBe(true)
    }
  })
  it('that says the same has the same key', () => {
    const keysOf = new Map<string, Set<string>>()
    for (const one of all) {
      const { acts } = one
      const [act] = acts
      if (acts.length !== 1 || !act || ['confirm', 'doIt', 'yes', 'cancel'].includes(act)) continue
      for (const said of literalsOf(one.words).filter((text) => /^[A-Z]/.test(text))) keysOf.set(said, (keysOf.get(said) ?? new Set()).add(ACTS[act]))
    }
    expect([...keysOf].filter(([, keys]) => keys.size > 1).map(([said, keys]) => [said, ...keys])).toEqual([])
  })
  it('that ends, deletes, discards or replaces something is marked so', () => {
    const HARM = /^(Archive|Delete|Remove|Move to (the )?trash|Trash|Clear it|Stop$|Reset|Discard|Restore|Bring (it )?back|Unarchive|Make rev|Go on with (mine|the other)|Save mine|Uninstall|Empty|Prune|Take it back|Approve|Change |Move to |Make it: )/
    const wrong = all.filter(({ acts, words }) => acts.length && literalsOf(words).some((said) => HARM.test(said)) && !acts.some((act) => ['yes', ...HARMS].includes(act)))
    expect(wrong.map(({ acts, file, words }) => `${file}: “${words}” is ${acts.join(' or ')}`)).toEqual([])
  })
  it('that does the same as another in its file has the same key', () => {
    const plain = (code = '') => code.replace(/^\(\) => /, '').replace(/\(\)$/, '').trim()
    const does = new Map<string, string[][]>()
    const add = (file: string, run: string, acts: readonly Act[]) => { if (acts.length && run) does.set(`${file}: ${run}`, [...does.get(`${file}: ${run}`) ?? [], acts.map((act) => ACTS[act])]) }
    for (const { file, acts, props } of all) add(file, plain(/^@press="([^]*)"$/.exec(props.find((prop) => prop.startsWith('@press=')) ?? '')?.[1]), acts)
    for (const { file, acts, run } of registered()) add(file, plain(run), acts)
    expect(does.size).toBeGreaterThan(200)
    const twice = [...does].filter(([, some]) => some.some((keys, at) => some.slice(at + 1).some((other) => ![...keys, ...other].includes('Escape') && !keys.some((key) => other.includes(key)))))
    expect(twice.map(([run, some]) => [run, ...once(some.flat())])).toEqual([
      ['components/NoticeBar.vue: undo', 'Ctrl+Z', 'Alt+Z'], // the owner's table has two for it, and for F1
      ['screens/initiatives/InitiativePage.vue: archive', 'Alt+W', 'Delete'], // the one brings it back
      ['shell/KeysHelp.vue: toggle', 'F1', '?'],
    ])
  })
})

/** Who hears a key besides `useKey`, and what holds it to the set. */
const HEARS: Record<string, string> = {
  'keys.ts': 'the keyboard of all pages', 'rows.ts': 'the rows of every list (`usePartKeys`)',
  'screens/review/ReviewPage.vue': 'the key of a row that opens it beside, which `rows.ts` says: here the focus stays',
  'public/lab.js': 'JupyterLab’s page hands over what HANDED names: tests/lab.test.ts', 'screens/notebooks/frames.ts': 'and this presses it here',
  'screens/inbox/CaptureForm.vue': 'its text, which it is a part for (`usePartKeys`)',
  'editor/editor.ts': 'a text: tests/inside.test.ts reads its keymaps', 'editor/box.ts': 'a text', 'editor/links.ts': 'a text',
  'editor/near.ts': 'a text', 'editor/cells.ts': 'a text', 'editor/menu.ts': 'a text', 'editor/offers.ts': 'a text', 'editor/linknames.ts': 'a text', 'editor/peek.ts': 'a text', 'editor/lit.ts': 'a text',
  'editor/held.ts': 'a text: it only leaves out what repeats',
  'components/DataGrid.vue': 'a part (`usePartKeys`): tests/inside.test.ts presses every key in it', 'components/PopList.vue': 'a part', 'shell/SideNav.vue': 'a part', 'shell/QuickLists.vue': 'the lines of that part', 'graph/GraphPicture.vue': 'a part', 'screens/pipelines/StepDiagram.vue': 'a part', 'screens/tasks/TaskBoard.vue': 'a part',
  'screens/schedule/WeekGrid.vue': 'a part', 'screens/schedule/MonthGrid.vue': 'a part', 'screens/daily/LogMonth.vue': 'a part', 'screens/schedule/SetAside.vue': 'a part', 'screens/runs/RunLog.vue': 'a part',
}
it('a key is heard by `keys.ts`, by a part of a page that says its keys, and by a field its Enter, Esc and arrows', () => {
  const found = hearing()
  expect([...found].filter(([file]) => !HEARS[file])).toEqual([])
  expect(Object.keys(HEARS).filter((file) => !found.has(file))).toEqual([])
})
it('and listened to for a whole page five times: before what has the focus takes a key and after it, and thrice for the rows of lists', () => {
  expect(listeners()).toEqual({
    'keys.ts': ["window.addEventListener('keydown', pressed)", "window.addEventListener('keydown', heard, true)"],
    'rows.ts': ["for (const kind of ['keydown', 'pointerdown']) document.addEventListener(kind, acted)", "document.addEventListener('keydown', pressed)", "document.addEventListener('keydown', tooEarly, true)"],
  })
})
