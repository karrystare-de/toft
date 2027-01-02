// The whole page with a server made up for the test: what a person sees and presses, and what
// the server is asked.
import nodes from 'node:console' // the one that happy-dom writes to
import { createApp, nextTick, type App as VueApp } from 'vue'
import type { Router } from 'vue-router'
import { vi } from 'vitest'
import { forgetLeft } from '../src/asleft'
import { forgetPages } from '../src/pages'
import { naming } from '../src/pinning'
import { forgetSent, forgetToft, type Issue } from '../src/api'
import App from '../src/App.vue'
import { forgetDrafts } from '../src/drafts'
import { broken, opened } from '../src/opened'
import { hide } from '../src/notices'
import { forgetPresses } from '../src/undoing'
import { forgetChanges, type Run } from '../src/undos'
import { type Call, forgetCalls, pace } from '../src/following'
import { meant } from '../src/letters'
import { type Level, start } from '../src/levels'
import { forgetConsole } from '../src/recognise'
import { newRouter } from '../src/router'
import '../src/screens/designs/pages' // loaded late by the page, and here before any test
import '../src/screens/inbox/pages'
import '../src/screens/initiatives/pages'
import '../src/screens/library/pages'
import '../src/screens/notebooks/pages'
import '../src/screens/pipelines/pages'
import '../src/screens/projects/pages'
import '../src/screens/queries/pages'
import '../src/screens/recent/pages'
import '../src/screens/review/pages'
import '../src/screens/runtimes/pages'
import '../src/screens/schedule/pages'
import '../src/screens/templates/pages'
import '../src/screens/today/pages'
import '../src/screens/weekly/pages'
import { forgetCalls as forgetStarted } from '../src/screens/calls/calls'
import '../src/screens/vault/pages'
import './selection'
import { forgetPromotes } from '../src/screens/promote/store'
import { awaited } from '../src/screens/search/started'
import { forgetSecond } from '../src/moment'
import { forgetCapture } from '../src/screens/inbox/capturing'
import { forgetUnderWay } from '../src/screens/inbox/underway'
import { forgetHeld } from '../src/screens/vault/clipboard'
import { forgetZips } from '../src/screens/tools/zips'
import { foundIn } from '../src/shell/findings'
import { forgetForms } from '../src/keptforms'
import { forgetPicks } from '../src/screens/inbox/sorting'
import { forgetUnsent } from '../src/unsent'
import { DraftServer } from './typing'

export interface Asked {
  method: string
  path: string
  query: Record<string, string>
  body: unknown
}
type Answer = object | ((asked: Asked) => unknown)
/** Answers by `METHOD /path` or `/path` (a GET). */
export type Answers = Record<string, Answer>

/** `over`: the console says that there is no use in trying it again; `at`: the place in the text that
 * was given. */
export const refused = (status: number, code: string, message: string, hint: string, more: Pick<Issue, 'over' | 'at'> = {}) =>
  new Response(JSON.stringify({ error: { code, message, hint, ...more } }), { status })

export const level = (name: string, number: number, colour: string | null, more: Partial<Level> = {}): Level => ({
  name, display_name: null, number, colour, status: 'active', archived_at: null, current: false, ...more,
})
export const START = {
  levels: [level('personal', 1, null), level('acme', 2, 'blue'), level('borealis', 3, 'brown')], selected: 'acme', toft: 'toft', version: '1.2.3', built: 'this',
}
const NO_RUNS = { runs: [], more: false, warnings: [] }
const NO_COUNTS = { counts: [{ filter: 'total', value: null, runs: 0 }], warnings: [] }

/** The names of a profile's tables, of which none were loaded. */
export const NO_NAMES = { state: 'none', count: 0, loaded_at: null, more: false, left_out: 0, mark: null, whole: true, tables: [], loading: null, warnings: [] }

