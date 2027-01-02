// The operations by module, as the list has them: what each module is about, in a few words, and
// the screen that shows what it works on.
import { GROUPS } from '../../screens'
import type { Tool } from './tools'

/** The kits that have a form, and those that are run by hand. */
export const [KITS, ALONE] = ['kits', 'alone']

interface About {
  about: string
  /** What a person may look for that is in no name. */
  words?: string
  /** The address of the screen that shows what it works on. */
  screen?: string
}
/** In the order the list has them. A module that is not here comes after these. */
export const ABOUT: Record<string, About> = {
  kits: { about: 'Small tools for one file or one job' },
  dataset: { about: 'Lake tables', words: 'lake delta table', screen: 'lakes' },
  db: { about: 'Databases', words: 'oracle postgres sqlite sql database', screen: 'sources' },
  files: { about: 'Files of rows', words: 'csv json jsonl parquet excel xlsx xml' },
  query: { about: 'Saved queries', words: 'sql', screen: 'queries' },
  pipeline: { about: 'Saved pipelines', screen: 'pipelines' },
  transfer: { about: 'Files on other servers', words: 'sftp file' },
  httpapi: { about: 'HTTP APIs', words: 'api http rest' },
  mail: { about: 'Mailboxes', words: 'exchange outlook email message' },
  lookups: { about: 'Small named values' },
  storage: { about: 'Scopes, projects, their files', screen: 'storage' },
  backup: { about: 'Copies of a level, and putting one back', words: 'restore prune copy', screen: 'storage/backups' },
  parcel: { about: 'Things in one file, for another computer', words: 'export import send share encrypt password' },
  artifacts: { about: 'Everything with a name, and its links', screen: 'artifacts' },
  docs: { about: 'Documents and their versions', words: 'markdown note knowledge', screen: 'knowledge' },
  work: { about: 'Tasks', words: 'task todo due', screen: 'tasks' },
  day: { about: 'What today holds', words: 'today due failed', screen: 'today' },
  inbox: { about: 'Quick capture, and what waits to be sorted', words: 'note idea link', screen: 'inbox' },
  schedule: { about: 'Meetings, deadlines and time blocks', words: 'calendar ics week event', screen: 'schedule' },
  runs: { about: 'What ran, and presets', screen: 'runs' },
  tenant: { about: 'Taking what you wrote to personal', words: 'promote copy', screen: 'promote' },
  notebook: { about: 'JupyterLab', words: 'jupyter', screen: 'notebooks' },
  runtimes: { about: 'Where jobs run', words: 'environment package', screen: 'runtimes' },
  vault: { about: 'Profiles and their secrets', words: 'password login profile secret', screen: 'vault' },
  sessions: { about: 'Open sessions', screen: 'sessions' },
  toolkit: { about: 'The kits toft knows', words: 'kit' },
  alone: { about: 'No form yet: run them with uv' },
}

export const groupOf = ({ name, kit, no_form }: Pick<Tool, 'name' | 'kit' | 'no_form'>): string => {
  if (no_form?.where === ALONE) return ALONE
  return kit ? KITS : name.slice(0, name.indexOf('.'))
}
export const labelOfGroup = (id: string): string => (id === KITS ? 'Kits' : id === ALONE ? 'Standalone kits' : id)
export const wordsFor = (tool: Tool): string => ABOUT[groupOf(tool)]?.words ?? ''

export interface Group { id: string; label: string; about: string; tools: Tool[] }
/** `tools` by module, in the order of the list; the kits first, those without a form last. */
export function grouped(tools: readonly Tool[]): Group[] {
  const by = new Map<string, Tool[]>()
  for (const tool of tools) by.set(groupOf(tool), [...by.get(groupOf(tool)) ?? [], tool])
  const order = Object.keys(ABOUT)
  const place = (id: string) => (id === ALONE ? order.length + 1 : order.includes(id) ? order.indexOf(id) : order.length)
  return [...by].map(([id, tools]) => ({ id, label: labelOfGroup(id), about: ABOUT[id]?.about ?? '', tools }))
    .sort((a, b) => place(a.id) - place(b.id) || a.id.localeCompare(b.id))
}

/** The screen that shows what a module works on, once it is built, and the parts of its address. */
export function screenFor(id: string): { label: string; path: string[] } | null {
  const path = ABOUT[id]?.screen
  const pages = GROUPS.flatMap(({ screens }) => screens).flatMap(({ label, pages }) => (pages ?? []).map((page) => ({ label, path: page.path })))
  const found = pages.find((page) => page.path === path)
  return found ? { label: found.label, path: found.path.split('/') } : null
}
