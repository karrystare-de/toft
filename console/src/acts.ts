// Every act that has a key, and its one key. A button names its act (`<KeyButton act="rename">`) and
// has the key from here, so no screen can give an act a second one. What the keys must keep to is in
// tests/acts.test.ts: read that before you add one.

type OfLevel = `level${1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9}`
/** The acts that go to the first nine levels, in their order. */
export const LEVELS: readonly OfLevel[] = ['level1', 'level2', 'level3', 'level4', 'level5', 'level6', 'level7', 'level8', 'level9']

/** The design's table "One set of keys", which is the owner's. None of these keys does anything else. */
export const TABLE = {
  search: 'Ctrl+K', // find or do anything
  capture: 'Ctrl+Shift+Space',
  goTo: 'G', // then the letter of a screen, which stands in `screens.ts`
  ...Object.fromEntries(LEVELS.map((act, at) => [act, `Alt+${at + 1}`])) as Record<OfLevel, string>,
  keys: 'F1', keysToo: '?', // the sheet. `?` is by what is typed, wherever the key is
  filter: 'Alt+Q',
  find: 'Ctrl+F', // in the text of the page; on a page without one it is the browser's own
  open: 'Enter', openInTab: 'Ctrl+Enter', openBeside: 'Alt+Enter', // a row
  doIt: 'Ctrl+Enter', // run it, save the form
  run: 'Alt+R', // run it or run it again, from a page
  keepVersion: 'Ctrl+S',
  rename: 'F2',
  remove: 'Delete', // to the trash, archive, delete: a question or an Undo comes after it
  clearFilters: 'Alt+X',
  showMore: 'Alt+M',
  undo: 'Ctrl+Z', undoToo: 'Alt+Z',
  foldMenu: 'Ctrl+\\', // also inside a text
} as const

/** The console's own, on every page. No page takes one of them. */
export const SHELL = {
  global: 'Alt+0',
  back: 'Alt+ArrowLeft', forward: 'Alt+ArrowRight',
  newTab: 'Alt+A', beside: 'Alt+J', otherSide: 'Alt+V',
  tabBefore: 'Alt+PageUp', nextTab: 'Alt+PageDown',
  closeTab: 'Alt+End', // not Alt+Del: a thumb that leaves Alt too soon would trash what the tab shows
  tryAgain: 'Alt+T',
  noticeAct: 'Alt+D', hideNotice: 'Alt+H',
} as const

/** What several screens have, and the design's second table names. */
export const SHARED = {
  confirm: 'Enter', // the yes of a question, and of a form of one line
  yes: 'Alt+Y', // the yes to a question that Enter must not answer
  cancel: 'Escape',
  add: 'Alt+N', useHere: 'Alt+N', // a new one, and a copy of Personal's here
  edit: 'Alt+E', intoText: 'Alt+E', intoLab: 'Alt+E',
  focusMode: 'F8', // a text alone on the window, and back; also inside the text
  menu: 'Alt+U',
  copyLink: 'Alt+C', copyCall: 'Alt+G', copyText: 'Alt+Y',
  addLink: 'Alt+L', tag: 'Alt+G', initiative: 'Alt+N', pin: 'Alt+.',
  makeTask: 'Alt+F', // about the run, the table, the query or the document that the page shows
  setPicked: 'Alt+K', // the kind, the stage or the fields that were picked beside the button
  restore: 'Alt+W', // out of the trash or the archive, or an older one made the latest
  compare: 'Alt+W',
  dryRun: 'Alt+W', // what would it do?
  stop: 'Alt+C', // what runs, once the question is answered
  stopReading: 'Alt+C', // what loses nothing by it, at once: a job that looks through a table, a cursor, a kit's zip
  openRun: 'Alt+O', openInCode: 'Alt+O',
  test: 'Alt+S', check: 'Alt+K',
  mine: 'Alt+Y', other: 'Alt+N', discard: 'Alt+L', // what was typed here, and what was kept meanwhile
  savePreset: 'Alt+P',
  previous: 'Alt+P', next: 'Alt+F', newest: 'Alt+N',
  everything: 'Alt+E',
  columns: 'Alt+O', view: 'Alt+B', pickNone: 'Alt+C',
  showFilters: 'Alt+F', // where they stand behind a button
  kind: 'Alt+K', type: 'Alt+Y', status: 'Alt+U', stage: 'Alt+S', level: 'Alt+L', when: 'Alt+W',
} as const

