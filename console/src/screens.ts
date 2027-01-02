// Every screen of the console, in the order of the navigation. To add one, give its line here
// `pages` (see console/README.md, "Add a screen"): the navigation, the addresses, the level
// switcher and the page's title follow from this table.
import type { Component } from 'vue'
import ArtifactPage from './screens/artifacts/ArtifactPage.vue'
import ArtifactsAcross from './screens/artifacts/ArtifactsAcross.vue'
import ArtifactsPage from './screens/artifacts/ArtifactsPage.vue'
import DailyAcross from './screens/daily/DailyAcross.vue'
import DailyPage from './screens/daily/DailyPage.vue'
import { DesignsAcross, LastDesign, LibraryPage, NewDesignPage } from './screens/designs/load'
import DocumentPage from './screens/documents/DocumentPage.vue'
import KnowledgeAcross from './screens/documents/KnowledgeAcross.vue'
import KnowledgePage from './screens/documents/KnowledgePage.vue'
import LastDocument from './screens/documents/LastDocument.vue'
import { EveryLevelPage } from './screens/global/load'
import GraphAcross from './screens/graph/GraphAcross.vue'
import GraphPage from './screens/graph/GraphPage.vue'
import { CapturePage, InboxAcross, InboxPage } from './screens/inbox/load'
import { InitiativePage, InitiativesAcross, InitiativesPage } from './screens/initiatives/load'
import LakesAcross from './screens/lakes/LakesAcross.vue'
import LakesPage from './screens/lakes/LakesPage.vue'
import TablePage from './screens/lakes/TablePage.vue'
import { FilePage, LibraryAcross, LibraryPage as FilesPage } from './screens/library/load'
import { NotebooksAcross, NotebooksPage } from './screens/notebooks/load'
import { PipelinePage, PipelinesAcross, PipelinesPage } from './screens/pipelines/load'
import { ProjectPage, ProjectsAcross, ProjectsPage } from './screens/projects/load'
import PromoteAcross from './screens/promote/PromoteAcross.vue'
import PromotePage from './screens/promote/PromotePage.vue'
import QueriesAcross from './screens/queries/QueriesAcross.vue'
import QueriesPage from './screens/queries/QueriesPage.vue'
import QueryPage from './screens/queries/QueryPage.vue'
import { ScratchPage } from './screens/queries/load'
import { WeeklyAcross, WeeklyPage } from './screens/weekly/load'
import PresetPage from './screens/runs/PresetPage.vue'
import PresetsPage from './screens/runs/PresetsPage.vue'
import RunPage from './screens/runs/RunPage.vue'
import RunsPage from './screens/runs/RunsPage.vue'
import SessionsPage from './screens/runs/SessionsPage.vue'
import { RuntimePage, RuntimesAcross, RuntimesPage } from './screens/runtimes/load'
import { ScheduleAcross, SchedulePage } from './screens/schedule/load'
import SearchAcross from './screens/search/SearchAcross.vue'
import SearchPage from './screens/search/SearchPage.vue'
import { RecentPage } from './screens/recent/load'
import { ReviewAcross, ReviewPage } from './screens/review/load'
import BackupsPage from './screens/storage/BackupsPage.vue'
import DoctorPage from './screens/storage/DoctorPage.vue'
import ScopePage from './screens/storage/ScopePage.vue'
import ScopesPage from './screens/storage/ScopesPage.vue'
import StorageAcross from './screens/storage/StorageAcross.vue'
import TrashPage from './screens/storage/TrashPage.vue'
import UsagePage from './screens/storage/UsagePage.vue'
import TaskPage from './screens/tasks/TaskPage.vue'
import TasksAcross from './screens/tasks/TasksAcross.vue'
import TasksPage from './screens/tasks/TasksPage.vue'
import { TemplatePage, TemplatesAcross, TemplatesPage } from './screens/templates/load'
import TenantPage from './screens/tenants/TenantPage.vue'
import TenantsPage from './screens/tenants/TenantsPage.vue'
import { TodayAcross, TodayPage } from './screens/today/load'
import OperationPage from './screens/tools/OperationPage.vue'
import ToolsAcross from './screens/tools/ToolsAcross.vue'
import ToolsPage from './screens/tools/ToolsPage.vue'
import { ProfilePage, VaultAcross, VaultPage } from './screens/vault/load'

