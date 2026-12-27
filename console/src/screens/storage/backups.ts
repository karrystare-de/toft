// The level's backups, and what a dry run says that making, restoring or pruning one would do.
import { shallowReactive, shallowRef } from 'vue'
import { type Failure, get, inLevel } from '../../api'
import { usePoll } from '../../poll'
import { humanSize } from '../../size'
import { useKept } from '../../visits'
import type { Started } from '../search/form'
import { follow, shareOf } from '../search/started'
import { touch, touched } from './scopes'
import type { Backup, Backups } from './shapes'

/** The level's backups. `quiet`: only their number shows, so the page says nothing of a folder
 * that can't be read. */
export function useBackups(level: string, quiet = false) {
  const found = shallowRef<Backups | null>(null)
  useKept('backups', found)
  usePoll<Backups>({
    ask: (signal) => get(inLevel(level, 'storage', 'backups'), {}, signal),
    got: (answer) => { found.value = answer },
    every: () => 15_000,
    key: () => touched.value,
    own: quiet ? 'all' : undefined,
  })
  return { found }
}

/** How the call goes that was started here, by level: it goes on when its reader leaves the page,
 * and shows when they come back. `id`: of one that is watched over. */
export const underWay = shallowReactive(new Map<string, { what: string; id?: string; now: Started }>())
/** Whether a restore that was started here has the level to itself. */
export const isRestoring = (level: string): boolean => underWay.get(level)?.what === 'backup.restore'
/** What went wrong: not that the level is busy with its own restore, which the shell tells of. */
export const wrongIn = (level: string, failure: Failure | null): Failure | null =>
  (failure?.code === 'LEVEL_BUSY' && isRestoring(level) ? null : failure)
const VERBS: Record<string, string> = {
  'backup.create': 'Backing up', 'backup.restore': 'Restoring', 'backup.prune': 'Pruning the backups of', 'backup.delete': 'Deleting a backup of',
}
/** `Restoring acme: 1.2 GiB of 3.4 GiB (35%)`. */
export function goingOn(level: string, name: string): string | null {
  const going = underWay.get(level)
  if (!going) return null
  const { progress } = going.now
  return `${VERBS[going.what]} ${name}${progress ? `: ${shareOf(progress)}` : '…'}`
}
/** Tells of the call of `what` in `level` how it goes, until it has ended (null). */
export const telling = (level: string, what: string) => (now: Started | null): void => {
  if (now && !now.ended) underWay.set(level, { what, now })
  else underWay.delete(level)
}
/** Tell so of a call that was started from no form of this screen: the operation's own, a preset's,
 * a run made again. Whoever started it says how it ended. */
export async function watchOver(level: string, what: string, startedId: string): Promise<void> {
  if (!VERBS[what]) return
  underWay.set(level, { what, id: startedId, now: { operation: what, ended: false, run_id: null, warnings: [] } })
  await follow(level, startedId, ({ ended }) => ended, (now) => heard(level, startedId, now), true).catch(() => undefined)
  if (watched(level, startedId)) underWay.delete(level)
  touch()
}
/** How a call goes that is watched over; undefined once it ended. */
export const watched = (level: string, startedId: string | null): Started | undefined => {
  const going = underWay.get(level)
  return startedId && going?.id === startedId ? going.now : undefined
}
/** An answer on how it goes: its watch asks, and so does the page with its result, which show the
 * same by this. One that comes after its end was heard changes nothing. */
export function heard(level: string, startedId: string, now: Started): void {
  const going = underWay.get(level)
  if (going?.id !== startedId) return
  if (now.ended) underWay.delete(level)
  else underWay.set(level, { ...going, now })
}

const count = (n: number, one: string, many = `${one}s`): string => `${n.toLocaleString('en')} ${n === 1 ? one : many}`
/** What a backup has, as its row says it: `14 catalogs · 31 files · 3 secrets (encrypted)`. */
export function holdsOf({ catalogs, files, secrets, needs_passphrase }: Pick<Backup, 'catalogs' | 'files' | 'secrets' | 'needs_passphrase'>): string {
  const sealed = secrets ? [`${count(secrets, 'secret')} (encrypted)`] : needs_passphrase ? [] : ['no secrets, so no passphrase']
  return [count(catalogs, 'catalog'), count(files, 'file'), ...sealed].join(' · ')
}

