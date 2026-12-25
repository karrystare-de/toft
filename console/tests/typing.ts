// A server that keeps drafts of forms, by the rules of src/toft/artifacts/drafts.py: for the tests
// of what keeps them, and of the pages that show them.
import type { NowTyped, Texts } from '../src/drafts'

interface Body { texts?: Texts; was?: Texts; base?: number; writer?: string; number?: number }
interface Row { texts: Texts | null; was: Texts | null; edit: number; writer?: string; number: number }
const TAKES = ['texts', 'was', 'base', 'writer', 'number']
const AT = '2026-12-22T15:00:00.000+00:00'

export class DraftServer {
  rows = new Map<string, Row>()
  asked: { at: string; path: string; body: Body; keepalive: boolean }[] = []
  /** What it refuses everything with, or `down`. */
  fail: string | null = null

  row = (at: string): Row => this.rows.get(at) ?? { texts: null, was: null, edit: 0, number: 0 }
  texts = (at = 'work.update:T') => this.row(at).texts
  /** Another page's text, whatever there is. */
  other(texts: Texts | null, at = 'work.update:T', was: Texts = {}) { this.put(at, texts, { was, writer: 'other', number: 1 }) }
  put(at: string, texts: Texts | null, { was, writer, number = 0 }: Body) {
    this.rows.set(at, { texts, was: texts && (was ?? {}), edit: this.row(at).edit + 1, writer, number })
  }
  typed(at: string): NowTyped {
    const { texts, was, edit } = this.row(at)
    const [save = '', of = ''] = at.split(/:(.*)/s)
    return { save, of, texts, was, edit, typed_at: texts && AT }
  }
  /** What it answers at `/drafts/…`; undefined for any other address. */
  answer(path: string, body: Body, keepalive = false): Response | undefined {
    const [, at = '', what = ''] = /\/drafts\/([^/]+)\/(\w+)$/.exec(decodeURIComponent(path)) ?? []
    if (!at) return undefined
    if (what !== 'typed') this.asked.push({ at, path: what, body, keepalive })
    if (this.fail) return this.#refuse(this.fail)
    if (Object.keys(body).some((name) => !TAKES.includes(name))) return this.#refuse('INVALID_REQUEST')
    if (what === 'typed') return this.#say({ typed: this.typed(at) })
    const row = this.row(at)
    const [follows, isLate] = [body.writer === row.writer, body.writer === row.writer && (body.number ?? 0) <= row.number]
    const lines: Record<string, number[]> = {}
    const rest: Record<string, string | string[]> = {}
    for (const [name, text] of Object.entries(body.texts ?? {})) {
      if (text === (body.was?.[name] ?? '')) continue
      const each = typeof text === 'string' ? text.split('\n') : []
      const out = each.flatMap((line, i) => (line.includes('password') ? [i + 1] : []))
      if (out.length) lines[name] = out
      rest[name] = out.length ? each.filter((_, i) => !out.includes(i + 1)).join('\n') : text
    }
    const texts = Object.keys(rest).length ? rest : null
    const words = (one: Texts | null) => JSON.stringify(Object.entries(one ?? {}).sort())
    const isSame = words(texts) === words(row.texts)
    if (isLate) return this.#say({ kept: false, draft: !!row.texts, edit: row.edit, typed_at: AT, left_out: null })
    if (row.texts && !isSame && !follows && body.base !== row.edit) return this.#refuse('DRAFT_STALE')
    if (!isSame || follows || !row.texts) this.put(at, texts, body)
    const out = Object.keys(lines).length ? { lines, texts: [], rest } : null
    return this.#say({
      kept: true, draft: !!texts, edit: this.row(at).edit, typed_at: texts && AT, left_out: out,
      warnings: out ? [{ code: 'SECRET_IN_TEXT', message: 'a line holds a password: the draft is kept without it', hint: 'Take it out.' }] : [],
    })
  }
  fetch = async (address: string, init: RequestInit = {}): Promise<Response> => {
    if (this.fail === 'down') throw new TypeError('no connection')
    const found = this.answer(address, JSON.parse(String(init.body ?? '{}')) as Body, !!init.keepalive)
    return found ?? this.#refuse('NOT_FOUND')
  }
  #say = (said: object) => new Response(JSON.stringify({ warnings: [], ...said }))
  #refuse = (code: string) => new Response(JSON.stringify({ error: { code, message: 'no', hint: 'how' } }), { status: 409 })
}