/** What one screen has alone. */
export const ALONE = {
  // documents and designs
  versions: 'Alt+S', backlinks: 'Alt+B', links: 'Alt+L', graphPanel: 'Alt+O', checklist: 'Alt+F',
  unlinkedPanel: 'Alt+B', // from the backlinks, whose key it is until they show: the two are a pair
  markVersion: 'Alt+W', project: 'Alt+Y', template: 'Alt+K', title: 'Alt+N',
  addSection: 'Alt+S', addField: 'Alt+F', // to a template
  questionsAsTasks: 'Alt+O', bringOwn: 'Alt+P', besideIt: 'Alt+B',
  findNext: 'F3', findBack: 'Shift+F3', // of the words that a text was found by, while they are lit: as in the browser
  // the daily log
  today: 'Alt+O', goToDay: 'Alt+G', carry: 'Alt+C', leaveThem: 'Alt+L', lookAgain: 'Alt+L', // one takes the other back
  // the graph
  intoGraph: 'Alt+G', steps: 'Alt+S', unlinked: 'Alt+W', neighbours: 'Alt+N',
  zoomOut: 'Alt+O', zoomIn: 'Alt+P', fit: 'Alt+B',
  // artifacts
  broken: 'Alt+B', saveView: 'Alt+E', supersede: 'Alt+S',
  // runs
  runsIn: 'Alt+P', module: 'Alt+L', environment: 'Alt+N', startedFrom: 'Alt+O', childRuns: 'Alt+K',
  earlier: 'Alt+E', follow: 'F', options: 'Alt+O',
  // tools, search
  safety: 'Alt+W', subject: 'Alt+S', sort: 'Alt+N', allResults: 'Alt+S',
  getZip: 'Alt+B', // a kit for another computer: on its page, on its line in the list, and on that of a zip there
  // tasks
  due: 'Alt+U', finish: 'Alt+K',
  intoNext: 'Alt+F', tomorrow: 'Alt+O', giveDay: 'Alt+G', // to what is late or due today, and there
  drop: 'Alt+L', // in the weekly review: a task that nobody will do
  newProfile: 'Alt+P', newLake: 'Alt+L', fromPersonal: 'Alt+G', dismiss: 'Alt+W', showAgain: 'Alt+S', // the first things of a new tenant
  copyUpdate: 'Alt+B', // of the day or a week: lines for others, in a box that asks which
  // the schedule: of the entry that has the focus, else of the next one
  join: 'Alt+C', intoNotes: 'Alt+E', importFile: 'Alt+S',
  // files
  saveCopy: 'Alt+S', source: 'Alt+O', intoPreview: 'Alt+E', wide: 'Alt+W', giveFile: 'Alt+F',
  pickFiles: 'Alt+F', path: 'Alt+P',
  // lakes, queries, pipelines
  copyNames: 'Alt+B', saveRows: 'Alt+S', // of the rows that a page shows
  rowsAndBack: 'F6', summarize: 'Alt+S', setContract: 'Alt+S', openBad: 'Alt+O',
  fromQuery: 'Alt+S', fromFile: 'Alt+F', // what a new pipeline reads
  runOn: 'Alt+P', openForm: 'Alt+G', askAgain: 'Alt+W', // the Scratch page's
  loadNames: 'Alt+K', // of a profile's tables, for a SQL box; not Alt+L, which discards a query's edit
  queryIt: 'Alt+N', // a new statement there, from a lake's table
  // projects and runtimes
  lint: 'Alt+L', reset: 'Alt+W', approve: 'Alt+K',
  install: 'Alt+P', downloadAhead: 'Alt+L',
  // JupyterLab
  startLab: 'Alt+S', stopLab: 'Alt+P',
  // storage
  mark: 'Alt+K', copyIn: 'Alt+P', classification: 'Alt+C', countAgain: 'Alt+S',
  backUp: 'Alt+B',
  // quick capture: what it is to be, each by its letter. Alt+T makes a note a task: the one key of the
  // shell that a dialog has for something else. An idea has no Alt+I, which Edge keeps in a text
  asNote: 'Alt+N', asTask: 'Alt+T', asIdea: 'Alt+E', asLink: 'Alt+L', asFile: 'Alt+F', asLog: 'Alt+G',
  keepOpen: 'Alt+K', about: 'Alt+B', // whether it is linked to what the page is about
  // the inbox
  fileIt: 'Alt+S', sortAll: 'Alt+G',
  // the vault, promote
  giveSecret: 'Alt+S', copySecret: 'Alt+P', // not Alt+C: who copies a link everywhere else pastes it next
  scan: 'Alt+S', leaveOut: 'Alt+L',
} as const

/** In a menu that is open, and only then: a letter alone. */
export const MENU = {
  syncVenv: 'S', lock: 'L', outdated: 'O', addPackage: 'A', removePackage: 'R', upgradePackages: 'U',
  pinPython: 'P', contextPackage: 'C', uvCommand: 'V',
} as const

/** Those that JupyterLab's page hands over while it has the keyboard (`public/lab.js`); every other key
 * is its own there. */
export const HANDED = ['search', 'capture', ...LEVELS, 'keys', 'intoLab'] as const satisfies readonly (keyof typeof ACTS)[]

/** Those that end, delete, discard or replace something. A letter is another act's on another page, and
 * a hand that is used to that one presses it here: so one press of these asks, or leaves an Undo. What
 * does neither has no key: empty the trash, prune backups, uninstall, undo a run on its page, format or
 * build a project (its dist/ keeps no file that a new one takes the name of). */
export const HARMS = [
  'remove', 'stop', 'restore', 'mine', 'other', 'discard', 'setPicked', 'carry', 'reset', 'stopLab',
  'approve', 'removePackage', 'tomorrow', 'drop', 'dismiss',
] as const satisfies readonly (keyof typeof ACTS)[]

export const ACTS = { ...TABLE, ...SHELL, ...SHARED, ...ALONE, ...MENU }
export type Act = keyof typeof ACTS
