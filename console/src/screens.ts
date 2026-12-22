// Every screen of the console, in the order of the navigation. To add one, give its line here
// `pages` (see console/README.md, "Add a screen"): the navigation, the addresses, the level
// switcher and the page's title follow from this table.
import type { Component } from 'vue'
import RunPage from './screens/runs/RunPage.vue'
import RunsPage from './screens/runs/RunsPage.vue'
import SessionsPage from './screens/runs/SessionsPage.vue'

export interface Page {
  /** Its address after `/l/LEVEL/` (Global's own begin with `global`); a `:name` part is a prop
   * of the view, as `level` is. */
  path: string
  view: Component
  title: string
}
export interface Screen {
  /** Its number in the design. */
  number?: number
  label: string
  /** Its address after `/l/LEVEL/`. */
  path: string
  /** What it is for, in a sentence. */
  about: string
  /** Its pages, the one the navigation opens first. Without any, the screen is not built yet, and
   * says so. */
  pages?: [Page, ...Page[]]
}
export interface Group {
  name: string
  open: boolean
  screens: Screen[]
}

const later = (number: number, label: string, path: string, about: string): Screen => ({
  number, label, path, about,
})

export const RUNS: Screen = {
  number: 28,
  label: 'Runs and jobs',
  path: 'runs',
  about: 'Every run of a level, live and past, with its log, and its open sessions.',
  pages: [
    { path: 'runs', view: RunsPage, title: 'Runs and jobs' },
    { path: 'sessions', view: SessionsPage, title: 'Open sessions' },
    { path: 'runs/:runId', view: RunPage, title: 'Run' },
  ],
}

export const GLOBAL: Screen = later(
  34, 'Global schedule and metrics', 'global',
  'The schedule of every level together, tenants as busy only, and their counts.',
)

export const GROUPS: Group[] = [
  {
    name: 'Home',
    open: false,
    screens: [
      later(1, 'Today', 'today', 'What the day holds: schedule, tasks, and what needs a look.'),
      later(2, 'Inbox', 'inbox', 'What was captured, to be sorted.'),
      later(3, 'Quick capture', 'capture', 'Keep a thought, a task or a link from anywhere.'),
      later(4, 'Search and commands', 'search', 'Open any artifact or operation by part of its name.'),
      later(5, 'Weekly review', 'review', 'Go through the week that was, and plan the next.'),
    ],
  },
  {
    name: 'Work',
    open: false,
    screens: [
      later(6, 'Tasks', 'tasks', 'Tasks on a board or in a list, and a page for each.'),
      later(7, 'Schedule', 'schedule', 'The week and the month, and their entries.'),
      later(8, 'Initiatives', 'initiatives', 'Longer work, with its tasks and documents.'),
    ],
  },
  {
    name: 'Knowledge base',
    open: false,
    screens: [
      later(9, 'Knowledge home', 'knowledge', 'The way into the documents and the library.'),
      later(10, 'Document page', 'documents', 'Read and edit a document.'),
      later(11, 'Daily log', 'daily', 'A page for each day.'),
      later(12, 'Library', 'library', 'Books, papers and files that were kept.'),
      later(13, 'Knowledge graph', 'graph', 'How the documents link to each other.'),
      later(14, 'Templates', 'templates', 'What a new document of each kind starts from.'),
      later(15, 'Review queue', 'review-queue', 'Documents to sort, finish or read again.'),
    ],
  },
  {
    name: 'Design space',
    open: false,
    screens: [
      later(16, 'Design library', 'designs', 'Every design, by kind.'),
      later(17, 'New design', 'designs/new', 'Start a design from a template.'),
      later(18, 'Design page', 'designs/page', 'Read and edit a design, its diagrams drawn live.'),
    ],
  },
  {
    name: 'Data',
    open: false,
    screens: [
      later(19, 'Lakes', 'lakes', 'Lakes, their tables, and each table’s page.'),
      later(20, 'Sources', 'sources', 'Where data comes from.'),
      later(21, 'Queries', 'queries', 'Saved queries, an editor and the results.'),
      later(22, 'Pipelines', 'pipelines', 'Pipelines, their steps, and the runs of each step.'),
      later(23, 'Dictionaries', 'dictionaries', 'What tables and columns mean.'),
    ],
  },
  {
    name: 'Build',
    open: true,
    screens: [
      later(24, 'Projects', 'projects', 'Projects, their state, and a page for each.'),
      later(25, 'Notebooks', 'notebooks', 'JupyterLab, with the jobs of its notebooks beside it.'),
      later(26, 'Tools', 'tools', 'Every operation and kit, with a form to run it.'),
      later(27, 'Runtimes', 'runtimes', 'The runtimes, what is installed in them, and their health.'),
    ],
  },
  {
    name: 'Operations',
    open: true,
    screens: [
      RUNS,
      later(29, 'Artifacts', 'artifacts', 'Everything toft keeps, by type, tag and link.'),
    ],
  },
  {
    name: 'Safety and admin',
    open: true,
    screens: [
      later(30, 'Vault', 'vault', 'Profiles, and their secrets copied without being shown.'),
      later(31, 'Promote', 'promote', 'Copy work from a tenant to personal, after a scan.'),
      later(32, 'Tenants and settings', 'tenants', 'The tenants, and the settings of each.'),
      later(33, 'Storage, Doctor and backups', 'storage', 'Scopes and files, findings, and backups.'),
    ],
  },
]

/** The screen the console opens on, until Today is built. */
export const FIRST = RUNS

const SCREENS = [...GROUPS.flatMap((g) => g.screens), GLOBAL]

/** The screen an address after the level belongs to. */
export function screenAt(path: string): Screen | undefined {
  const at = (screen: Screen) => [screen.path, ...(screen.pages ?? []).map((p) => p.path.split('/:')[0])]
  return (
    SCREENS.find((s) => s.path === path) ??
    SCREENS.find((s) => at(s).some((p) => path === p || path.startsWith(`${p}/`)))
  )
}
