// A level that keeps what is pinned and what was opened, as the console does, for the tests of the menu, the
// pin beside a title, G and "All of them".
import type { Kept, Pin, Recent } from '../src/pages'
import { type Answers, type Asked, refused, undoneBy } from './page'

const AT = '2026-12-22T09:00:00+00:00'
const KINDS: Record<string, string | null> = { document: 'note', query: 'sql', task: null }
/** A page by its address, or a thing by `TYPE:ID`. */
export function kept(what: string, name: string, more: Partial<Kept & Pick<Pin, 'own_name'>> = {}): Kept & { own_name?: string | null } {
  const [, type, id] = /^(\w+):([\w:-]+)$/.exec(what) ?? []
  const its = type && id ? { id, page: null, type, kind: KINDS[type] ?? null } : { id: null, page: what, type: what.includes('?') ? 'list' : what.startsWith('runs/') ? 'run' : 'screen', kind: null }
  return { ...its, name, status: 'active', gone: false, at: AT, ...more }
}
const keyOf = ({ id, page }: Kept) => id ?? page ?? ''

export class Level {
  pins: (Kept & { own_name?: string | null })[]
  recent: Kept[]
  /** What was done, and with what. */
  readonly sent: [what: string, body: unknown][] = []
  /** What the page calls itself that it pins. */
  constructor({ pins = [], recent = [], name = 'acme' }: { pins?: Level['pins']; recent?: Kept[]; name?: string } = {}) {
    this.pins = pins
    this.recent = recent
    this.at = `/api/levels/${name}/pages`
  }
  readonly at: string
  pages = ({ query = {} }: Partial<Asked> = {}) => {
    const words = (query.text ?? '').toLowerCase()
    const isPinned = (one: Kept) => this.pins.some((pin) => keyOf(pin) === keyOf(one))
    return {
      pins: this.pins.map((one, at): Pin => ({ ...one, name: one.own_name ?? one.name, title: one.name, own_name: one.own_name ?? null, place: at + 1 })),
      recent: this.recent.filter((one) => one.name.toLowerCase().includes(words) && (query.by_day || !isPinned(one))).map((one): Recent => ({ ...one, day: one.at.slice(0, 10), pinned: isPinned(one) })),
      opened: this.recent.length,
    }
  }
  /** Do one, with what takes it back. */
  #turn(what: string, does: (one: { id?: string; page?: string; title?: string; place?: number; name?: string | null }) => object | Response) {
    return ({ body }: Asked) => {
      this.sent.push([what, body])
      const [pins, recent] = [this.pins, this.recent]
      const said = does(body as object)
      if (said instanceof Response || 'same' in said) return said instanceof Response ? said : { ...said, runs_made: [] }
      return { ...said, ...undoneBy(() => { this.pins = pins; this.recent = recent; return {} }, { operation: 'artifacts.views' }) }
    }
  }
  #of = ({ id, page }: { id?: string; page?: string }) => this.pins.find((one) => (id ? one.id === id : one.page === page || (!!one.id && !!page?.endsWith(one.id))))
  get answers(): Answers {
    return {
      [this.at]: (asked: Asked) => this.pages(asked),
      [`POST ${this.at}/pin`]: this.#turn('pin', ({ id, page, title }) => {
        const had = this.#of({ id, page })
        const told = (one: Kept) => ({ ...(one.id === null ? { page: one.page } : { id: one.id }), name: one.name, place: this.pins.indexOf(one) + 1 })
        if (had) return { same: true, ...told(had) }
        if (this.pins.length >= 12) return refused(409, 'PINS_FULL', 'at most 12 can be pinned, and more is no shortcut', 'Take one off first: toft artifacts views unpin --id ID')
        const one = this.recent.find((other) => (id ? other.id === id : other.page === page)) ?? kept(id ? `document:${id}` : page ?? '', title ?? id ?? '')
        this.pins = [...this.pins, one]
        return told(one)
      }),
      [`POST ${this.at}/unpin`]: this.#turn('unpin', (body) => {
        const one = this.#of(body)
        if (!one) return refused(404, 'VIEW_NOT_FOUND', 'that is not pinned', 'See what is: toft artifacts views')
        this.pins = this.pins.filter((other) => other !== one)
        return { name: one.own_name ?? one.name }
      }),
      [`POST ${this.at}/move`]: this.#turn('move', (body) => {
        const one = this.#of(body)
        if (!one) return refused(404, 'VIEW_NOT_FOUND', 'that is not pinned', 'See what is: toft artifacts views')
        const rest = this.pins.filter((other) => other !== one)
        rest.splice((body.place ?? 1) - 1, 0, one)
        this.pins = rest
        return { name: one.own_name ?? one.name, place: body.place }
      }),
      [`POST ${this.at}/rename`]: this.#turn('rename', (body) => {
        const one = this.#of(body)
        if (!one) return refused(404, 'VIEW_NOT_FOUND', 'that is not pinned', 'See what is: toft artifacts views')
        const own_name = body.name || null
        this.pins = this.pins.map((other) => (other === one ? { ...one, own_name } : other))
        return { name: own_name ?? one.name, own_name }
      }),
      [`POST ${this.at}/forget`]: this.#turn('forget', () => {
        const forgotten = this.recent.length
        this.recent = []
        return { forgotten }
      }),
    }
  }
}
