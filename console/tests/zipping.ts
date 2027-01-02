// A server that makes zips of kits (`toolkit.zip`), for the pages that get one: a test says how far one is,
// and how it ends.
import { vi } from 'vitest'
import type { Started } from '../src/screens/search/form'
import type { Making, OneSize, Part, System, Which, Zip } from '../src/screens/tools/zips'
import { REAL } from './answers'
import { type Answers, type Asked, callOf, refused, settled } from './page'

const AT = '/api/levels/acme'
const { zips: ZIPS } = REAL
const DONE = ZIPS.made as unknown as Started & { report: Zip & { already: boolean } }
const nameOf = ({ kit, size, system }: Which) => `${kit}-${size}${system ? `-${system}` : ''}.zip`

/** A zip that toft has. */
export const aZip = (more: Partial<Zip> = {}): Zip => {
  const which = { kit: 'csvdoctor', size: 'box', system: 'windows', ...more } as Which
  const id = `Z-${which.kit}-${which.size}-${which.system}`
  return {
    id, ...which, file: nameOf(which), bytes: 25_748_783, run: { slim: 'uv run csvdoctor.py', box: '', package: '' }[which.size] || (which.system === 'windows' ? '.\\run.cmd' : './run.sh'),
    made_at: '2026-12-22T14:00:00.000+00:00', last_day: '2026-12-29', ...more,
  }
}
const KITS = ['csvdoctor', 'jsonflatten', 'kafka', 'avrodecode']
/** Each that may come to be there. */
const EVERY = KITS.flatMap((kit) => ZIPS.sizes.sizes.map(({ size, system }) => aZip({ kit, size, system } as Which)))
const uv = (system: System): Part => ({ part: 'uv', system, bytes: 25_726_255, state: 'waits', got: 0 })

export class Zips {
  zips: Zip[] = []
  /** What is on its way: this console's own, or one of a terminal. */
  making: Making | null = null
  sizes = ZIPS.sizes.sizes as OneSize[]
  /** What was asked for, and the id of each call. */
  readonly asked: Which[] = []
  readonly #ends = new Map<string, Partial<Started>>()
  readonly #onces = new Map<string, string>()
  readonly seen: string[] = []
  stopped: string[] = []

  constructor(...zips: Zip[]) {
    this.zips = zips
  }

  /** Let the last one be downloaded so far; `got` of its first part. */
  async comes(got: number, parts: Partial<Part>[] = [{}]): Promise<void> {
    const which = this.asked.at(-1) as Which
    const all = parts.map((more, at) => ({ ...uv(which.system ?? 'linux'), ...(at ? {} : { state: 'coming' as const, got }), ...more }))
    this.making = { ...which, run_id: `R${this.asked.length}`, step: 'downloading', parts: all, can_cancel: true }
    await this.goOn()
  }
  async packs(): Promise<void> {
    if (this.making) this.making = { ...this.making, step: 'packing', parts: this.making.parts.map((one) => ({ ...one, state: 'whole', got: one.bytes ?? 0 })) }
    await this.goOn()
  }
  /** Let the page hear of it: it asks once a second, of this and of its calls in turn. */
  async goOn(): Promise<void> {
    for (let at = 0; at < 4; at += 1) {
      await vi.advanceTimersByTimeAsync(1000)
      await settled()
    }
  }
  /** The last one is made, or the `nth` that was asked for; or `end` says how it went. */
  async ends(end: Partial<Started> = {}, more: Partial<Zip> = {}, nth = this.asked.length): Promise<void> {
    this.end(end, more, nth)
    await this.goOn()
  }
  end(end: Partial<Started> = {}, more: Partial<Zip> = {}, nth = this.asked.length): void {
    const which = this.asked[nth - 1] as Which
    const zip = aZip({ ...which, ...more })
    const isMade = !end.status || end.status === 'success'
    if (isMade && !this.zips.some(({ id }) => id === zip.id)) this.zips = [zip, ...this.zips]
    if (this.making?.run_id === `R${nth}`) this.making = null
    this.#ends.set(`S${nth}`, { ...(isMade ? { report: { ...zip, already: false } } : { report: {} }), ...end })
  }
  async fails(code: string, message: string, hint: string, report: Record<string, unknown> = {}): Promise<void> {
    await this.ends({ status: 'failed', report, errors: [{ code, message, hint, field: null }] })
  }