export interface Page {
  /** Its address after `/l/LEVEL/` (Global's own begin with `global`); a `:name` part is a prop
   * of the view, as `level` is. */
  path: string
  view: Component
  title: string
  /** It shows in Global too, at `/global/PATH`, where `level` is left out. */
  global?: boolean
}
export interface Screen {
  /** Its number in the design. */
  number?: number
  label: string
  /** Its address after `/l/LEVEL/`. */
  path: string
  /** The letters after G that open it, `Q` or `D L`, as the design's table has them ("One set of
   * keys"): the menu, F1 and Ctrl+K say them from here. */
  go?: string
  /** Other words that Ctrl+K finds it by, the first of which says why its letter is that one when its
   * name has it nowhere. The name of a tab of it is one without this. */
  also?: readonly string[]
  /** What it is for, in a sentence. */
  about: string
  /** Its pages, the one the navigation opens first. Without any, the screen is not built yet, and
   * says so. */
  pages?: [Page, ...Page[]]
  /** What Global shows of it, when that is more than its levels: `/global/PATH`. */
  across?: Component
}
export interface Group {
  name: string
  screens: Screen[]
}

const later = (number: number, label: string, path: string, go: string | undefined, about: string): Screen => ({
  number, label, path, go, about,
})

export const RUNS: Screen = {
  number: 28,
  label: 'Runs and jobs',
  path: 'runs',
  go: 'R',
  also: ['log'],
  about: 'Every run of a level, live and past, with its log, its open sessions, and its presets.',
  pages: [
    { path: 'runs', view: RunsPage, title: 'Runs and jobs' },
    { path: 'sessions', view: SessionsPage, title: 'Open sessions' },
    { path: 'presets', view: PresetsPage, title: 'Presets' },
    { path: 'runs/:runId', view: RunPage, title: 'Run' },
    { path: 'presets/:name', view: PresetPage, title: 'Preset' },
  ],
}

const TODAY: Screen = {
  number: 1,
  label: 'Today',
  path: 'today',
  go: 'T',
  about: 'What the day holds: tasks, the daily log, and what needs a look.',
  pages: [{ path: 'today', view: TodayPage, title: 'Today' }],
  across: TodayAcross,
}

const SEARCH: Screen = {
  number: 4,
  label: 'Search and commands',
  path: 'search',
  go: 'F',
  also: ['find'],
  about: 'Open any artifact or operation by part of its name.',
  pages: [{ path: 'search', view: SearchPage, title: 'Search and commands' }],
  across: SearchAcross,
}

const TOOLS: Screen = {
  number: 26,
  label: 'Tools',
  path: 'tools',
  go: 'O',
  about: 'Every operation and kit, with a form to run it.',
  pages: [
    { path: 'tools', view: ToolsPage, title: 'Tools' },
    { path: 'commands/:operation', view: OperationPage, title: 'Operation' },
  ],
  across: ToolsAcross,
}

const TASKS: Screen = {
  number: 6,
  label: 'Tasks',
  path: 'tasks',
  go: 'K',
  about: 'Tasks on a board or in a list, and a page for each.',
  pages: [
    { path: 'tasks', view: TasksPage, title: 'Tasks' },
    { path: 'tasks/:id', view: TaskPage, title: 'Task' },
  ],
  across: TasksAcross,
}

const INITIATIVES: Screen = {
  number: 8,
  label: 'Initiatives',
  path: 'initiatives',
  go: 'V',
  about: 'Longer work with a goal, and all that belongs to it.',
  pages: [
    { path: 'initiatives', view: InitiativesPage, title: 'Initiatives' },
    { path: 'initiatives/:id', view: InitiativePage, title: 'Initiative' },
  ],
  across: InitiativesAcross,
}

