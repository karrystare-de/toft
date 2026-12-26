// Where an artifact opens: on the screen made for its type, or on its plain page, which every artifact
// has. Ctrl+K, a link in a document, what a run touched and every other link go by this one table, and a
// test goes through the types that the server knows: a new one gets its line here, or in `NO_PAGE`.
import { pageIn } from '../../levels'
import type { Link } from './shapes'

interface Page {
  /** Its address after the level, before its id or its name. */
  at: readonly string[]
  /** For one that opens by its name: the statuses in which nothing opens by it any more, as the name is
   * free for another one by then. */
  notWhen?: readonly string[]
  /** For one that opens by its name: the statuses in which it opens by its id there. */
  byIdWhen?: readonly string[]
  /** Its page does not know which artifact it shows, and can't say that it was opened (`visit.ts`). */
  isBlind?: true
  /** Only the level that it is of shows it: personal's opens there, from a tenant's page too. */
  atItsLevel?: true
}
const ENDED = ['archived', 'superseded']
const PAGES: Record<string, Page> = {
  document: { at: ['documents'] },
  library_file: { at: ['library'] },
  task: { at: ['tasks'] },
  initiative: { at: ['initiatives'] },
  schedule_entry: { at: ['schedule'] },
  query: { at: ['queries'], notWhen: ENDED },
  pipeline: { at: ['pipelines'], notWhen: ENDED },
  preset: { at: ['presets'], notWhen: ENDED },
  template: { at: ['templates'], notWhen: ENDED }, // the built-in one is used again, and has the name
  lake_table: { at: ['lakes'], notWhen: ['archived'] }, // it was dropped
  scope: { at: ['storage', 'scopes'], notWhen: ['archived'], isBlind: true }, // it is in the trash, or gone
  lake: { at: ['storage', 'scopes'], notWhen: ['archived'], isBlind: true }, // a scope: its files, and its tables from there
  project: { at: ['projects'], notWhen: ENDED, atItsLevel: true },
  runtime: { at: ['runtimes'], notWhen: ENDED, atItsLevel: true, isBlind: true },
  profile: { at: ['vault'], notWhen: ['superseded'], byIdWhen: ['archived'], atItsLevel: true }, // its settings are kept there
}
const DESIGN: Page = { at: ['design'] } // a document of this kind
/** The types that have no screen for one of them, and why. */
export const NO_PAGE: Readonly<Record<string, string>> = { notebook: 'JupyterLab opens a file, and no address of the console names one' }

/** What is known of one that opens. The type says what else has to be: a link that is not told the kind
 * of a document, or the status of what opens by its name, would open the wrong page and not say so. */
export type Opened = Anything | ADocument | ById | ByName
/** As the server says one of any type; `type` and `name` are null for one that is gone. */
interface Anything { id: string; type: string | null; name: string | null; status: string; kind: string | null }
interface ADocument { id: string; type: 'document'; kind: string | null }
interface ById { id: string; type: 'task' | 'initiative' | 'schedule_entry' | 'library_file' }
type NamedType = 'query' | 'pipeline' | 'preset' | 'template' | 'lake_table' | 'scope' | 'project' | 'runtime' | 'profile'
interface ByName { id: string; type: NamedType; name: string; status: string }

const isPersonals = ({ id }: Opened): boolean => id.startsWith('personal:')
const nameOf = (of: Opened): string => ('name' in of ? of.name : null) ?? ''
const statusOf = (of: Opened): string => ('status' in of ? of.status : 'active')
function pageOf(of: Opened): Page | null {
  if (of.type === 'document' && 'kind' in of && of.kind === 'design') return DESIGN
  const page = of.type !== null && Object.hasOwn(PAGES, of.type) ? PAGES[of.type] : undefined
  return page && (!page.notWhen || (nameOf(of) && !page.notWhen.includes(statusOf(of)))) ? page : null
}
/** Whether it opens on a screen made for its type. */
export const hasPage = (of: Opened): boolean => pageOf(of) !== null
/** Whether it opens at Personal, though it was found from a tenant. */
export const opensInPersonal = (level: string | null, of: Opened): boolean =>
  level !== 'personal' && isPersonals(of) && !!pageOf(of)?.atItsLevel

/** Whether who opens it has to say that it was opened, as its page there does not. */
export const isToldBy = (level: string | null, of: Opened): boolean => !!pageOf(of)?.isBlind || opensInPersonal(level, of)

export function openIn(level: string | null, of: Opened): string {
  const page = pageOf(of)
  if (!page) return pageIn(level, 'artifacts', of.id)
  if (!page.notWhen) return pageIn(level, ...page.at, of.id)
  const name = (page.byIdWhen?.includes(statusOf(of)) ? of.id : nameOf(of)).replace(/^personal:/, '')
  const bare = of.type === 'template' ? name.replace(/ template$/, '') : name // `decision template`, of decisions
  if (!isPersonals(of)) return pageIn(level, ...page.at, bare)
  // its name as the level says it: personal's have `personal:` before theirs, as their ids do
  return page.atItsLevel ? pageIn('personal', ...page.at, bare) : pageIn(level, ...page.at, `personal:${bare}`)
}
/** Where a text or a step leads that names a thing and has no id of it, as a step of a pipeline names its
 * query: to what has the name now. `name` as the level says it, so personal's has `personal:` before it. */
export const openNamed = (level: string, type: NamedType, name: string): string =>
  openIn(level, { id: name.startsWith('personal:') ? 'personal:' : '', type, name, status: 'active' })
/** Where the other end of a link opens: a run on screen 28, an artifact on its page. */
export const endOf = (level: string, { id, end_type, ...link }: Pick<Link, 'id' | 'end_type' | 'name' | 'status' | 'kind'>): string =>
  (id.startsWith('run:') ? pageIn(level, 'runs', id.slice(4)) : openIn(level, { ...link, id, type: end_type }))
