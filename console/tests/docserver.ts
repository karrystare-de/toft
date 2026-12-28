// A server of one document, `D`, for the tests of what keeps its text (`keeper.ts`).
import type { Piece } from '../src/screens/documents/piece'
import type { Document } from '../src/screens/documents/shapes'

export const DOCUMENTS = '/api/levels/acme/documents/'
export const AT = `${DOCUMENTS}D`

export interface Body { text?: string; base?: number; writer?: string | null; number?: number; name?: string; title?: string; pieces?: Piece[] }

/** `docs` as it writes (plugins/docs/src/toft_docs/writing.py), for one document. */
export class Server {
  text = 'one'
  edit = 1
  writer: string | null = null
  number = 0
  versions = ['one']
  draft = false
  asked: { path: string; body: Body; init: RequestInit }[] = []
  /** What happens to the next requests before they are answered. */
  before: ((path: string) => Promise<Response | undefined> | undefined)[] = []
  fail: { status: number; code: string } | 'down' | null = null
  /** What toft changed in its text by itself: which change that was, and how. An undo and what it
   * undoes are nothing to a text from before both (`toft_docs.meanwhile`). */
  own: { edit: number; to: (text: string) => string; renamed: boolean; undoes?: number }[] = []

  shown = (): Document => ({
    id: 'D', title: 'Plan', kind: 'note', fields: {}, own_fields: {}, tags: [], description: null, level: 'tenant', read_only: false,
    status: 'active', restore_by: null, created_at: '', updated_at: '', version: this.draft ? null : this.versions.length,
    latest: this.versions.length, versions: this.versions.length, draft: this.draft, draft_at: null, edit: this.edit, place: null, text: this.text, renamed: this.own.at(-1)?.edit === this.edit && !!this.own.at(-1)?.renamed,
  })
  /** Someone else's text: a notebook's, another page's. */
  elsewhere(text: string, writer: string | null = null) {
    Object.assign(this, { text, edit: this.edit + 1, writer, number: 1, draft: true })
  }
  /** What it links to has another title: its text says that one, as a version. */
  rename(was: string, now: string) {
    this.change((text) => text.replaceAll(`[[${was}]]`, `[[${now}]]`), true)
  }
  /** A line is carried over into it; which change that is. */
  carry(line: string): number {
    return this.change((text) => (text.includes(`${line}\n`) ? text : `${line}\n${text}`), false)
  }
  /** And taken out again. */
  undo(line: string, undoes: number) {
    this.change((text) => text.replace(`${line}\n`, ''), false, undoes)
  }
  change(to: (text: string) => string, renamed: boolean, undoes?: number): number {
    this.text = to(this.text)
    this.edit += 1
    this.own.push({ edit: this.edit, to, renamed, undoes })
    this.cut()
    return this.edit
  }
  put({ text: given = '', base, writer = null, number = 0 }: Body) {
    const mine = writer !== null && writer === this.writer
    if (mine && number <= this.number) return { kept: this.text === given }
    let text = given
    const from = base ?? this.edit
    const since = this.own.filter(({ edit }) => edit > from)
    if (since.length && (mine || from + since.length === this.edit)) {
      const both = new Set(since.flatMap(({ edit, undoes }) => (since.some((one) => one.edit === undoes) ? [edit, undoes] : [])))
      for (const { edit, to } of since) if (!both.has(edit)) text = to(text)
      base = this.edit
    }
    if (!mine && text !== this.text && base !== undefined && base !== this.edit) return { stale: true as const }
    if (!mine && base === undefined && this.draft && text !== this.text) this.cut()
    if (text !== this.text) Object.assign(this, { text, edit: this.edit + 1, writer, draft: true })
    if (writer) Object.assign(this, { writer, number })
    return { kept: true, ...(text === given ? {} : { text, renamed: since.every(({ renamed }) => renamed) }) }
  }
  cut() {
    if (this.text !== this.versions.at(-1)) this.versions.push(this.text)
    this.draft = false
  }
  fetch = async (path: string, init: RequestInit = {}): Promise<Response> => {
    const body = init.body ? JSON.parse(String(init.body)) : {}
    this.asked.push({ path: path.replace(AT, ''), body, init })
    const first = await this.before.shift()?.(path)
    if (first) return first
    init.signal?.throwIfAborted()
    if (this.fail === 'down') throw new TypeError('Failed to fetch')
    if (this.fail) return this.refuse(this.fail.status, this.fail.code)
    return this.answer(path.replace(AT, ''), body)
  }
  refuse = (status: number, code: string) => new Response(JSON.stringify({ error: { code, message: `no: ${code}`, hint: 'Do this.' } }), { status })
  made: string[] = []
  answer(path: string, body: Body): Response {
    const say = (said: object) => new Response(JSON.stringify(said))
    if (path === `${DOCUMENTS}new`) {
      this.made.push(body.text ?? '')
      return say({ id: 'NEW', title: body.title, kind: 'note', version: 1, bytes: 1, edit: 1 })
    }
    if (path === `${DOCUMENTS}NEW/draft`) {
      this.made.push(body.text ?? '')
      return say({ kept: true, edit: this.made.length, draft: true, draft_at: null, latest: 1 })
    }
    if (path === `${DOCUMENTS}NEW/save`) return say({ kept: true, new: true, version: 2, name: null, edit: this.made.length })
    const about = () => ({ edit: this.edit, draft: this.draft, draft_at: null, latest: this.versions.length })
    if (path === '') return say(this.shown())
    if (path === '/aside') {
      const theirs = this.text
      this.cut()
      this.versions.push(body.text ?? '', theirs)
      return say({ mine: this.versions.length - 1, theirs: this.versions.length, edit: this.edit })
    }
    let merged = {}
    if (body.text !== undefined) {
      const did = this.put(body)
      if (did.stale) return this.refuse(409, 'DRAFT_STALE')
      if (path === '/draft' || !did.kept) return say({ ...did, ...about() })
      merged = did
    }
    this.cut()
    return say({ ...merged, kept: true, new: true, version: this.versions.length, name: body.name ?? null, ...about() })
  }
  of = (path: string) => this.asked.filter((one) => one.path === path)
}
