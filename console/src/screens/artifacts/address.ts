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
  query: { at: ['queries'], notWhen: ENDED },
  pipeline: { at: ['pipelines'], notWhen: ENDED },
  preset: { at: ['presets'], notWhen: ENDED },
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

/** `kind`: a document's; one that is not said to be a design opens as any document. */
export interface Opened { id: string; type: string | null; name: string | null; status?: string; kind?: string | null }
const isPersonals = ({ id }: Opened): boolean => id.startsWith('personal:')
function pageOf({ type, kind, name, status = 'active' }: Opened): Page | null {
  if (type === 'document' && kind === 'design') return DESIGN
  const page = type !== null && Object.hasOwn(PAGES, type) ? PAGES[type] : undefined
  return page && (!page.notWhen || (name && !page.notWhen.includes(status))) ? page : null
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
  const bare = (page.byIdWhen?.includes(of.status ?? '') ? of.id : of.name ?? '').replace(/^personal:/, '')
  if (!isPersonals(of)) return pageIn(level, ...page.at, bare)
  // its name as the level says it: personal's have `personal:` before theirs, as their ids do
  return page.atItsLevel ? pageIn('personal', ...page.at, bare) : pageIn(level, ...page.at, `personal:${bare}`)
}
/** Where the other end of a link opens: a run on screen 28, an artifact on its page. */
export const endOf = (level: string, { id, end_type, ...link }: Pick<Link, 'id' | 'end_type' | 'name' | 'status'> & { kind?: string | null }): string =>
  (id.startsWith('run:') ? pageIn(level, 'runs', id.slice(4)) : openIn(level, { ...link, id, type: end_type }))