/** Tuesday 22 December 2026, with no log on any day. */
export const TODAY = {
  today: '2026-12-22', day: '2026-12-22', id: null, title: null, status: null, restore_by: null, previous: null, next: null, read_only: false,
  days: [15, 16, 17, 18, 19, 20, 21, 22].map((day) => ({ day: `2026-12-${day}`, id: null })), offer: null,
}
const A_DAY = { day: '2026-12-22', week: 52, at: '2026-12-22T15:00:00.000+00:00', warnings: [] }
/** A part of a day that holds nothing. */
const FREE = {
  schedule: { entries: [], total: 0, now: '2026-12-22T15:00+01:00' },
  tasks: { due: [], total: 0, late: 0 },
  log: { id: null, title: null, status: null, restore_by: null, read_only: false, edit: null, has_plan: false, plan: [], plan_after: 0, plan_says_more: false, unticked: 0, unticked_elsewhere: 0, entries: [], log_before: 0, offer: null },
  running: { runs: [], total: 0 },
  failures: { runs: [], total: 0, since: '2026-12-19T15:00:00.000+00:00', back_to: null, older: 0 },
  inbox: { total: 0, captures: [] },
  pipelines: { behind: [], total: 0, not_known: 0 },
  backup: { newest: '2026-12-21T15:00:00.000+00:00', old: false, problems: [] },
}
const A_WEEK = { week: '2026-W52', first: '2026-12-21', last: '2026-12-27', over: false, day: '2026-12-22', at: '2026-12-22T15:00:00.000+00:00', finished: null, before: null, warnings: [] }
/** A part of a week in which nothing was. */
const NO_WORK = {
  done: { tasks: [], total: 0, dropped: 0 },
  open: { to_decide: 0, tasks: [], captures: [], planned: { last: '2027-01-03', total: 0, tasks: [] } },
  written: { documents: [], total: 0, logs: [] },
  failed: { runs: [], total: 0, still: 0 },
}
/** What a level with no artifacts and no operations answers. */
const NOTHING: Record<string, object> = {
  '/artifacts': { artifacts: [], more: false },
  '/artifacts/counts': { counts: [{ filter: 'total', value: null, artifacts: 0 }] },
  '/artifacts/words': { types: [], stages: [], links: [] },
  '/views': { views: [] },
  '/pages': { pins: [], recent: [], opened: 0 },
  '/commands': { operations: [] },
  '/presets': { presets: [] },
  '/tools': { operations: [] },
  '/zips': { zips: [], making: null, warnings: [] },
  '/storage/scopes': { scopes: [], personal: [], trash: { entries: 0, bytes: 0, oldest: null, trash_days: 7 }, left: 0 },
  '/storage/doctor': { look: null },
  '/storage/backups': { backups: [], dir: '/home/me/.toft-backups', keep_last: 10 },
  '/storage/trash': { trash: [], more: false, counts: { all: 0, past: 0, kept: 0 }, entries: 0, bytes: 0, past: 0, trash_days: 7 },
  '/storage/used': { scopes: 0, bytes: 0, left: 0 },
  ...Object.fromEntries(Object.entries(FREE).map(([part, says]) => [`/today/${part}`, { ...A_DAY, [part]: says }])),
  '/today/start/counts': { shows: false, there: 4, total: 4, put_away: false, not_known: 0 },
  '/today/start': { ...A_DAY, start: { shows: false, there: 4, total: 4, lines: [], put_away: false } }, // its first things are there: tests/start.test.ts
  '/today/counts': { due: 0, late: 0, running: 0, failures: 0, waiting: 0 },
  ...Object.fromEntries(Object.entries(NO_WORK).map(([part, says]) => [`/review/this/${part}`, { ...A_WEEK, [part]: says }])),
  '/review/counts': { finished: false, done: 0, to_decide: 0, written: 0, failed: 0, still: 0 },
  '/daily': TODAY,
  '/daily/today': TODAY,
  '/daily/due': { tasks: [], total: 0 },
  '/tasks': { tasks: [], total: 0, counts: {} },
  '/tasks/counts': { open: 0, in_progress: 0, waiting: 0, done: 0, dropped: 0, late: 0, today: 0, to_chase: 0 },
  '/initiatives': { initiatives: [], total: 0, counts: { active: 0, paused: 0, done: 0, dropped: 0, archived: 0 } },
  '/initiatives/names': { initiatives: [] },
  '/initiatives/counts': { active: 0, paused: 0, done: 0, dropped: 0, archived: 0 },
  '/search': { artifacts: [], more: false },
  '/queries': { queries: [], found: 0, own: 0, personal: 0, tags: [], drafts: [] },
  '/scratch': { profiles: [], left_s: null },
  '/scratch/ran': { texts: [] },
  '/queries/scratch/typed': { typed: { of: 'scratch', name: null, status: null, engine: null, after: null, bytes: null, typed_at: null, rev: null, description: null, sql: null, edit: 0, run: null } },
  '/designs': { designs: [], found: 0, open: 0, counts: [], projects: [] },
  '/designs/counts': { found: 0, open: 0, counts: [] },
  '/designs/templates': { templates: [] },
  '/templates': { templates: [], personal: [] },
  '/templates/counts': { own: 0 },
  '/review-queue': { unsorted: [], questions: [], stale: [], counts: { unsorted: 0, questions: 0, stale: 0 }, days: 90, kinds: [] },
  '/review-queue/counts': { waiting: 0 },
  '/lakes': { lakes: [], more: 0 },
  '/lakes/last': { writes: {}, named: {}, checks: {} },
  '/lakes/count': { lakes: 0, tables: 0 },
  '/library': { files: [], uses: {}, more: false },
  '/pipelines': { pipelines: [], more: 0 },
  '/pipelines/count': { pipelines: 0, failed: 0 },
  '/pipelines/uses': { pipelines: [], may: [], contracts: [], queries: [], said: [] },
  '/projects': { projects: [], more: 0 },
  '/projects/git': { projects: [] },
  '/projects/count': { projects: 0, failing: 0 },
  '/projects/place': { scope: '', there: false, holds: 0, git: false },
  '/runtimes': { runtimes: [], store_large_at: 2 ** 31 },
  '/runtimes/count': { runtimes: 0, found: 0, bytes: 0, left: 0 },
  '/runtimes/sizes': { runtimes: {}, store: null, left: 0 },
  '/runs/about': { runs: [], more: false },
  '/notebooks': { server: null },
  '/notebooks/beside': { session: null, jobs: [], more: false, others: [], more_others: 0 },
  '/vault': { profiles: [] },
  '/vault/count': { profiles: 0 },
  '/vault/forms': { platforms: [], classification_by_environment: {} },
  '/vault/copied': { copy: null, profile: null, field: null, state: null, left_s: 0 },
  '/search/matches': { artifacts: 0, more: false },
  '/search/sql': { artifacts: [], more: false },
  '/search/tasks': { artifacts: [], more: false },
  '/search/columns': { artifacts: [], more: false, left: 0, lost: 0, at: null },
  '/search/closest': { artifacts: [] },
  '/graph': { nodes: [], links: [], counts: [{ filter: 'total', value: null, count: 0 }], more_links: false },
  '/schedule': { from: '', to: '', zone: 'Europe/Oslo', now: '2026-12-22T16:00+01:00', entries: [], total: 0, tasks: [], clock_changes: [] },
  '/schedule/plan': { free: { free: [], full: [], hours: '09:00-17:00' }, unplanned: [] },
  '/schedule/counts': { week: 0 },
  '/settings': { promote_words: [], word_count: 0, changed_at: null, edit: 0, undo: null },
  '/api/tenants': { tenants: [], next: { number: 2, colour: 'blue' } },
  '/promote': { things: [], counts: [], words: 1 },
  '/promote/before': { copies: [], more: false },
  '/promote/count': { things: 0 },
  '/changes': { changes: [] },
  '/api/calls': { calls: [] },
  '/api/global': { at: '2026-12-22T14:00:00.000+00:00', levels: [], trends: [], unread: [] },
  '/api/global/week': { from: '2026-12-21', to: '2026-12-27', now: '2026-12-22T16:00+01:00', busy: [], unread: [] },
  '/week': { entries: [] },
  '/week/free': { free: [], hours: '09:00-17:00', days: ['Mon', 'Tue', 'Wed', 'Thu', 'Fri'] },
}