const SCHEDULE: Screen = {
  number: 7,
  label: 'Schedule',
  path: 'schedule',
  go: 'C',
  also: ['calendar', 'meetings', 'week', 'month'],
  about: 'The week and the month: meetings, deadlines, time blocks, and the tasks that are due.',
  pages: [
    { path: 'schedule', view: SchedulePage, title: 'Schedule' },
    { path: 'schedule/:id', view: SchedulePage, title: 'Schedule' },
  ],
  across: ScheduleAcross,
}

const LIBRARY: Screen = {
  number: 12,
  label: 'Library',
  path: 'library',
  go: 'B',
  about: 'Papers, pictures and exports that were kept, and the documents that show them.',
  pages: [
    { path: 'library', view: FilesPage, title: 'Library' },
    { path: 'library/:id', view: FilePage, title: 'Library file' },
  ],
  across: LibraryAcross,
}

const TEMPLATES: Screen = {
  number: 14,
  label: 'Templates',
  path: 'templates',
  go: 'M',
  about: 'What a new document of each kind starts from.',
  pages: [
    { path: 'templates', view: TemplatesPage, title: 'Templates' },
    { path: 'templates/:name', view: TemplatePage, title: 'Template' },
  ],
  across: TemplatesAcross,
}

const REVIEW: Screen = {
  number: 15,
  label: 'Review queue',
  path: 'review-queue',
  go: 'X',
  about: 'What to sort, to answer or to read again.',
  also: ['cross them off'],
  pages: [{ path: 'review-queue', view: ReviewPage, title: 'Review queue' }],
  across: ReviewAcross,
}

const ARTIFACTS: Screen = {
  number: 29,
  label: 'Artifacts',
  path: 'artifacts',
  go: 'A',
  about: 'Everything toft keeps, by type, tag and link.',
  pages: [
    { path: 'artifacts', view: ArtifactsPage, title: 'Artifacts' },
    { path: 'artifacts/:id', view: ArtifactPage, title: 'Artifact' },
  ],
  across: ArtifactsAcross,
}

const QUERIES: Screen = {
  number: 21,
  label: 'Queries',
  path: 'scratch',
  go: 'Q',
  also: ['sql'],
  about: 'SQL on a profile or the lakes, saved queries, and their rows.',
  pages: [
    { path: 'scratch', view: ScratchPage, title: 'Scratch' },
    { path: 'queries', view: QueriesPage, title: 'Saved queries' },
    { path: 'queries/:name', view: QueryPage, title: 'Query' },
  ],
  across: QueriesAcross,
}

const LAKES: Screen = {
  number: 19,
  label: 'Lakes',
  path: 'lakes',
  go: 'L',
  about: 'Lakes, their tables, and each table’s page.',
  pages: [
    { path: 'lakes', view: LakesPage, title: 'Lakes' },
    { path: 'lakes/:name', view: TablePage, title: 'Table' },
  ],
  across: LakesAcross,
}

const PIPELINES: Screen = {
  number: 22,
  label: 'Pipelines',
  path: 'pipelines',
  go: 'P',
  about: 'Pipelines, their steps, and the runs of each step.',
  pages: [
    { path: 'pipelines', view: PipelinesPage, title: 'Pipelines' },
    { path: 'pipelines/:name', view: PipelinePage, title: 'Pipeline' },
  ],
  across: PipelinesAcross,
}

const PROJECTS: Screen = {
  number: 24,
  label: 'Projects',
  path: 'projects',
  go: 'J',
  about: 'Projects, their state, and a page for each.',
  pages: [
    { path: 'projects', view: ProjectsPage, title: 'Projects' },
    { path: 'projects/:name', view: ProjectPage, title: 'Project' },
  ],
  across: ProjectsAcross,
}

const RUNTIMES: Screen = {
  number: 27,
  label: 'Runtimes',
  path: 'runtimes',
  go: 'U',
  about: 'The runtimes, what is installed in them, and their health.',
  pages: [
    { path: 'runtimes', view: RuntimesPage, title: 'Runtimes' },
    { path: 'runtimes/:name', view: RuntimePage, title: 'Runtime' },
  ],
  across: RuntimesAcross,
}

