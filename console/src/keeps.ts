// What each screen keeps of how it is left ("What the screen review settled"): these two tables alone
// say it. A screen that is in neither fails a test (`tests/keeps.test.ts`), and so does one of its
// filters that is in none of the four lists.
//
// They also say which values a filter can have, where that is a fixed list: one that an update of toft
// took away is `lapsed`, and a page never opens with it, as the server would refuse it. Only what was
// kept is held to it; an address that somebody typed goes as it is. `tests/kept.json` has what the
// server knows of the same.
//
// The page of one thing (a run, a task, a table) keeps nothing, whatever tab of it is open or what is
// folded on it: it is of that thing alone, and the next one opened there is another.
import type { Choice } from './components/ChoiceRow.vue'
import { LINK_TYPES } from './graph/look'
import { labelOf } from './levels'
import { PROJECT_KINDS, STAGES } from './screens/designs/shapes'
import { openedBy, STARTED } from './screens/runs/filters'
import { STATUSES, statusLabel } from './status'
import { inWords, visible } from './text'

/** What a value is called. By its value (in `level`, when that is part of it): every one that the page
 * has, so that another one is of an older toft and is `lapsed`. Else what makes it words, of any there
 * may be. '' takes nothing away. `named`: it is an id, and the server knows the name of its thing. */
type Says = Record<string, string | ((level: string) => string)> | ((value: string) => string) | 'named'
export interface Keeps {
  /** Kept, and each takes rows away: the page says so as it opens with one ("Opened as you left it"),
   * by the name that is given here, and "Clear filters" takes it back. */
  hides: Record<string, string | readonly [name: string, says: Says]>
  /** Kept, and takes nothing away: an order, a view, or what shows more, each with the values it can
   * have (none: the page itself passes over one it does not know). "Clear filters" leaves it. */
  looks?: Record<string, readonly string[] | null>
  /** Not kept, as only a link or a saved view sets it: "Clear filters" takes it back. */
  links?: readonly string[]
  /** Not kept and no filter: where in the screen its reader is. */
  places?: readonly string[]
  /** Its page is of what is typed, as a search is: showing all of it shows all that has those words. */
  ofTyped?: true
}