/** What an answer says of the run that changed something, for Ctrl+Z. */
export const madeBy = (run_id: string, more: Partial<Run> = {}): { runs_made: Run[] } =>
  ({ runs_made: [{ run_id, level: 'acme', operation: 'artifacts.tag', at: new Date().toISOString(), undoable: true, ...more }] })
/** The console, with what it says of the calls that pages started; it forgets those that ended and
 * that a page has shown (`seen`). */
export function callsTold(...first: Call[]) {
  const now = { calls: first }
  const seen: string[] = []
  const answers: Answers = {
    '/api/calls': () => ({ calls: now.calls }),
    'POST /api/calls/seen': ({ body }) => {
      const { ids } = body as { ids: string[] }
      seen.push(...ids)
      now.calls = now.calls.filter(({ id, status }) => status === 'running' || !ids.includes(id))
      return { calls: now.calls }
    },
  }
  return { now, seen, answers }
}
/** A call that a page started, as the console says it. */
export const callOf = (id: string, more: Partial<Call> = {}): Call => ({
  id, level: 'acme', operation: 'dataset.write', dry_run: false, run_id: `R${id}`, began_at: '2026-12-22T14:00:00+00:00', status: 'running', error: null, progress: null, can_cancel: false, ...more,
})
const backs = new Map<string, () => unknown>()
/** The same of a run of its own, which the console takes back by `back`. */
export function undoneBy(back: () => unknown = () => ({}), more: Partial<Run> = {}): { runs_made: Run[] } {
  const run = `RUN${backs.size + 1}`
  backs.set(run, back)
  return madeBy(run, more)
}
/** What the console says when it takes back the runs that are asked for, if `undoneBy` made them. */
function takenBack({ method, path, body }: Asked): unknown {
  const [, run = ''] = /\/changes\/([^/]+)\/undo$/.exec(path) ?? []
  if (method !== 'POST' || !backs.has(run)) return undefined
  return [run, ...(body as { with?: string[] }).with ?? []].map((one) => backs.get(one)?.()).at(-1) ?? {}
}