const NOTEBOOKS: Screen = {
  number: 25,
  label: 'Notebooks',
  path: 'notebooks',
  go: 'N',
  about: 'JupyterLab, with the jobs of its notebooks beside it.',
  pages: [{ path: 'notebooks', view: NotebooksPage, title: 'Notebooks' }],
  across: NotebooksAcross,
}

const VAULT: Screen = {
  number: 30,
  label: 'Vault',
  path: 'vault',
  go: 'S V',
  also: ['password'],
  about: 'Profiles, and their secrets copied without being shown.',
  pages: [
    { path: 'vault', view: VaultPage, title: 'Vault' },
    { path: 'vault/:profile', view: ProfilePage, title: 'Profile' },
  ],
  across: VaultAcross,
}

const TENANTS: Screen = {
  number: 32,
  label: 'Tenants and settings',
  path: 'tenants',
  go: 'S T',
  about: 'The tenants, and the settings of each.',
  pages: [
    { path: 'tenants', view: TenantsPage, title: 'Tenants and settings', global: true },
    { path: 'tenants/:name', view: TenantPage, title: 'Tenant', global: true },
  ],
}

const PROMOTE: Screen = {
  number: 31,
  label: 'Promote',
  path: 'promote',
  go: 'S P',
  about: 'Copy work from a tenant to personal, after a scan.',
  pages: [{ path: 'promote', view: PromotePage, title: 'Promote' }],
  across: PromoteAcross,
}

const KNOWLEDGE: Screen = {
  number: 9,
  label: 'Knowledge home',
  path: 'knowledge',
  go: 'H',
  about: 'The way into the documents and the library.',
  pages: [{ path: 'knowledge', view: KnowledgePage, title: 'Knowledge base' }],
  across: KnowledgeAcross,
}

const DOCUMENTS: Screen = {
  number: 10,
  label: 'Document page',
  path: 'documents',
  go: 'E',
  about: 'Read and edit a document.',
  pages: [
    { path: 'documents', view: LastDocument, title: 'Document page' },
    { path: 'documents/:id', view: DocumentPage, title: 'Document' },
  ],
  across: KnowledgeAcross,
}

const DAILY: Screen = {
  number: 11,
  label: 'Daily log',
  path: 'daily',
  go: 'Y',
  about: 'A page for each day.',
  pages: [
    { path: 'daily', view: DailyPage, title: 'Daily log' },
    { path: 'daily/:day', view: DailyPage, title: 'Daily log' },
  ],
  across: DailyAcross,
}

const GRAPH: Screen = {
  number: 13,
  label: 'Knowledge graph',
  path: 'graph',
  go: 'G',
  about: 'Every artifact of a level, and the links between them.',
  pages: [{ path: 'graph', view: GraphPage, title: 'Knowledge graph' }],
  across: GraphAcross,
}

export const STORAGE: Screen = {
  number: 33,
  label: 'Storage, Doctor and backups',
  path: 'storage',
  go: 'S D',
  about: 'Scopes and their files, what they take, what Doctor finds, backups, and the trash.',
  pages: [
    { path: 'storage', view: ScopesPage, title: 'Scopes' },
    { path: 'storage/usage', view: UsagePage, title: 'Storage usage' },
    { path: 'storage/doctor', view: DoctorPage, title: 'Doctor' },
    { path: 'storage/backups', view: BackupsPage, title: 'Backups' },
    { path: 'storage/trash', view: TrashPage, title: 'Trash' },
    { path: 'storage/scopes/:scope', view: ScopePage, title: 'Scope' },
  ],
  across: StorageAcross,
}

export const GLOBAL: Screen = {
  number: 34,
  label: 'Global schedule and metrics',
  path: 'global',
  go: '0',
  about: 'Every level side by side in counts, sizes and times, and nothing of what is in a tenant.',
  pages: [{ path: 'global', view: EveryLevelPage, title: 'Global' }],
}

