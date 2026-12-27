// What each screen keeps of how it is left ("What the screen review settled"): these two tables alone
// say it. A screen that is in neither fails a test (`tests/keeps.test.ts`), and so does one of its
// filters that is in none of the four lists.
//
// The page of one thing (a run, a task, a table) keeps nothing, whatever tab of it is open or what is
// folded on it: it is of that thing alone, and the next one opened there is another.
import type { Choice } from './components/ChoiceRow.vue'
import { labelOf } from './levels'
import { openedBy, STARTED } from './screens/runs/filters'
import { statusLabel } from './status'
import { inWords, visible } from './text'

/** What a value is called. By its value: every one that the page has, so that another one is of an older
 * toft and is `lapsed`. Else what makes it words, in `level`. '' takes nothing away. `named`: it is an
 * id, and the server knows the name of its thing. */
type Says = Record<string, string> | ((value: string, level: string) => string) | 'named'
export interface Keeps {
  /** Kept, and each takes rows away: the page says so as it opens with one ("Opened as you left it"),
   * by the name that is given here, and "Clear filters" takes it back. */
  hides: Record<string, string | readonly [name: string, says: Says]>
  /** Kept, and takes nothing away: an order, a view, or what shows more. "Clear filters" leaves it. */
  looks?: readonly string[]
  /** Not kept, as only a link or a saved view sets it: "Clear filters" takes it back. */
  links?: readonly string[]
  /** Not kept and no filter: where in the screen its reader is. */
  places?: readonly string[]
}

const choices = (all: readonly Choice[]): Says => Object.fromEntries(all.map(({ value, label }) => [value, label]))
const none = (value: string): string => (value === '-' ? 'none' : visible(value))
const level: readonly [string, Says] = ['Level', (value, own) => visible(value === 'personal' ? 'Personal' : labelOf(own))]
const tags: readonly [string, Says] = ['Tag', visible]
const kind: readonly [string, Says] = ['Kind', visible]
/** Of what is found among those in use: `all` takes nothing away. */
const status: readonly [string, Says] = ['Status', { archived: 'Archived', superseded: 'Superseded', all: '', trashed: 'In the trash' }]
const unsorted: readonly [string, Says] = ['Kind or tags', { true: 'missing' }]
const personals: readonly [string, Says] = ['Personal’s', { no: 'left out' }]

