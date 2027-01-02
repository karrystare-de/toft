// The server's own answers of real runs and artifacts (answers.json:
// tests/unit/console/test_answers.py writes them, and fails when they differ), held to the page's
// types.
import type { Counts } from '../src/counts'
import type { GraphAnswer } from '../src/graph/shapes'
import type { Answer as ManyAnswer } from '../src/screens/artifacts/many'
import type { Pages } from '../src/pages'
import type { ArtifactCount, ArtifactPage, Found, Hits, Saved, Words } from '../src/screens/artifacts/shapes'
import type { Carried, Day, Started as LogStarted } from '../src/screens/daily/shapes'
import type { Offered } from '../src/screens/designs/initiatives'
import type { Counts as DesignCounts, Design, Library as Designs, ProjectMade, Templates } from '../src/screens/designs/shapes'
import type { Aside, Backlinks, BrokenLinks, Diff, Document, Drafted, Found as Documents, FoundInTexts, Linkable, MadeTask, Mentioned, MissingSections, Named, Preview, Renamed, Saved as Kept, Unlinked, Versions, Words as DocumentWords } from '../src/screens/documents/shapes'
import type { Counts as InitiativeCounts, Found as Initiatives, In, Linked, StatusSet as InitiativeSet, Whole as Initiative } from '../src/screens/initiatives/initiatives'
import type { Captured, Found as Waiting, Sorted } from '../src/screens/inbox/shapes'
import type { Found as Queue, SaidRight, Ticked as QuestionTicked } from '../src/screens/review/shapes'
import type { Call, Listed, Past } from '../src/screens/promote/shapes'
import type { Command, Log, Preset, PresetLine, Run, RunPage, Saved as Saved_, Session } from '../src/screens/runs/shapes'
import type { Deep, From } from '../src/screens/search/deeper'
import type { Begun, Form, Made, Problem, Started } from '../src/screens/search/form'
import type { Operation } from '../src/screens/search/operations'
import type { BegunRows, Diff as SqlDiff, Drafted as Drafted_, LakeNames, LastRuns, LastText, Library, OnWhat, ProfileNames, QueryAnswer, Remembered, Told as RowsTold, Typed, Yes } from '../src/screens/queries/shapes'
import type { Answer as JobAnswer, Fact, Lakes, Last, Link, RuleQuery, Table, Versions as TableVersions } from '../src/screens/lakes/shapes'
import type { Beside, State as NotebooksState } from '../src/screens/notebooks/shapes'
import type { Added, Found as LibraryFound, LibraryFile, Lines, Looked, Plan, Shown } from '../src/screens/library/shapes'
import type { Answer as PipelineAnswer, Diff as PipelineDiff, Listed as Pipelines, Pipeline, Revisions, Runs as PipelineRuns } from '../src/screens/pipelines/shapes'
import type { Look as LookAtNew } from '../src/screens/pipelines/newone'
import type { Uses } from '../src/screens/pipelines/uses'
import type { Folder as Files, GitLine, Listed as Projects, Place, Project } from '../src/screens/projects/shapes'
import type { Listed as Runtimes, Runtime, Sizes } from '../src/screens/runtimes/shapes'
import type { Brought, Changed as EntryChanged, Free, Entry, Found as Schedule, Plan as SchedulePlan, Reading, Whole as WholeEntry } from '../src/screens/schedule/shapes'
import type { Backups, Emptying, Folder, Help, Look, OneScope, Scopes, TrashFound, Used } from '../src/screens/storage/shapes'
import type { Added as AddedTask, Counts as TaskCounts, DueSet, Found as Tasks, LineRead, PrioritySet, StatusSet, Task, Updated, Whole } from '../src/screens/tasks/tasks'
import type { MyFree, Numbers, Week } from '../src/screens/global/shapes'
import type { Saved as TemplateSaved, Template, Templates as OwnTemplates, Version } from '../src/screens/templates/shapes'
import type { Changed as TenantChanged, Coloured, Coming, Settings, Tenant, WordsChanged } from '../src/screens/tenants/shapes'
import type { Answer as WeekAnswer, Counts as WeekCounts, FinishDone, Finished, Name as WeekPart, Parts as WeekParts } from '../src/screens/weekly/shapes'
import type { Answer as DayAnswer, Counts as DayCounts, Name as DayPart, Parts as DayParts, StartAnswer, StartCounts, Ticked, Update } from '../src/screens/today/shapes'
import type { Tool } from '../src/screens/tools/tools'
import type { Listed as Zips, OneSize } from '../src/screens/tools/zips'
import type { Copied as UsedHere, FromPersonal, Look as UseLook, Original } from '../src/screens/use/shapes'
import type { Changed as ProfileChanged, Copied, Forms, OnClipboard, OneProfile, Profile } from '../src/screens/vault/shapes'
import type { Issue } from '../src/api'
import type { Call as FollowedCall } from '../src/following'
import type { Start } from '../src/levels'
import type { Listed as Undoable, Told as Made_ } from '../src/undos'
import answers from './answers.json'