  readonly #start = ({ body }: Asked) => {
    const { kit, size, system, once } = body as Which & { once: string }
    const before = this.#onces.get(once)
    if (before) return { started: before } // as the console has it: the same call again
    const which = { kit, size, system }
    this.asked.push(which)
    this.#onces.set(once, `S${this.asked.length}`)
    const there = this.zips.find((one) => one.id === this.#current(which)?.id)
    if (there) this.#ends.set(`S${this.asked.length}`, { report: { ...there, already: true } })
    return { started: `S${this.asked.length}` }
  }
  #current(which: Which): OneSize | undefined {
    return this.sizesNow(which.kit).find(({ size, system }) => size === which.size && system === which.system)
  }
  /** `id` of those that toft has. */
  sizesNow(kit: string): OneSize[] {
    return this.sizes.map((one) => {
      const there = this.zips.find((zip) => zip.kit === kit && zip.size === one.size && zip.system === one.system && !zip.id.startsWith('OLD'))
      return { ...one, id: there?.id ?? null, last_day: there?.last_day ?? null }
    })
  }
  #now(id: string): Started {
    const end = this.#ends.get(id)
    const run_id = `R${id.slice(1)}`
    return { ...DONE, run_id, ended: false, report: null, status: undefined, can_cancel: !!this.making && !end, ...(end && { ended: true, status: 'success', ...end }) } as Started
  }
  #calls() {
    return { calls: this.asked.map((_, at) => `S${at + 1}`).filter((id) => !this.seen.includes(id)).map((id) => {
      const now = this.#now(id)
      return callOf(id, { operation: 'toolkit.zip', run_id: now.run_id, status: now.ended ? now.status ?? '' : 'running', can_cancel: !!now.can_cancel, error: now.errors?.[0] ?? null })
    }) }
  }

  get answers(): Answers {
    const each = <T>(what: (at: number) => [string, T]) => Object.fromEntries(Array.from({ length: 9 }, (_, at) => what(at + 1)))
    return {
      [`${AT}/zips`]: () => ({ zips: this.zips, making: this.making, warnings: [] }),
      [`POST ${AT}/zips`]: this.#start,
      ...Object.fromEntries(KITS.map((kit) => [`${AT}/kits/${kit}/sizes`, () => ({ kit, sizes: this.sizesNow(kit), warnings: [] })])),
      ...each((at) => [`${AT}/started/S${at}`, () => this.#now(`S${at}`)]),
      ...each((at) => [`POST ${AT}/runs/R${at}/cancel`, () => {
        this.stopped.push(`R${at}`)
        if (this.asked.length === at) this.end({ status: 'cancelled' })
        else this.making = null
        return { run_id: `R${at}`, status: 'cancelled' }
      }]),
      ...Object.fromEntries([...new Set([...this.zips, ...EVERY].map(({ id }) => id))].flatMap((id) => {
        const its = () => this.zips.find((zip) => zip.id === id)
        return [
          [`${AT}/zips/${id}`, () => { const zip = its(); return zip ? { id, name: zip.file, media: 'application/zip', bytes: zip.bytes } : this.gone }],
          [`POST ${AT}/zips/${id}/delete`, () => {
            const zip = its()
            if (!zip) return this.gone
            this.zips = this.zips.filter((one) => one !== zip)
            return { ...ZIPS.deleted, id, kit: zip.kit, file: zip.file }
          }],
        ]
      })),
      '/api/calls': () => this.#calls(),
      'POST /api/calls/seen': ({ body }: Asked) => { this.seen.push(...(body as { ids: string[] }).ids); return this.#calls() },
    }
  }
  readonly gone = refused(404, ZIPS.gone.error.code, ZIPS.gone.error.message, ZIPS.gone.error.hint ?? '')
}

/** What the browser is told to save from now on: each address and the name it gets. */
export function saves(): [address: string, name: string][] {
  const got: [string, string][] = []
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) { got.push([this.getAttribute('href') ?? '', this.download]) })
  return got
}