/** What an operation would do, in two lists, and whether there is anything to do. */
export interface Plan { does: [string, string[]]; leaves: [string, string[]]; some: boolean }
type Report = Record<string, unknown>
const NAMED = 8
const names = (all: unknown): string[] => (Array.isArray(all) ? all.map(String) : [])
/** `the runtimes: a, b and 3 more`. */
function listed(what: string, all: unknown): string[] {
  const every = names(all)
  if (!every.length) return []
  const more = every.length > NAMED ? ` and ${every.length - NAMED} more` : ''
  return [`${what}: ${every.slice(0, NAMED).join(', ')}${more}`]
}
const n = (value: unknown): number => (typeof value === 'number' ? value : 0)
const part = (report: Report, name: string): Report => (report[name] ?? {}) as Report
/** `12 promote words`: how many, as a backup tells nobody which. */
function wordsIn(holds: Report): string[] {
  const words = n(part(holds, 'settings').promote_words)
  return words ? [count(words, 'promote word')] : []
}

const PLANS: Record<string, (report: Report) => Plan> = {
  'backup.create': (report) => {
    const [holds, skips] = [part(report, 'holds'), part(report, 'skips')]
    return {
      does: ['It holds', [
        `${count(n(report.catalogs), 'catalog')}, copied while they are open`,
        `${count(n(report.files), 'file')} of ${count(names(holds.scopes).length, 'scope')} (folders, projects, lakes)`,
        ...listed('the secret of each profile, encrypted', holds.secrets),
        ...wordsIn(holds),
        `${humanSize(n(report.bytes))} in all`,
      ]],
      leaves: ['It skips (made again, or thrown away)', [
        ...listed('runtimes, but for each runtime.toml', skips.runtimes),
        ...listed('the package store', skips.package_stores),
        ...listed('folders that tools make again', skips.rebuilt),
        n(skips.trash) ? `temp scopes, and ${count(n(skips.trash), 'thing')} in the trash` : 'temp scopes and the trash',
      ]],
      some: true,
    }
  },
  'backup.restore': (report) => {
    const [holds, rebuilt] = [part(report, 'holds'), part(report, 'rebuilt')]
    const brings = report.without_secrets !== true
    return {
      does: ['It would put back', [
        `${count(n(report.catalogs), 'catalog')}, in place of today’s`,
        `${count(n(report.files), 'file')} of its scopes, ${humanSize(n(report.bytes))} in all`,
        ...(brings ? listed('the secret of each profile', holds.secrets) : ['no secret: no password or key of a profile']),
        ...wordsIn(holds),
      ]],
      leaves: ['It leaves', [
        'the level as it is now: it is kept, and shows here as replaced',
        ...listed('profiles that go on with the secret this computer has', report.secrets_here),
        ...listed('profiles that need their secret set again', report.without_secret),
        ...listed('profiles whose secret the OS keyring tells nothing of', report.secrets_untold),
        ...listed('runtimes, built again when they are next used', rebuilt.runtimes),
        'the package store, temp scopes and the trash',
        ...(brings ? listed('profiles whose secret was gone when it was made', holds.needs_secret) : []),
      ]],
      some: true,
    }
  },
  'backup.prune': (report) => {
    const gone = (Array.isArray(report.backups) ? report.backups : []) as Backup[]
    const [kept, left] = [names(report.kept), names(report.leftovers)]
    return {
      does: ['It deletes', [
        ...gone.slice(0, 20).map(({ name, bytes }) => `${name} · ${humanSize(bytes)}`),
        ...(gone.length > 20 ? [`and ${gone.length - 20} more`] : []),
        ...listed('what a backup that was cut short left', left),
        ...(gone.length || left.length ? [] : ['nothing']),
      ]],
      leaves: [`It keeps (keep_last = ${n(report.keep_last)})`, [
        kept.length ? `the newest ${kept.length}, down to ${kept[kept.length - 1]}` : 'none: there are no backups to keep',
        'levels that a restore replaced, and backups made elsewhere',
      ]],
      some: gone.length > 0 || left.length > 0,
    }
  },
  'backup.delete': (report) => ({
    does: ['It deletes', [`${String(report.name)} · ${humanSize(n(report.bytes))}`]],
    leaves: ['It leaves', ['the level, and every other backup']],
    some: true,
  }),
}
export const planOf = (operation: string, report: Report): Plan | null => PLANS[operation]?.(report) ?? null
