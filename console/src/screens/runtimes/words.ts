// How the pages of the runtimes say what they show.
import { humanSize } from '../../size'
import { ago } from '../../time'
import type { Call } from '../calls/calls'
import { many } from '../lakes/words'
import type { Line, Runtime, Size } from './shapes'

/** Its status, in the pages' looks; one that can't be used any more is told by its findings too. */
export const LOOKS: Record<string, string> = { ready: 'is-success', building: 'is-running', broken: 'is-failed', expired: 'is-quiet' }
const has = ({ findings }: Pick<Line, 'findings'>, code: string) => findings.some((finding) => finding.code === code)
export const isStale = (of: Line | Runtime): boolean => has(of, 'RUNTIME_STALE')
/** Its status as a reader means it: one that is past its expiry is `ready` in its row until it is used. */
export const statusOf = (of: Line | Runtime): string => (has(of, 'RUNTIME_EXPIRED') ? 'expired' : has(of, 'RUNTIME_BROKEN') ? 'broken' : of.status)
/** What it was made by, but for a pipeline that its page links to. */
export function madeOf({ made_by: by, owner }: Pick<Line, 'made_by' | 'owner'>): string {
  if (by === 'manual') return 'made by hand'
  if (!owner) return 'made by toft, for a call'
  if (owner.state === 'draft') return `made for ${owner.name}, a pipeline that was only tried`
  return owner.state === 'gone' ? 'made for a pipeline that is gone' : `made for the pipeline ${owner.name}${owner.state === 'archived' ? ', which is archived' : ''}`
}
export const usedOf = ({ last_used_at: used }: Pick<Line, 'last_used_at'>): string => (used ? ago(used) : 'not yet')
/** `never`, `in 61 days`, `3 days ago`. */
export function expiresOf({ expires_at: at }: Pick<Line, 'expires_at'>, now = Date.now()): string {
  if (!at) return 'never'
  const days = (Date.parse(at) - now) / 86_400_000
  return days < 0 ? ago(at) : days < 1 ? 'within a day' : `in ${many(Math.floor(days), 'day')}`
}
/** `1.4 GiB`; `…` while it is counted. */
export function sizeOf(size: Size | undefined, left: number): string {
  if (!size) return left ? '…' : 'not counted'
  return size.bytes === null ? (size.size_problem ? 'not counted' : '…') : humanSize(size.bytes)
}

/** A package's name as indexes compare them: `Foo.Bar[x]>=2` is `foo-bar`. */
export const canonical = (spec: string): string => (/^\s*[A-Za-z0-9._-]+/.exec(spec)?.[0] ?? '').trim().toLowerCase().replace(/[-_.]+/g, '-')

/** What a call that ended well did, where its log does not say it. */
export function toldOf({ operation, ended }: Call): string {
  const report = ended?.report ?? {}
  if (operation === 'runtimes.doctor') {
    if (ended?.warnings.length) return ''
    return 'found' in report ? `Doctor looked at ${many(Number(report.runtimes ?? 0), 'runtime')} and at the package store, and found nothing.`
      : `${String(report.name ?? 'It')} works: its Python, its packages and toft in it are as they should be.`
  }
  if (operation === 'runtimes.gc' && Array.isArray(report.items) && !report.items.length) return 'There was nothing to remove.'
  if (typeof report.note === 'string') return report.note // what to do with what it left
  return operation === 'runtimes.download' ? 'The package store has what they need: no runtime was changed.' : ''
}