/** By the address of the page after its level. */
export const KEEPS: Record<string, Keeps> = {
  runs: {
    hides: {
      started: ['Started', choices(STARTED)], status: ['Status', statusLabel], runtime: ['Runs in', visible], module: ['Module', none],
      in_environment: ['Environment', none], opened_by: ['Started from', openedBy],
    },
    looks: ['children'],
    links: ['artifact'],
  },
  tasks: {
    hides: {
      priority: ['Priority', { high: 'high', normal: 'normal', low: 'low' }], initiative: ['Initiative', 'named'], personal: personals,
      due: ['Due', { late: 'Late', today: 'Today', week: 'This week', none: 'No date' }],
    },
    looks: ['show'],
  },
  // no day and no month: tomorrow opens on tomorrow's
  schedule: { hides: { personal: personals }, looks: ['show'], places: ['when'] },
  inbox: { hides: { kind: ['Captured as', visible] } },
  'review-queue': { hides: { why: ['Why it is here', { unsorted: 'Unsorted', questions: 'Open questions', stale: 'Not looked at' }] } },
  initiatives: {
    hides: { status: ['Status', { active: 'Active', paused: 'Paused', done: 'Done', dropped: 'Dropped' }], personal: personals },
    looks: ['archived'],
  },
  knowledge: { hides: { kind, stage: 'Stage', level, tags, status }, looks: ['sort'] },
  designs: {
    hides: {
      stages: 'Stage', initiative: ['Initiative', 'named'], project: ['Project', visible],
      implemented: ['Project', { yes: 'has one', no: 'none yet' }], level,
    },
    looks: ['sort', 'show'],
  },
  library: {
    hides: { type: ['Type', { pdf: 'PDF', image: 'Images', text: 'Text', slides: 'Slides', sheet: 'Spreadsheets', other: 'Other' }], level, tags, status },
    looks: ['sort'],
  },
  graph: {
    hides: { level, kinds: kind, tags, links: 'Link type', linked: ['Those with no links', { true: 'hidden' }] },
    places: ['near', 'depth', 'picked'],
  },
  artifacts: {
    hides: {
      type: ['Type', visible], kind, stage: 'Stage', level, tags, status: ['Status', (value) => (value === 'all' ? '' : inWords(value))], broken: ['Links', { true: 'broken' }],
      since: ['Updated', { '1d': '24 hours', '7d': '7 days', '30d': '30 days' }], before: ['Before', visible], unsorted,
    },
    looks: ['sort', 'columns'],
    links: ['date', 'exact'],
  },
  search: {
    hides: { type: ['Type', visible], kind, level, stage: 'Stage', tags, since: ['Changed', { '7d': 'Past week', '30d': 'Past month', '365d': 'Past year' }], unsorted },
    looks: ['sort'],
  },
  lakes: { hides: { show: ['Show', { look: 'Need a look', kept: 'Contract kept', none: 'No contract' }] } },
  pipelines: {
    hides: { show: ['Show', { failed: 'Failed', running: 'Running', success: 'Succeeded', stopped: 'Stopped', never: 'Never run', newer: 'Inputs newer' }] },
  },
  queries: { hides: { tag: ['Tag', visible] } },
  projects: { hides: { kind: ['Kind', (value) => (value === 'unread' ? 'not readable' : inWords(value))], stage: 'Stage' } },
  promote: { hides: { type: 'Type' } },
  runtimes: { hides: { status: 'Status', made: ['Made', (value) => ({ manual: 'by hand', auto: 'by toft', pipeline: 'for a pipeline' })[value] ?? inWords(value)] } },
  storage: { hides: { kind: 'Kind', status: 'Status', classification: 'Classification' } },
  'storage/doctor': { hides: { of: ['Doctor', visible] } },
  'storage/trash': { hides: { which: ['Which entries', { past: 'Past the time they are kept for', kept: 'Still kept' }] } },
  tools: { hides: { does: ['Safety', { reads: 'Keep your data', changes: 'Change things' }] }, places: ['of', 'about'] },
  vault: { hides: { show: ['Show', { look: 'Need a look', archived: 'Archived' }] } },
  /** Global's own: it is no level, so Personal keeps it, as it does Global's menu. */
  global: { hides: {}, looks: ['show', 'by'], places: ['month', 'week', 'day'] },
}
/** The screens that keep nothing, and why. A new one comes here, or above. */
export const KEEPS_NOTHING: Record<string, string> = {
  today: 'It is the day as it is: no filter and no order. A card that was told to show all does so while the page is open.',
  review: 'It is a week as it was: no filter and no order. The week is in its address, and this week is the one to open.',
  templates: 'It has every kind, those of what is made most first: no filter and no order.',
  capture: 'It is the box of quick capture; what is typed there is its draft’s to keep.',
  daily: 'It is a day’s log.',
  documents: 'It opens the document that was open last.',
  design: 'It opens the design that was open last.',
  'designs/new': 'It is a form.',
  notebooks: 'It is JupyterLab, which keeps its own.',
  scratch: 'What is typed and picked there is its draft’s to keep.',
  sessions: 'It has all that are open now: no filter and no order.',
  presets: 'It has all there are: no filter and no order.',
  tenants: 'It has all there are: no filter and no order.',
  'storage/usage': 'It has all there are: no filter and no order.',
  'storage/backups': 'It has all there are: no filter and no order.',
}

/** The page at `path`, when it keeps how it is left. */
export function keepsAt(path: string): { level: string; screen: string; keeps: Keeps } | null {
  const [, level = '', screen = ''] = path === '/global' ? ['', 'personal', 'global'] : /^\/l\/([^/%]+)\/(?!global$)(.+)$/.exec(path) ?? [] // no level's name needs a %
  const keeps = Object.hasOwn(KEEPS, screen) ? KEEPS[screen] : undefined
  return keeps ? { level, screen, keeps } : null
}

/** Whether the page of `keeps` has a value of a filter no more: an older toft had it. */
export function lapsed({ hides }: Keeps, filter: string, value: string): boolean {
  const [, says] = [hides[filter] ?? filter].flat() as [string, Says?]
  return !!value && typeof says === 'object' && !Object.hasOwn(says, value)
}

/** A filter as the line at the top of its page says it: `Status` and `failed`. `nameOf` an id. */
export function saidOf({ hides }: Keeps, filter: string, value: string, level: string, nameOf: (id: string) => string): { name: string; value: string } {
  const [name, says] = [hides[filter] ?? filter].flat() as [string, Says?]
  const one = (each: string) =>
    (says === 'named' ? visible(nameOf(each)) : typeof says === 'function' ? says(each, level) : says?.[each] ?? inWords(each))
  return { name, value: value.split(',').filter(Boolean).map(one).join(', ') }
}
