// Every act that has a key, and its one key. A button names its act (`<KeyButton act="rename">`) and
// has the key from here, so no screen can give an act a second one. What the keys must keep to is in
// tests/acts.test.ts: read that before you add one.

const LEVELS = Object.fromEntries(Array.from({ length: 9 }, (_, at) => [`level${at + 1}`, `Alt+${at + 1}`])) as Record<`level${1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9}`, string>

/** The design's table "One set of keys", which is the owner's. None of these keys does anything else. */
export const TABLE = {
  search: 'Ctrl+K', // find or do anything
  capture: 'Ctrl+Shift+Space',
  ...LEVELS,
  keys: 'F1', // the sheet; `?` opens it too, by what is typed (`keys.ts`)
  filter: 'Alt+Q',
  open: 'Enter', openInTab: 'Ctrl+Enter', openBeside: 'Alt+Enter', // a row
  doIt: 'Ctrl+Enter', // run it, save the form
  run: 'Alt+R', // run it or run it again, from a page
  keepVersion: 'Ctrl+S',
  rename: 'F2',
  remove: 'Delete', // to the trash, archive, delete: a question or an Undo comes after it
  clearFilters: 'Alt+X',
  showMore: 'Alt+M',
  undo: 'Ctrl+Z', undoToo: 'Alt+Z',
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
  menu: 'Alt+U',
  copyLink: 'Alt+C', copyCall: 'Alt+G', copyText: 'Alt+Y',
  addLink: 'Alt+L', tag: 'Alt+G', initiative: 'Alt+N', pin: 'Alt+P',
  setPicked: 'Alt+K', // the kind, the stage or the fields that were picked beside the button
  restore: 'Alt+W', // out of the trash or the archive, or an older one made the latest
  compare: 'Alt+W',
  dryRun: 'Alt+W', // what would it do?
  stop: 'Alt+C', // a call that runs, a cursor that is open
  openRun: 'Alt+O', openInCode: 'Alt+O',
  test: 'Alt+S', check: 'Alt+K',
  mine: 'Alt+Y', other: 'Alt+N', discard: 'Alt+L', // what was typed here, and what was kept meanwhile
  savePreset: 'Alt+P',
  previous: 'Alt+P', next: 'Alt+F', newest: 'Alt+N',
  everything: 'Alt+E',
  columns: 'Alt+O', view: 'Alt+B', pickNone: 'Alt+C',
  kind: 'Alt+K', type: 'Alt+Y', status: 'Alt+U', stage: 'Alt+S', level: 'Alt+L', when: 'Alt+W',
} as const

/** What one screen has alone. */
export const ALONE = {
  // documents and designs
  versions: 'Alt+S', backlinks: 'Alt+B', links: 'Alt+L', graphPanel: 'Alt+O', checklist: 'Alt+F',
  markVersion: 'Alt+W', project: 'Alt+Y', template: 'Alt+K', title: 'Alt+N',
  questionsAsTasks: 'Alt+O', bringOwn: 'Alt+P', takeBack: 'Alt+B', besideIt: 'Alt+B',
  // the daily log
  today: 'Alt+O', carry: 'Alt+C', leaveThem: 'Alt+L',
  // the graph
  intoGraph: 'Alt+G', steps: 'Alt+S', unlinked: 'Alt+W', neighbours: 'Alt+N',
  zoomOut: 'Alt+O', zoomIn: 'Alt+P', fit: 'Alt+F',
  // artifacts
  broken: 'Alt+B', saveView: 'Alt+E', supersede: 'Alt+S',
  // runs
  runsIn: 'Alt+P', module: 'Alt+L', environment: 'Alt+N', startedFrom: 'Alt+O', childRuns: 'Alt+K',
  undoRun: 'Alt+U', earlier: 'Alt+E', follow: 'F',
  startOver: 'Alt+E', options: 'Alt+O',
  // tools, search
  safety: 'Alt+W', subject: 'Alt+S', sort: 'Alt+N', allResults: 'Alt+S',
  // tasks
  due: 'Alt+U', finish: 'Alt+K',
  // files
  saveCopy: 'Alt+S', source: 'Alt+O', intoPreview: 'Alt+P', wide: 'Alt+W', giveFile: 'Alt+F',
  pickFiles: 'Alt+F', path: 'Alt+P',
  // lakes, queries, pipelines
  summarize: 'Alt+S', setContract: 'Alt+S', openBad: 'Alt+O',
  // projects and runtimes
  lint: 'Alt+L', format: 'Alt+F', build: 'Alt+B', reset: 'Alt+W', approve: 'Alt+K',
  install: 'Alt+P', uninstall: 'Alt+U', downloadAhead: 'Alt+L',
  // JupyterLab
  startLab: 'Alt+S', stopLab: 'Alt+P',
  // storage
  mark: 'Alt+K', copyIn: 'Alt+P', classification: 'Alt+C', countAgain: 'Alt+S',
  backUp: 'Alt+B', prune: 'Alt+P', emptyTrash: 'Alt+E',
  // the vault, promote
  giveSecret: 'Alt+S', copySecret: 'Alt+C',
  scan: 'Alt+S', promote: 'Alt+P', leaveOut: 'Alt+L',
} as const

/** In a menu that is open, and only then: a letter alone. */
export const MENU = {
  syncVenv: 'S', lock: 'L', outdated: 'O', addPackage: 'A', removePackage: 'R', upgradePackages: 'U',
  pinPython: 'P', contextPackage: 'C', uvCommand: 'V',
} as const

export const ACTS = { ...TABLE, ...SHELL, ...SHARED, ...ALONE, ...MENU }
export type Act = keyof typeof ACTS