let app: VueApp | undefined
let router: Router | undefined
let shown: ShownPage | undefined

/** What a browser hands over with a paste or a drop: happy-dom's own tells nothing of its files. */
export const carrying = (files: readonly File[], folders: readonly string[] = [], words = ''): DataTransfer => ({
  types: [...(files.length || folders.length ? ['Files'] : []), ...(words ? ['text/plain'] : [])],
  items: [
    ...files.map((one) => ({ kind: 'file', getAsFile: () => one, webkitGetAsEntry: () => ({ isDirectory: false, name: one.name }) })),
    ...folders.map((name) => ({ kind: 'file', getAsFile: () => new File([], name), webkitGetAsEntry: () => ({ isDirectory: true, name }) })),
  ],
  getData: (type: string) => (type === 'text/plain' || type === 'Text' ? words : ''),
  dropEffect: 'move', // what a browser begins with
}) as unknown as DataTransfer
/** Have `target` hear of a paste or a drag with `data`; what was made of it. */
export function hand(what: 'paste' | 'dragover' | 'dragleave' | 'drop', target: Element, data: DataTransfer): Event & { dataTransfer?: DataTransfer } {
  const event = new Event(what, { bubbles: true, composed: true, cancelable: true })
  Object.defineProperty(event, what === 'paste' ? 'clipboardData' : 'dataTransfer', { value: data })
  target.dispatchEvent(event)
  return event
}

/** A file that the page sends, as `answers` has it: its `body` is the line that says what it is,
 * and its text (`bytes`). A test says how far it is (`gone`). */