/** What each answer may say besides. */
type Warned = { warnings: Issue[] } & Made_
/** `T` as JSON's own type has it: one of a few words is any text. */
type Told<T> = T extends string ? string : T extends readonly (infer One)[] ? Told<One>[] : T extends object ? { [Key in keyof T]: Told<T[Key]> } : T
/** Each has settings of its own: JSON's type of several has them all, some undefined. */
type SavedProfile = Omit<Told<Profile>, 'settings' | 'connector'> & { settings: object; connector: object }
type SavedOne = Omit<Told<OneProfile>, 'profile'> & { profile: SavedProfile }
/** A page of an artifact, as JSON has it: a word of a few is any word there. */
type AsAPage = Omit<ArtifactPage, 'links' | 'whereabouts'> & { links: object[]; whereabouts: object }
interface Real {
  use: Record<'look' | 'again' | 'pinned', UseLook & { from: string }> & Record<'copy' | 'query' | 'document', UsedHere> & Record<'taken' | 'refused', { error: Issue }>
    & Record<'of_unchanged' | 'of_query' | 'of_document' | 'of_preset', { original: Original | null }>
  start: Start
  runs: RunPage & Warned
  counts: Counts & Warned
  run: Record<keyof typeof answers.run, Run>
  log: Record<keyof typeof answers.log, Log>
  sessions: { sessions: Session[] } & Warned
  refused: { error: Issue }
  artifacts: Found & Warned
  artifact_counts: { counts: ArtifactCount[] } & Warned
  words: Words & Warned
  artifact: Record<keyof typeof answers.artifact, AsAPage>
  touched: RunPage & Warned
  changed: Warned
  search: Hits & Warned
  matches: { artifacts: number; more: boolean } & Warned
  elsewhere: Record<From, Told<Deep> & Warned> & { closest: Pick<Hits, 'artifacts'> & Warned }
  graph: { level: GraphAnswer & Warned; near: GraphAnswer & Warned }
  views: Saved & Warned
  pages: Pages & Warned
  at_once: Record<'tag' | 'untag' | 'archive', ManyAnswer & Warned>
  operations: Operation[]
  forms: Record<keyof typeof answers.forms, Told<Omit<Form, 'fields'>> & { fields: object[] }>
  begun: Record<keyof typeof answers.begun, Begun & Warned>
  ended: Record<keyof typeof answers.ended, Started>
  again: Record<keyof typeof answers.again, Told<Omit<Made, 'fields' | 'values'>> & { fields: object[]; values: object }>
  reran: Run
  command: Command & Warned
  presets: { presets: PresetLine[] } & Warned
  preset: Preset & Warned
  saved: Saved_ & Warned
  changes: Undoable[]
  calls: (Told<FollowedCall> & { ended_at: string | null })[]
  tenants: { tenants: Tenant[]; next: Coming } & Warned
  settings: Record<keyof typeof answers.settings, Settings & Warned>
  words_saved: WordsChanged & Warned
  words_undone: Omit<WordsChanged, 'changed'> & Warned
  words_refused: { error: Issue }
  word_refused: { error: Issue }
  tenant_made: TenantChanged & Warned
  tenant_refused: { error: Issue }
  tenant_archived: TenantChanged & Warned
  tenant_coloured: Coloured & Warned
  archived_tasks: { found: Told<Tasks> & Warned; page: Told<Whole> & Warned }
  tenant_command: { command: string } & Warned
  global: Record<'every' | 'acme', Numbers & Warned> & { week: Week & Warned; mine: Told<{ entries: Entry[] }> & Warned; free: MyFree & Warned }
  library: {
    added: Added & Warned
    there: Added & Warned
    there_trashed: Added & Warned
    taken: { error: Issue }
    list: Told<LibraryFound> & Warned
    deleted: { restore_by: string } & Warned
    page: Record<Exclude<keyof typeof answers.library.page, 'none'>, Told<LibraryFile> & Warned> & { none: { error: Issue } }
    artifact: AsAPage
    text: Lines & Warned
    plan: Told<Plan> & Warned
    looked: Looked & Warned
    not_there: { error: Issue }
    shown: { shown: Record<string, Shown | null> } & Warned
    another: { error: Issue }
    given_back: { title: string; moved: boolean } & Warned
    sourced: { was: string | null; source: string | null } & Warned
    renamed: { title: string; was: string; changed: number } & Warned
  }
  promote: {
    list: Listed & Warned
    count: { things: number } & Warned
    found: Call
    refused: Call
    clean: Call
    copied: Call
    before: { copies: Past[]; more: boolean } & Warned
  }
  documents: {
    made: { id: string; title: string }
    saved: Kept
    named: { version: number; name: string }
    drafted: Drafted
    aside: Aside
    missing: MissingSections
    sections_added: MissingSections
    none_missing: MissingSections
    fielded: { fields: Record<string, string> }
    kinded: { was: string; edit: number }
    deleted: { restore_by: string }
    words: DocumentWords & Warned
    list: Documents & Warned
    texts: FoundInTexts & Warned
    kind_many: ManyAnswer & Warned
    trash: Documents & Warned
    document: Document & Warned
    same: Document & Warned
    trashed: Document & Warned
    versions: Versions & Warned
    diff: Diff & Warned
    stale: { error: Issue }
    linked: AsAPage
    followed: { names: Named | null } & Warned
    named_nothing: { names: Named | null } & Warned
    preview: Preview & Warned
    preview_nothing: Preview & Warned
    backlinks: Backlinks & Warned
    linkable: Linkable & Warned
    renamed: Renamed & Warned
    reworded: Drafted & Warned
    unlinked: Unlinked & Warned
    broken: BrokenLinks & Warned
    mentioned: Mentioned & Warned
    mention_changed: { error: Issue }
  }
  designs: {
    made: { id: string; title: string } & Warned
    marked: { baseline: number; undo: string } & Warned
    ticked: { ticked: number; lines: number; undo: string } & Warned
    again: { ticked: number; note: string } & Warned
    added: { line: number; undo: string } & Warned
    secret: { error: Issue }
    no_line: { error: Issue }
    taken: { error: Issue }
    personals: { error: Issue }
    templates: Templates & Warned
    list: Designs & Warned
    initiatives: { initiatives: Offered[] } & Warned
    counts: DesignCounts & Warned
    design: Design & Warned
    document: Document & Warned
    of_personal: Design & Warned
  }
  daily: {
    none: Day & Warned
    before: Day & Warned
    started: LogStarted & Warned
    offered: Day & Warned
    carried: Carried & Warned
    answered: Day & Warned
    merged: Drafted & Warned
    earlier: Day & Warned
    month: Day & Warned
    misread: { error: Issue }
    left: Carried & Warned
    undone: { removed: number; stay: number } & Warned
    refused: { error: Issue }
    log: Document & Warned
  }
  due: Told<{ tasks: Task[]; total: number }> & Warned
  tools: {
    list: { operations: Told<Tool>[] } & Warned
    saved: Saved_ & Warned
    taken: { error: Issue }
    presets: { presets: PresetLine[] } & Warned
    command: Command & Warned
    wrong: { problems: Problem[] } & Warned
  }
  zips: {
    made: Started
    again: Started
    list: Told<Zips> & Warned
    sizes: { kit: string; sizes: Told<OneSize>[] } & Warned
    one: { id: string; name: string; media: string; bytes: number } & Warned
    deleted: { id: string; kit: string; file: string; bytes: number } & Warned
    gone: { error: Issue }
  }
  storage: {
    scopes: Scopes & Warned
    scope: Record<keyof typeof answers.storage.scope, OneScope & Warned>
    files: { top: Folder & Warned; empty: Folder & Warned; gone: { error: Issue } }
    used: Used & Warned
    trashed: AsAPage & Warned
    backups: Backups & Warned
    plans: Record<keyof typeof answers.storage.plans, Started>
    doctor: { look: object } & Warned
    no_look: { look: null } & Warned
  }
  trash: { list: TrashFound & Warned; emptying: Emptying & Warned; place: Help & Warned }
  names: Record<'none' | 'tables' | 'columns', Told<ProfileNames>> & Record<'begun' | 'asks' | 'read', Begun & { yes: Yes | null }> & Record<'done' | 'cancelled' | 'late', Started> & { forgotten: { forgotten: number }; changed: { error: Issue & { hint: string } } }
  scratch: {
    page: OnWhat & Warned
    held: OnWhat & Warned
    binds: { binds: string[] } & Warned
    asks: BegunRows & Warned
    open: BegunRows & Warned
    begun: BegunRows & Warned
    change: { error: Issue }
    lakes_change: RowsTold & Warned
    ran: { texts: LastText[] } & Warned
    names: Omit<LakeNames, 'tables'> & { tables: { lake: string; name: string; columns: string[][] }[] } & Warned // a file has lists, and no pairs
  }
  queries: {
    library: Library & Warned
    searched: Library & Warned
    last: LastRuns & Warned
    query: Record<keyof typeof answers.queries.query, QueryAnswer & Warned>
    earlier: QueryAnswer & Warned
    diff: SqlDiff & Warned
    compared: SqlDiff & Warned
    saved: { rev: number; latest: number } & Warned
    conflict: { error: Issue }
    begun: BegunRows & Warned
    asks: BegunRows & Warned
    wrong: BegunRows & Warned
    rows: Record<keyof typeof answers.queries.rows, RowsTold & Warned>
    cells: { texts: string[] } & Warned
    save_form: Told<Omit<Form, 'fields'>> & { fields: object[] }
    all_saved: Started
    over_lakes: { query: QueryAnswer & Warned; rows: RowsTold & Warned; uses: Uses & Warned; save_form: Told<Omit<Form, 'fields'>> & { fields: object[] } }
    typed: {
      [asked in 'none' | 'some' | 'new']: { typed: Typed } & Warned
    } & {
      [sent in 'drafted' | 'drafted_new' | 'late' | 'same' | 'partly']: Drafted_ & Warned
    } & {
      [refused in 'stale' | 'secret']: { error: Issue }
    } & {
      remembered: { run: Remembered } & Warned
      query: QueryAnswer & Warned
      library: Library & Warned
    }
  }
  lakes: {
    list: Lakes & Warned
    facts: { tables: Fact[]; left: string[] } & Warned
    last: Last & Warned
    count: { lakes: number; tables: number } & Warned
    broken: { refused: Run; check: Run; form: Told<Omit<Made, 'fields' | 'values'>> & { fields: object[]; values: object }; again: Started }
    table: Record<keyof typeof answers.lakes.table, Table & Warned>
    history: TableVersions & Warned
    rule_query: RuleQuery & Warned
    links: { links: Link[]; level: string } & Warned
    gone: { error: Issue }
    noted: { note: string | null } & Warned
    note_conflict: { error: Issue }
    begun: Begun & Warned
    summary: JobAnswer
    checked: JobAnswer
    contract_form: Told<Omit<Form, 'fields'>> & { fields: object[] }
    save_form: Told<Omit<Form, 'fields'>> & { fields: object[] }
    not_saved: Started
    all_saved: Started
    set: Started
    refused: Started
  }
  many: {
    read: Told<LineRead> & Warned
    kept: Told<LineRead> & Warned
    added: Told<AddedTask> & Warned
    dry: DueSet & Warned
    day: DueSet & Warned
    changed: DueSet & Warned
    priority: Told<PrioritySet> & Warned
  }
  new_task: { form: Told<Form> & Warned; refused: Told<Started> & Warned }
  tasks: {
    found: Told<Tasks> & Warned
    counts: TaskCounts & Warned
    page: Record<keyof typeof answers.tasks.page, Told<Whole> & Warned>
    waits: Told<StatusSet> & Warned
    dry: Told<StatusSet> & Warned
    done: Told<StatusSet> & Warned
    renamed: Updated & Warned
    refused: { error: Issue }
  }
  initiatives: {
    found: Told<Initiatives> & Warned
    with_archived: Told<Initiatives> & Warned
    counts: InitiativeCounts & Warned
    page: Record<keyof typeof answers.initiatives.page, Told<Initiative> & Warned>
    form: Record<'create' | 'update', Told<Form> & Warned>
    of_a_task: { id: string; initiatives: In[] } & Warned
    ended: Told<InitiativeSet> & Warned
    linked: Linked & Warned
    unlinked: Linked & Warned
    refused: { error: Issue }
  }
  projects: {
    list: Projects & Warned
    git: { projects: GitLine[] } & Warned
    count: { projects: number; failing: number } & Warned
    form: Told<Omit<Form, 'fields'>> & { fields: object[] }
    place: { fx: Place & Warned; mine: Place & Warned; torn: { error: Issue } }
    one: Told<Project> & Warned
    bare: Told<Project> & Warned
    torn: Told<Project> & Warned
    gone: { error: Issue }
    files: Told<Files> & Warned
    inner: Told<Files> & Warned
    runs: RunPage & Warned
    reset: Started
    update: Started
    failed: Started
    refused: Started
  }
  runtimes: {
    list: Told<Omit<Runtimes, 'runtimes'>> & { runtimes: object[] } & Warned
    count: { runtimes: number; found: number; bytes: number; left: number } & Warned
    one: Record<keyof typeof answers.runtimes.one, Told<Omit<Runtime, 'findings'>> & { findings: object[] } & Warned>
    gone: { error: Issue }
    sizes: Sizes & Warned
    /** Of a reset while its uv runs, and of who asks that it is cancelled. */
    resetting: { now: Started; cancel: { error: Issue } }
  }
  schedule: {
    [Key in 'week' | 'month' | 'today' | 'summer' | 'autumn' | 'empty']: Told<Schedule> & Warned
  } & {
    plan: Told<SchedulePlan> & Warned; free: Free & Warned; counts: { week: number } & Warned
    entry: Record<keyof typeof answers.schedule.entry, Told<WholeEntry> & Warned>
    read: { [Key in 'new' | 'every' | 'day']: Told<Extract<Reading, { wrong: null }>> & Warned } & { wrong: Extract<Reading, { wrong: object }> & Warned }
    brought: Told<Brought> & Warned
    created: Told<EntryChanged> & Warned; moved: Told<EntryChanged> & Warned; put_back: Told<EntryChanged> & Warned
    refused: { error: Issue }; missing: { error: Issue }
    notes: { document: string; title: string; made: boolean } & Warned; noted: { document: string; title: string; made: boolean } & Warned
    removed: { id: string; title: string; one_day: boolean } & Warned
    gone: Told<WholeEntry> & Warned
    of_the_totals: string
  }
  inbox: {
    empty: Waiting & Warned
    found: Waiting & Warned
    made: Record<keyof typeof answers.inbox.made, Told<Captured> & Warned>
    dry: Sorted & Warned
    sorted: Sorted & Warned
    deleted: Sorted & Warned
    refused: { error: Issue }
    counts: { waiting: number } & Warned
  }
  in_text: { shown: { shown: Record<string, Shown | null> } & Warned; task_made: MadeTask & Warned }
  weekly: {
    empty: { [part in WeekPart]: Told<WeekAnswer<part>> & Warned }
    whole: { [part in WeekPart]: Told<WeekAnswer<part>> & Warned }
    last: { [part in WeekPart]: Told<WeekAnswer<part>> & Warned }
    update: Told<{ day: string; update: Update }> & Warned
    counts: WeekCounts & Warned
    planned: Told<DueSet> & Warned
    dropped: Told<StatusSet> & Warned
    filed: Told<Sorted> & Warned
    coming: { error: Issue }
    refused: { error: Issue }
    finish: Told<FinishDone> & Warned
    finished: { [part in WeekPart]: Told<WeekAnswer<part>> & Warned }
    trashed: Told<Finished>
    gone: Told<Finished>
  }
  review: {
    empty: Queue & Warned
    found: Queue & Warned
    counts: { waiting: number } & Warned
    right: Told<SaidRight> & Warned
    ticked: Told<QuestionTicked> & Warned
    refused: { error: Issue }
  }
  templates: {
    builtin: { list: OwnTemplates & Warned; page: Told<Template> & Warned }
    first: TemplateSaved & Warned
    saved: TemplateSaved & Warned
    /** A save of what is there already, which is no change and has no Undo. */
    same: TemplateSaved & { warnings: Issue[] }
    list: OwnTemplates & Warned
    personal: OwnTemplates & Warned
    counts: { own: number } & Warned
    page: Told<Template> & Warned
    earlier: Told<Template> & Warned
    /** Personal's, in a tenant: before and after it is copied, and the copy. */
    theirs: Told<Template> & Warned
    copied_from: Told<Template> & Warned
    copied: Told<Template> & Warned
    copy: UsedHere & Warned
    versions: { versions: Version[] } & Warned
    unknown: { error: Issue }
    unnamed: { error: Issue }
    changed: { error: Issue }
    /** A save that leaves out sections that toft itself reads. */
    warned: TemplateSaved & { warnings: Issue[] }
    reset: Omit<TemplateSaved, 'version'> & Warned
  }
  start_here: { [Key in 'empty' | 'some' | 'all' | 'ready' | 'lake_gone']: Told<StartAnswer> & Warned } & { theirs: FromPersonal & Warned; theirs_unread: FromPersonal & Warned; dismissed: { put_away: boolean } & Warned; counts: Required<StartCounts> & Warned; lake: { name: string; kind: string } }
  today: {
    empty: { [part in DayPart]: Told<DayAnswer<part>> & Warned }
    whole: { [part in DayPart]: Told<DayAnswer<part>> & Warned }
    update: Told<{ day: string; update: Update }> & Warned
    counts: DayCounts & Warned
    ticked: Told<Ticked> & Warned
    changed: { error: Issue }
    line: Told<{ id: string; at: string; added: boolean }> & Warned
    seen: Told<{ seen: number; left: number }> & Warned
    after: Told<DayAnswer<'failures'>> & Warned
    /** The log once the line that is under another one is ticked, after the first. */
    nested: Told<DayTold['log']> & Warned
  }
  notebooks: {
    none: NotebooksState & Warned
    running: NotebooksState & Warned
    silent: NotebooksState & Warned
    stopped: NotebooksState & Warned
    not_installed: { error: Issue }
    alone: Beside & Warned
    beside: Beside & Warned
  }
  pipelines: {
    list: Pipelines & Warned
    count: { pipelines: number; failed: number } & Warned
    uses: Uses & Warned
    one: Record<keyof typeof answers.pipelines.one, Pipeline & Warned>
    earlier: Pipeline & Warned
    gone: { error: Issue }
    no_rev: { error: Issue }
    revisions: Revisions & Warned
    runs: Record<keyof typeof answers.pipelines.runs, PipelineRuns & Warned>
    diff: PipelineDiff & Warned
    sql: { sql: string; more: number } & Warned
    dry: { well: PipelineAnswer; failed: PipelineAnswer }
    ran: PipelineAnswer
    refused: PipelineAnswer
    forgotten: { error: Issue }
    made: Started & { report: { name: string; notebook: string; table: string } }
    taken: Started
    new: Record<keyof typeof answers.pipelines.new, Omit<LookAtNew, 'problems'> & { problems: (Issue & { param: string; use: string[] })[] } & Warned>
  }
  starts: {
    kinds: string[]
    design: Design & Warned
    document: Document & Warned
    page: AsAPage & Warned
    stopped: Design & Warned
    name_taken: { error: Issue }
    name_invalid: { error: Issue }
    text_changed: { error: Issue }
    started: ProjectMade & Warned
    started_page: AsAPage & Warned
  }
  vault: {
    list: { profiles: SavedProfile[] } & Warned
    one: Record<keyof typeof answers.vault.one, SavedOne & Warned>
    archived: SavedOne & Warned
    gone: { error: Issue }
    forms: Told<Forms> & Warned
    count: { profiles: number } & Warned
    added: ProfileChanged & Warned
    edited: ProfileChanged & Warned
    was_archived: ProfileChanged & Warned
    copied: Copied & Warned
    on: Told<OnClipboard> & Warned
    tested: Record<keyof typeof answers.vault.tested, Started>
    taken: { error: Issue }
    in_settings: { error: Issue }
    command: { command: string; lacks: string[]; folder: boolean } & Warned
  }
}
export const REAL: Real = answers
/** What they hold that JSON can't say the type of: one of a few words. */
export const formOf = (name: keyof typeof answers.forms): Form => REAL.forms[name] as Form
export const madeOf = (name: keyof typeof answers.again): Made => REAL.again[name] as Made
export const TASKS = REAL.tasks.found as Tasks
export const taskOf = (name: keyof typeof answers.tasks.page): Whole => REAL.tasks.page[name] as Whole
export const setOf = (name: 'waits' | 'dry' | 'done'): StatusSet => REAL.tasks[name] as StatusSet
export const INITIATIVES = REAL.initiatives.found as Initiatives
export const initiativeOf = (name: keyof typeof answers.initiatives.page): Initiative => REAL.initiatives.page[name] as Initiative
export const projectOf = (name: 'one' | 'bare' | 'torn'): Project => REAL.projects[name] as Project
export const RUNTIMES = REAL.runtimes.list as Runtimes
export const runtimeOf = (name: keyof typeof answers.runtimes.one): Runtime => REAL.runtimes.one[name] as Runtime
export const weekOf = (name: 'week' | 'month' | 'today' | 'summer' | 'autumn' | 'empty'): Schedule => REAL.schedule[name] as Schedule
export const entryOf = (name: keyof typeof answers.schedule.entry): WholeEntry => REAL.schedule.entry[name] as WholeEntry
/** A day as each of its parts is told: of a level that holds nothing, and of one with some of everything. */
export type DayTold = { [part in DayPart]: DayAnswer<part> & { [one in part]: DayParts[one] } }
export const DAYS = { empty: REAL.today.empty as DayTold, whole: REAL.today.whole as DayTold }
export const NESTED = REAL.today.nested as DayTold['log']
/** A week as each of its parts is told: of a level that holds nothing, of one with some of everything, and the
 * week before that. */
export type WeekTold = { [part in WeekPart]: WeekAnswer<part> & { [one in part]: WeekParts[one] } }
export const WEEKS = { empty: REAL.weekly.empty as WeekTold, whole: REAL.weekly.whole as WeekTold, last: REAL.weekly.last as WeekTold, finished: REAL.weekly.finished as WeekTold }
/** What a week that is finished says of that, by where its document is. */
export const FINISHED = { there: WEEKS.finished.done.finished as Finished, trash: REAL.weekly.trashed as Finished, gone: REAL.weekly.gone as Finished }
export const LOOK = REAL.storage.doctor.look as Look
export const artifactOf = (name: keyof typeof answers.artifact): ArtifactPage => REAL.artifact[name] as ArtifactPage
const { vault: V } = REAL
const ones = Object.fromEntries(Object.entries(V.one).map(([name, one]) => [name, one as OneProfile])) as Record<keyof typeof answers.vault.one, OneProfile>
/** The vault of a tenant: its profiles, a page of each, and what a form asks for on each platform. */
export const VAULT = {
  profiles: V.list.profiles as Profile[], pages: { ...ones, 'old-dwh': V.archived as OneProfile }, forms: V.forms as Forms, copied: V.copied, on: V.on as OnClipboard,
}