const choices = (all: readonly Choice[]): Says => Object.fromEntries(all.map(({ value, label }) => [value, label]))
/** Each of `all`, as `say` calls it. */
const each = (all: readonly string[], say = inWords): Record<string, string> => Object.fromEntries(all.map((value) => [value, say(value)]))
/** An order by each of these, and the other way round. */
const bothWays = (...columns: string[]): string[] => columns.flatMap((column) => [column, `-${column}`])
const none = (value: string): string => (value === '-' ? 'none' : visible(value))
const level: readonly [string, Says] = ['Level', { tenant: (own) => visible(labelOf(own)), personal: 'Personal' }]
const stage: readonly [string, Says] = ['Stage', each(STAGES)]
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
      started: ['Started', choices(STARTED)], status: ['Status', each(STATUSES.filter((one) => one !== 'dry_run'), statusLabel)], runtime: ['Runs in', visible], module: ['Module', none],
      in_environment: ['Environment', none], opened_by: ['Started from', each(['notebook', 'script', 'cli', 'console'], openedBy)],
    },
    looks: { children: ['1'] },
    links: ['artifact'],
  },
  tasks: {
    hides: {
      priority: ['Priority', { high: 'high', normal: 'normal', low: 'low' }], initiative: ['Initiative', 'named'], personal: personals,
      due: ['Due', { late: 'Late', today: 'Today', week: 'This week', none: 'No date' }],
    },
    looks: { show: ['list'] },
  },
  // no day and no month: tomorrow opens on tomorrow's
  schedule: { hides: { personal: personals }, looks: { show: ['month'] }, places: ['when'] },
  inbox: { hides: { kind: ['Captured as', visible] } },
  'review-queue': { hides: { why: ['Why it is here', { unsorted: 'Unsorted', questions: 'Open questions', stale: 'Not looked at' }] } },
  initiatives: {
    hides: { status: ['Status', { active: 'Active', paused: 'Paused', done: 'Done', dropped: 'Dropped' }], personal: personals },
    looks: { archived: ['yes'] },
  },
  knowledge: { hides: { kind, without_kind: ['Daily logs', { 'daily log': 'left out' }], stage, level, tags, status }, looks: { sort: ['title'] } },
  designs: {
    hides: {
      stages: stage, initiative: ['Initiative', 'named'], project: ['Project', visible],
      implemented: ['Project', { yes: 'has one', no: 'none yet' }], level,
    },
    looks: { sort: ['title', 'stage', 'checklist'], show: ['stages'] },
  },
  library: {
    hides: { type: ['Type', { pdf: 'PDF', image: 'Images', text: 'Text', slides: 'Slides', sheet: 'Spreadsheets', other: 'Other' }], level, tags, status },
    looks: { sort: bothWays('title', 'size', 'used', 'added') },
  },
  graph: {
    hides: { level, kinds: kind, tags, links: ['Link type', each(LINK_TYPES)], linked: ['Those with no links', { true: 'hidden' }] },
    places: ['near', 'depth', 'picked'],
  },
  artifacts: {
    hides: {
      type: ['Type', visible], kind, without_kind: ['Kind left out', visible], stage, level, tags, status: ['Status', { archived: 'Archived', superseded: 'Superseded', all: '' }], broken: ['Links', { true: 'broken' }],
      since: ['Updated', { '1d': '24 hours', '7d': '7 days', '30d': '30 days' }], before: ['Before', visible], unsorted,
    },
    // a saved view may be sorted by what is no column here
    looks: {
      sort: bothWays('name', 'type', 'kind', 'stage', 'status', 'classification', 'tags', 'updated_at', 'created_at', 'module', 'id', 'made_in', 'description', 'superseded_by', 'archived_because', 'unsorted'),
      columns: null,
    },
    links: ['date', 'exact'],
  },
  search: {
    hides: { type: ['Type', visible], kind, level, stage, tags, since: ['Changed', { '7d': 'Past week', '30d': 'Past month', '365d': 'Past year' }], unsorted },
    looks: { sort: ['newest'] },
    ofTyped: true,
  },
  lakes: { hides: { show: ['Show', { look: 'Need a look', kept: 'Contract kept', none: 'No contract' }] } },
  pipelines: {
    hides: { show: ['Show', { failed: 'Failed', running: 'Running', success: 'Succeeded', stopped: 'Stopped', never: 'Never run', newer: 'Inputs newer' }] },
  },
  queries: { hides: { tag: ['Tag', visible] } },
  projects: { hides: { kind: ['Kind', { ...each(PROJECT_KINDS), unread: 'not readable' }], stage: ['Stage', { ...each(STAGES), none: 'none' }] } },
  promote: { hides: { type: 'Type' } },
  runtimes: {
    hides: { status: ['Status', each(['building', 'ready', 'broken', 'expired', 'stale'])], made: ['Made', { manual: 'by hand', auto: 'by toft', pipeline: 'for a pipeline' }] },
  },
  storage: {
    hides: {
      kind: ['Kind', each(['folder', 'project', 'lake', 'runtime', 'store', 'temp'])], status: ['Status', each(['open', 'done', 'archived'])],
      classification: ['Classification', each(['public', 'internal', 'confidential', 'restricted', 'not set'])],
    },
  },
  'storage/doctor': { hides: { of: ['Doctor', visible] } },
  'storage/trash': { hides: { which: ['Which entries', { past: 'Past the time they are kept for', kept: 'Still kept' }] } },
  tools: { hides: { does: ['Safety', { reads: 'Keep your data', changes: 'Change things' }] }, places: ['of', 'about'] },
  vault: { hides: { show: ['Show', { look: 'Need a look', archived: 'Archived' }] } },
  /** Global's own: it is no level, so Personal keeps it, as it does Global's menu. */
  global: { hides: {}, looks: { show: ['runs', 'tasks', 'hours', 'documents', 'lakes'], by: ['day', 'week'] }, places: ['month', 'week', 'day'] },
}
/** The screens that keep nothing, and why. A new one comes here, or above. */
export const KEEPS_NOTHING: Record<string, string> = {
  today: 'It is the day as it is: no filter and no order. A card that was told to show all does so while the page is open. That “Start here” was dismissed the server says with the card itself.',
  review: 'It is a week as it was: no filter and no order. The week is in its address, and this week is the one to open.',
  templates: 'It has every kind, those of what is made most first: no filter and no order.',
  recent: 'It is a list to look one thing up in: it opens with all of it.',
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

/** Of a filter or a look that is kept, the values that its page has no more: an older toft had them. */
export function lapsed({ hides, looks = {} }: Keeps, name: string, value: string): string[] {
  const [, says] = [hides[name] ?? name].flat() as [string, Says?]
  const all = Object.hasOwn(looks, name) ? looks[name] : typeof says === 'object' ? Object.keys(says) : null
  return all ? value.split(',').filter((one) => one && !all.includes(one)) : []
}

/** What a look is called once its value is `lapsed`: nothing else says one. */
const LOOKS: Record<string, string> = { sort: 'Order', show: 'View', by: 'Trends', children: 'Child runs', archived: 'Archived' }

/** A filter as the line at the top of its page says it: `Status` and `failed`. `nameOf` an id. */
export function saidOf({ hides }: Keeps, filter: string, value: string, level: string, nameOf: (id: string) => string): { name: string; value: string } {
  const [name, says] = [hides[filter] ?? LOOKS[filter] ?? filter].flat() as [string, Says?]
  const one = (value: string) => {
    if (says === 'named') return visible(nameOf(value))
    if (typeof says === 'function') return says(value)
    const said = says && Object.hasOwn(says, value) ? says[value] : undefined
    return typeof said === 'function' ? said(level) : said ?? inWords(value)
  }
  return { name, value: value.split(',').filter(Boolean).map(one).join(', ') }
}