export const GROUPS: Group[] = [
  {
    name: 'Home',
    screens: [
      TODAY,
      {
        number: 2, label: 'Inbox', path: 'inbox', go: 'I', about: 'What was captured, to be sorted.',
        pages: [{ path: 'inbox', view: InboxPage, title: 'Inbox' }], across: InboxAcross,
      },
      {
        number: 3, label: 'Quick capture', path: 'capture', about: 'Keep a thought, a task or a link from anywhere.',
        pages: [{ path: 'capture', view: CapturePage, title: 'Quick capture' }], across: CapturePage,
      },
      SEARCH,
      {
        number: 5, label: 'Weekly review', path: 'review', go: 'W',
        about: 'Go through the week that was, and plan or drop what is still open.',
        pages: [{ path: 'review', view: WeeklyPage, title: 'Weekly review' }, { path: 'review/:week', view: WeeklyPage, title: 'Weekly review' }],
        across: WeeklyAcross,
      },
    ],
  },
  {
    name: 'Work',
    screens: [
      TASKS,
      SCHEDULE,
      INITIATIVES,
    ],
  },
  {
    name: 'Knowledge base',
    screens: [
      KNOWLEDGE,
      DOCUMENTS,
      DAILY,
      LIBRARY,
      GRAPH,
      TEMPLATES,
      REVIEW,
    ],
  },
  {
    name: 'Design space',
    screens: [
      {
        number: 16,
        label: 'Design library',
        path: 'designs',
        go: 'D L',
        about: 'Every design, with its stage, its baseline and its review checklist.',
        pages: [{ path: 'designs', view: LibraryPage, title: 'Design library' }],
        across: DesignsAcross,
      },
      {
        number: 17,
        label: 'New design',
        path: 'designs/new',
        go: 'D N',
        about: 'Start a design from a template.',
        pages: [{ path: 'designs/new', view: NewDesignPage, title: 'New design' }],
        across: DesignsAcross,
      },
      {
        number: 18,
        label: 'Design page',
        path: 'design',
        go: 'D P',
        about: 'Read and edit a design, its diagrams drawn live.',
        pages: [
          { path: 'design', view: LastDesign, title: 'Design page' },
          { path: 'design/:id', view: DocumentPage, title: 'Design' },
        ],
        across: DesignsAcross,
      },
    ],
  },
  {
    name: 'Data',
    screens: [
      LAKES,
      later(20, 'Sources', 'sources', 'D S', 'Where data comes from.'),
      QUERIES,
      PIPELINES,
      later(23, 'Dictionaries', 'dictionaries', 'D I', 'What tables and columns mean.'),
    ],
  },
  {
    name: 'Build',
    screens: [
      PROJECTS,
      NOTEBOOKS,
      TOOLS,
      RUNTIMES,
    ],
  },
  {
    name: 'Operations',
    screens: [
      RUNS,
      ARTIFACTS,
    ],
  },
  {
    name: 'Safety and admin',
    screens: [
      VAULT,
      PROMOTE,
      TENANTS,
      STORAGE,
    ],
  },
]

/** What Global's menu has: the pages that are its own. Every other screen asks there which level it is to be of,
 * and is in no menu: its address leads to it, and G and its letters. */
export const AT_GLOBAL: readonly { screen: Screen; label: string }[] = [
  { screen: GLOBAL, label: 'Overview' },
  { screen: SCHEDULE, label: 'Schedule' },
  { screen: TENANTS, label: 'Tenants' },
  { screen: STORAGE, label: 'Doctor and backups' },
]

/** All that was opened lately in a level. It is in no group: the line under Recent, which has the last eight,
 * leads there. */
export const RECENT: Screen = {
  label: 'Recent',
  path: 'recent',
  also: ['opened lately', 'visited'],
  about: 'The last hundred pages that were opened in a level, by day.',
  pages: [{ path: 'recent', view: RecentPage, title: 'Recent' }],
}

/** The screen that the console opens on. */
export const FIRST = TODAY

export const SCREENS: readonly Screen[] = [...GROUPS.flatMap((g) => g.screens), GLOBAL, RECENT]

/** The screen an address after the level belongs to. */
export function screenAt(path: string): Screen | undefined {
  const at = (screen: Screen) => [screen.path, ...(screen.pages ?? []).map((p) => p.path.split('/:')[0])]
  return (
    SCREENS.find((s) => s.path === path) ??
    SCREENS.find((s) => at(s).some((p) => path === p || path.startsWith(`${p}/`)))
  )
}
