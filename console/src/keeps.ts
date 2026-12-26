// What each screen keeps of how it is left ("What the screen review settled"): this table alone says
// it. A page with filters that is not here fails a test (`tests/keeps.test.ts`), and so does one of its
// filters that is in none of the four lists.
import type { Choice } from './components/ChoiceRow.vue'
import { labelOf } from './levels'
import { openedBy, STARTED } from './screens/runs/filters'
import { statusLabel } from './status'
import { inWords, visible } from './text'

/** What a value is called where its page calls it another thing: by its value, or in `level`; '' when
 * it takes nothing away. `named`: it is an id, and the server knows the name of its thing. */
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
const tags: readonly [string, Says] = ['Tags', visible]
const kind: readonly [string, Says] = ['Kind', visible]
/** Of what is found among those in use: `all` takes nothing away. */
const status: readonly [string, Says] = ['Status', { archived: 'Archived', superseded: 'Superseded', all: '', trashed: 'In the trash' }]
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
      priority: 'Priority', initiative: ['Initiative', 'named'], personal: personals,
      due: ['Due', { late: 'Late', today: 'Today', week: 'This week', none: 'No date' }],
    },
    looks: ['show'],
  },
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
      type: ['Type', visible], kind, stage: 'Stage', level, tags, status: ['Status', { all: '' }], broken: ['Links', { true: 'broken' }],
      since: ['Updated', { '1d': '24 hours', '7d': '7 days', '30d': '30 days' }], before: ['Before', visible], unsorted: ['Kind or tags', { true: 'missing' }],
    },
    looks: ['sort', 'columns'],
    links: ['date', 'exact'],
  },
  search: {
    hides: { type: ['Type', visible], kind, level, stage: 'Stage', tags, since: ['Changed', { '7d': 'Past week', '30d': 'Past month', '365d': 'Past year' }] },
    looks: ['sort'],
  },
  lakes: { hides: { show: ['Show', { look: 'Need a look', kept: 'Contract kept', none: 'No contract' }] } },
  pipelines: {
    hides: { show: ['Show', { failed: 'Failed', running: 'Running', success: 'Succeeded', stopped: 'Stopped', never: 'Never run', newer: 'Inputs newer' }] },
  },
  queries: { hides: { tag: ['Tag', visible] } },
  projects: { hides: { kind: ['Kind', { unread: 'not readable' }], stage: 'Stage' } },
  promote: { hides: { type: 'Type' } },
  runtimes: { hides: { status: 'Status', made: ['Made', { manual: 'by hand', auto: 'by toft', pipeline: 'for a pipeline' }] } },
  storage: { hides: { kind: 'Kind', status: 'Status', classification: 'Classification' } },
  'storage/doctor': { hides: { of: ['Doctor', visible] } },
  'storage/trash': { hides: { which: ['Which entries', { past: 'Past the time they are kept for', kept: 'Still kept' }] } },
  tools: { hides: { does: ['Safety', { reads: 'Keep your data', changes: 'Change things' }] }, places: ['of', 'about'] },
  vault: { hides: { show: ['Show', { look: 'Need a look', archived: 'Archived' }] } },
}

/** The page at `path`, when it keeps how it is left. */
export function keepsAt(path: string): { level: string; screen: string; keeps: Keeps } | null {
  const [, level = '', screen = ''] = /^\/l\/([^/%]+)\/(.+)$/.exec(path) ?? [] // no level's name needs a %
  const keeps = Object.hasOwn(KEEPS, screen) ? KEEPS[screen] : undefined
  return keeps ? { level, screen, keeps } : null
}

/** A filter as the line at the top of its page says it: `Status` and `failed`. `nameOf` an id. */
export function saidOf({ hides }: Keeps, filter: string, value: string, level: string, nameOf: (id: string) => string): { name: string; value: string } {
  const [name, says] = [hides[filter] ?? filter].flat() as [string, Says?]
  const one = (each: string) =>
    (says === 'named' ? visible(nameOf(each)) : typeof says === 'function' ? says(each, level) : says?.[each] ?? inWords(each))
  return { name, value: value.split(',').filter(Boolean).map(one).join(', ') }
}