export class SentFile {
  readonly upload: { onprogress?: (event: { loaded: number }) => void; onload?: () => void } = {}
  onload?: () => void
  onerror?: () => void
  onabort?: () => void
  status = 0
  responseText = ''
  stopped = false
  readonly #answer: (asked: Asked) => Promise<Response>
  #to = { method: '', path: '' }
  #type = ''
  #before = 0 // bytes of the line that says what it is

  constructor(answer: (asked: Asked) => Promise<Response>) {
    this.#answer = answer
  }

  open(method: string, path: string): void { this.#to = { method, path } }
  setRequestHeader(_name: string, value: string): void { this.#type = value }
  gone(bytes: number): void { this.upload.onprogress?.({ loaded: this.#before + bytes }) }
  /** The browser has sent all of it, and waits for the answer. */
  all(): void { this.upload.onload?.() }
  abort(): void {
    this.stopped = true
    this.onabort?.()
  }
  async send(all: Blob): Promise<void> {
    const text = await all.text()
    const at = text.indexOf('\n')
    this.#before = at + 1
    if (this.#type !== 'application/vnd.toft.file') throw new Error(`a file was sent as ${this.#type}`)
    try {
      const answer = await this.#answer({ ...this.#to, query: {}, body: { ...JSON.parse(text.slice(0, at)), bytes: text.slice(at + 1) } })
      if (this.stopped) return
      this.responseText = await answer.text()
      this.status = answer.status
      this.onload?.()
    } catch {
      this.onerror?.() // the connection was lost
    }
  }
}

export class ShownPage {
  readonly asked: Asked[] = []
  readonly answers: Answers
  /** What was typed on the page's forms and is not saved, as the server keeps it. */
  readonly drafts: DraftServer
  /** How its screens were left, as the server keeps it, by the address it is asked for at. */
  readonly left = new Map<string, Record<string, string>>()
  /** The files that were sent, in order. */
  readonly sent: SentFile[] = []
  /** The levels that it said its owner works in, in order. */
  readonly worked: string[] = []
  /** The addresses that a button opened a tab at. happy-dom would ask the network for each. */
  readonly tabs: string[] = []
  /** Its test is over. Vitest fails one that ran out of time, and doesn't stop it: what it still does
   * would reach the page of the next test, and fail that too. */
  isClosed = false

  constructor(answers: Answers, drafts = new DraftServer()) {
    this.answers = { '/api/start': START, ...answers }
    this.drafts = drafts
    vi.stubGlobal('fetch', (path: string, init?: RequestInit) => this.#answer(path, init))
    const { sent, tabs } = this
    vi.stubGlobal('open', (address: string) => { tabs.push(address); return null })
    const answer = (asked: Asked) => this.#say(asked)
    vi.stubGlobal('XMLHttpRequest', class extends SentFile {
      constructor() {
        super(answer)
        sent.push(this)
      }
    })
  }

  #answer(address: string, init: RequestInit = {}): Promise<Response> {
    const url = new URL(address, 'http://127.0.0.1')
    return this.#say({
      method: init.method ?? 'GET',
      path: url.pathname,
      query: Object.fromEntries(url.searchParams),
      body: init.body ? JSON.parse(String(init.body)) : undefined,
    }, init.signal)
  }

  /** How a screen was left, or that it is kept: `artifacts.screen` and `artifacts.keep_screen`. */
  #left({ method, path, body }: Asked): object | undefined {
    if (!/^\/api\/levels\/[^/]+\/screens\//.test(path)) return undefined
    const was = this.left.get(path) ?? {}
    if (method === 'GET' && path.endsWith('menu')) return { kept: was, everywhere: this.left.get('/api/levels/personal/screens/everywhere') ?? {} }
    if (method === 'GET') return { kept: was, names: {}, gone: [] }
    const kept = Object.fromEntries(Object.entries({ ...was, ...(body as { changed: Record<string, string> }).changed }).filter(([, value]) => value))
    this.left.set(path, kept)
    return { kept }
  }

  async #say(asked: Asked, signal?: AbortSignal | null): Promise<Response> {
    if (asked.path === '/api/worked') {
      this.worked.push((asked.body as { level: string }).level)
      const noted = this.answers['POST /api/worked']
      return new Response(JSON.stringify(typeof noted === 'function' ? noted(asked) : { noted: true }))
    }
    this.asked.push(asked)
    const name = asked.method === 'GET' ? asked.path : `${asked.method} ${asked.path}`
    let answer: unknown = this.answers[name] ?? this.#left(asked)
    if (answer === undefined && name.endsWith('/runs')) answer = NO_RUNS
    if (answer === undefined && name.endsWith('/runs/counts')) answer = NO_COUNTS
    if (answer === undefined && name.endsWith('/sessions')) answer = { sessions: [] }
    if (answer === undefined && name.endsWith('/backlinks')) answer = { sources: {} }
    if (answer === undefined && name.endsWith('/unlinked')) answer = { why: null, read_only: false, documents: [], more: false }
    if (answer === undefined && name.endsWith('/broken_links')) answer = { edit: -1, places: [], more: 0 }
    if (answer === undefined && /^\/api\/levels\/[^/]+\/names\//.test(name)) answer = NO_NAMES
    if (answer === undefined && /\/kits\/[^/]+\/sizes$/.test(name)) answer = { sizes: [] }
    if (answer === undefined && name.includes('/made-from/')) answer = { original: null }
    if (answer === undefined && name.includes('/initiatives/of/')) answer = { initiatives: [] }
    if (answer === undefined && name.startsWith('/api/global/levels/')) answer = NOTHING['/api/global']
    if (answer === undefined) answer = NOTHING[name.replace(/^\/api\/levels\/[^/]+/, '')]
    if (answer === undefined) answer = this.drafts.answer(asked.path, asked.body as object ?? {})
    if (answer === undefined) answer = takenBack(asked)
    if (answer === undefined && /^POST .*\/pages\/visit$/.test(name)) answer = {} // as every level answers
    if (answer === undefined) answer = refused(404, 'NOT_FOUND', `no answer for ${name}`, 'Add it.')
    const said = await (typeof answer === 'function' ? answer(asked) : answer)
    this.drafts.after(asked, said)
    signal?.throwIfAborted()
    return said instanceof Response ? said.clone() : new Response(JSON.stringify(said))
  }

  /** The drafts that were asked for or written: not that of quick capture, which every page asks for once. */
  get draftsAsked(): Asked[] {
    return this.asked.filter(({ path }) => path.includes('/drafts/') && !path.endsWith('/drafts/inbox.capture/typed'))
  }
  /** What was asked of `path` (its end), in order. How a screen was left is asked for at its name after
   * `/screens/`, and is in no other's. */
  of(path: string, method = 'GET'): Asked[] {
    return this.asked.filter((a) => a.method === method && a.path.endsWith(path) && a.path.includes('/screens/') === path.includes('/screens/'))
  }

  get text(): string {
    return (document.body.textContent ?? '').replace(/\s+/g, ' ')
  }

  /** All a person or a screen reader meets: the text, the tips and the names. */
  get shown(): string {
    const said = this.all('[title], [aria-label], [placeholder]').flatMap((e) =>
      ['title', 'aria-label', 'placeholder'].map((name) => e.getAttribute(name)))
    return [document.body.textContent, ...said].join('\n')
  }

  #here(): void {
    if (this.isClosed) throw new Error('This page was closed, as its test is over: did it run out of time?')
  }

  all<E extends Element = HTMLElement>(selector: string): E[] {
    this.#here()
    return [...document.body.querySelectorAll<E>(selector)]
  }

  /** The one element of `selector` whose text or label holds `name`. */
  the(selector: string, name: string): HTMLElement {
    const said = (e: Element) => `${e.getAttribute('aria-label') ?? ''} ${e.textContent ?? ''}`
    const found = this.all(selector).filter((e) => said(e).includes(name))
    if (found.length !== 1) throw new Error(`${found.length} of ${selector} say "${name}": ${this.text}`)
    return found[0] as HTMLElement
  }

  button = (name: string) => this.the('button', name)
  link = (name: string) => this.the('a', name)

  /** What the page threw, and showed as an error. A test that expects it takes it here: one
   * that nobody took fails its test (`close`). */
  threw(): unknown {
    const error = broken.value
    broken.value = null
    return error
  }

  async click(element: HTMLElement): Promise<void> {
    this.#here()
    element.click()
    await settled()
  }

  /** `repeat`: the key is held since before, and its system sends it again. */
  async press(keys: string, on: Element = document.activeElement ?? document.body, repeat = false): Promise<void> {
    this.#here()
    const parts = keys.split('+')
    const key = parts.pop() ?? ''
    const code = /^[A-Z]$/.test(key) ? `Key${key}` : /^\d$/.test(key) ? `Digit${key}` : key
    on.dispatchEvent(new KeyboardEvent('keydown', {
      key: key.length === 1 ? key.toLowerCase() : key, code, bubbles: true, cancelable: true, composed: true,
      altKey: parts.includes('Alt'), ctrlKey: parts.includes('Ctrl'), shiftKey: parts.includes('Shift'), repeat,
    }))
    await settled()
  }

  /** Type `text` in the field named `field`, in any kind of field, and let no time pass. */
  async fill(field: string, text: string): Promise<void> {
    const named = this.all<HTMLInputElement>('input, textarea, select').filter((input) =>
      [input.getAttribute('aria-label'), ...[...input.labels ?? []].map((label) => label.textContent?.trim())].includes(field))
    if (named.length !== 1) throw new Error(`${named.length} fields are named "${field}": ${this.text}`)
    const [input] = named as [HTMLInputElement]
    input.focus()
    input.value = text
    input.dispatchEvent(new Event(input.tagName === 'SELECT' ? 'change' : 'input', { bubbles: true }))
    await settled()
  }

  async type(field: string, text: string): Promise<void> {
    const input = this.the('input[type=search]', field) as HTMLInputElement
    input.value = text
    input.dispatchEvent(new Event('input', { bubbles: true }))
    await later(1000)
  }
}

// happy-dom loads no page into a frame, and would say so at each one.
const { error: say } = nodes
nodes.error = (...what: unknown[]) => { if (!String(what[0]).includes('Iframe page loading is disabled')) say.apply(nodes, what) }

// A browser gives nothing the focus that is not shown; happy-dom would.
const focus = HTMLElement.prototype.focus
HTMLElement.prototype.focus = function (this: HTMLElement, options?: FocusOptions) {
  if (isShown(this)) focus.call(this, options)
}
const isShown = (at: Node | null): boolean =>
  !at || (at instanceof HTMLElement ? at.style.display !== 'none' && isShown(at.parentNode) : isShown(at instanceof ShadowRoot ? at.host : at.parentNode))

/** What the button that has the focus says; null when the focus is anywhere else. */
export const focused = (): string | null =>
  document.activeElement instanceof HTMLButtonElement ? document.activeElement.textContent : null

/** Let every answer arrive and the page show it; no time passes. */
export async function settled(): Promise<void> {
  for (let i = 0; i < 12; i += 1) {
    await vi.advanceTimersByTimeAsync(0)
    await nextTick()
  }
}

/** Let time pass, in the page's own clock. */
export async function later(ms: number): Promise<void> {
  await vi.advanceTimersByTimeAsync(ms)
  await settled()
}

/** From now on, every address the page is at, writes to the browser or leads to. `vi` restores the
 * browser's own afterwards. */
export function addressesSeen(): () => string {
  const been: string[] = []
  for (const how of ['pushState', 'replaceState'] as const) {
    const real = window.history[how].bind(window.history)
    vi.spyOn(window.history, how).mockImplementation((state, title, url) => {
      been.push(String(url ?? ''), JSON.stringify([state?.current, state?.back, state?.forward]))
      real(state, title, url)
    })
  }
  return () => [...been, location.href, document.title, ...[...document.querySelectorAll('a[href]')].map((a) => (a as HTMLAnchorElement).href)].join('\n')
}

/** What the browser keeps of the page by itself: its stores, and the state of the step it is at. */
export const keptByBrowser = (): string => JSON.stringify([{ ...localStorage }, { ...sessionStorage }, window.history.state])

/** Open the page at `address`; `typed` is what was typed on it to look for something, as a reload
 * finds it; `drafts`: what was typed on its forms before that; `at`: the step in the browser's history
 * that is reloaded. */
export async function open(address: string, answers: Answers = {}, typed: Record<string, string> = {}, drafts?: DraftServer, at?: object): Promise<ShownPage> {
  forgetConsole(true) // this console proves nothing: `recognise.test.ts` is of one that does
  vi.useFakeTimers({ now: new Date('2026-12-22T15:00:00Z') })
  pace.first = 0
  const page = shown = new ShownPage(answers, drafts)
  const step = { back: null, current: address, forward: null, position: window.history.length - 1, replaced: true, scroll: null }
  window.history.replaceState(at ?? (Object.keys(typed).length ? { ...step, typed } : null), '', address)
  const place = document.createElement('div')
  place.id = 'app'
  document.body.replaceChildren(place)
  app = createApp(App)
  app.config.warnHandler = (message) => {
    throw new Error(message)
  }
  router = newRouter()
  await opened(app, router)
  await settled()
  return page
}

/** The same of a page that waits for an answer before it shows: time passes until it does. */
export async function openLate(...how: Parameters<typeof open>): Promise<ShownPage> {
  let page: ShownPage | undefined
  let failure: unknown
  open(...how).then((its) => { page = its }, (error: unknown) => { failure = error })
  return vi.waitFor(() => {
    if (failure) throw failure as Error
    if (!page) throw new Error('It waits for an answer, and shows nothing yet')
    return page
  }, { timeout: 30_000, interval: 10 })
}

/** Go to another page of the console, as a link does. */
export async function goTo(address: string): Promise<void> {
  await router?.push(address)
  await settled()
}

/** After each test, which fails when the page threw something. */
export function close(): void {
  if (shown) shown.isClosed = true
  shown = undefined
  forgetDrafts() // nothing is sent as the page goes
  forgetLeft()
  forgetPages()
  naming.value = null
  app?.unmount()
  router?.options.history.destroy() // or it hears of each step that a later page takes, and stays for good
  const error = broken.value
  broken.value = null
  app = undefined
  router = undefined
  start.value = null
  foundIn.clear()
  forgetPromotes()
  forgetStarted()
  forgetHeld()
  forgetCapture()
  forgetUnderWay()
  forgetSecond()
  awaited.clear()
  hide()
  forgetChanges()
  forgetPresses()
  forgetSent()
  forgetToft()
  backs.clear()
  forgetForms()
  forgetPicks()
  forgetZips()
  forgetUnsent()
  meant()
  forgetCalls()
  document.body.replaceChildren()
  vi.useRealTimers()
  vi.unstubAllGlobals()
  if (error) throw error
}

export const row = (run_id: string, more = {}) => ({
  run_id, operation: 'db.query', level: 'tenant', status: 'success', started: '2026-12-22 14:00:00',
  duration: '12ms', children: 0, parent: null, about: 'erp', module: 'db', runs_in: 'spark',
  environment: 'prod', opened_by: 'notebook', notebook: 'orders.ipynb',
  started_at: '2026-12-22T14:00:00.000+00:00', parent_operation: null, error_code: null, error: null, ...more,
})
export const counts = (total: number, ...others: [string, string, number][]) => ({
  counts: [
    { filter: 'total', value: null, runs: total },
    ...others.map(([filter, value, runs]) => ({ filter, value, runs })),
  ],
  warnings: [],
})
