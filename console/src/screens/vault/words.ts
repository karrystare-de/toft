// How the vault's pages say what a profile is: where it is, how its last test went, what is known
// of its secret, and what needs a look.
import { visible } from '../../text'
import { startedAt } from '../../time'
import { many, number } from '../lakes/words'
import type { Profile, SecretState, Settings } from './shapes'

export const PROD = 'prod'
export const isProd = ({ environment }: Pick<Profile, 'environment'>): boolean => environment === PROD
export const isArchived = ({ archived_at: at }: Pick<Profile, 'archived_at'>): boolean => at !== null
export const isLive = (one: Profile): boolean => !isArchived(one)

// the settings that say where a system is, and who logs in, whatever platform has them
const WHERE = ['dsn', 'base_url', 'host', 'server', 'path'] as const
const WHO = ['user', 'mailbox', 'client_id'] as const
const first = (settings: Settings, names: readonly string[]): string => {
  const name = names.find((one) => settings[one] !== undefined && settings[one] !== '')
  return name ? String(settings[name]) : ''
}
/** `db2.example/shop`: where the system is, as its settings say it; '' when they don't. */
export function whereOf({ settings }: Pick<Profile, 'settings'>): string {
  const place = first(settings, WHERE)
  return place && settings.host !== undefined && settings.database !== undefined ? `${place}/${settings.database}` : place
}
export const whoOf = ({ settings }: Pick<Profile, 'settings'>): string => first(settings, WHO)
/** `oracle · db1:1521/ORCL · toft_reader`. */
export const aboutOf = (one: Profile): string => [one.platform, whereOf(one), whoOf(one)].filter(Boolean).join(' · ')

const RUNNING = 'running'
export const isBeingTested = ({ last_test: last }: Pick<Profile, 'last_test'>): boolean => last?.status === RUNNING
export const failedLast = ({ last_test: last, changed }: Profile): boolean =>
  !!last && !changed && last.status !== 'success' && last.status !== RUNNING
/** What a person should look at: it did not answer (as one whose secret is gone), may not any more, or
 * has no secret to log in with. */
export const needsALook = (one: Profile): boolean =>
  isLive(one) && (one.changed || failedLast(one) || one.secret === 'not_set')

/** How the last test went, as a pill and what stands under it. */
export interface Verdict { pill: string; look: 'success' | 'failed' | 'partial' | 'quiet' | 'running'; text: string }
export function verdictOf(one: Profile, testing: boolean): Verdict {
  const last = one.last_test
  if (one.archived_at) return { pill: 'archived', look: 'quiet', text: startedAt(one.archived_at) }
  if (testing || isBeingTested(one)) return { pill: 'testing…', look: 'running', text: 'a few seconds' }
  if (one.changed) return { pill: 'test again', look: 'partial', text: 'changed since its last test' }
  if (!last) return { pill: 'never tested', look: 'quiet', text: `added ${startedAt(one.created_at)}` }
  if (last.status === 'success') return { pill: 'ok', look: 'success', text: startedAt(last.started_at) }
  return { pill: 'failed', look: 'failed', text: [last.code ?? last.status, startedAt(last.started_at)].map(visible).join(' · ') }
}

export const SECRETS: Record<SecretState, { said: string; look: string }> = {
  set: { said: 'set', look: 'is-set' },
  not_set: { said: 'not set', look: 'is-lacking' },
  gone: { said: 'set, but gone from the keyring', look: 'is-lacking' },
  needs_none: { said: 'needs none', look: '' },
  deleted: { said: 'deleted', look: '' },
}

/** What was looked for is in its name, platform, tag, classification or a setting. */
export function holds(one: Profile, word: string): boolean {
  const said = [one.name, one.platform, one.environment ?? '', one.classification, ...Object.values(one.settings).map(String)]
  return said.some((text) => text.toLowerCase().includes(word))
}

export interface Group { tag: string | null; name: string; text: string; profiles: Profile[] }
/** The profiles by their tag: production first, and those that every session can use last.
 * `live`: they can be used, and changed. `gone`: they were archived, or (`tenant`) their level was. */
export function groupsOf(profiles: readonly Profile[], state: 'live' | 'gone' | 'tenant'): Group[] {
  const tags = [...new Set(profiles.map(({ environment }) => environment))]
  const place = (tag: string | null) => (tag === PROD ? 0 : tag === 'dev' ? 1 : tag ? 2 : 3)
  tags.sort((a, b) => place(a) - place(b) || (a ?? '').localeCompare(b ?? ''))
  const prod = {
    live: 'Every test, change and archive here asks first', gone: 'Were live systems; no call can use them any more',
    tenant: 'The live systems of a tenant that is archived',
  }[state]
  return tags.map((tag) => ({
    tag,
    name: tag === PROD ? 'Production' : tag === 'dev' ? 'Development' : tag ?? 'Any environment',
    text: tag === PROD ? prod : tag ? `Used by sessions opened in ${tag}` : 'No environment tag, so every session can use them',
    profiles: profiles.filter(({ environment }) => environment === tag),
  }))
}

/** `5 profiles in acme, 2 of them for production. 1 failed its last test, 1 has no secret.` */
export function lineOf(live: readonly Profile[], level: string): string {
  if (!live.length) return `Where ${level}’s systems are, and who logs in to them.`
  const count = (is: (one: Profile) => boolean) => live.filter(is).length
  const prods = count(isProd)
  const tags = live.length === 1 ? (prods ? 'for production' : 'not for production') : prods ? `${number(prods)} of them for production` : 'none of them for production'
  const say = (n: number, one: string, several: string) => (!n ? '' : live.length === 1 ? one : `${number(n)} ${n === 1 ? one : several}`)
  const said = [
    say(count(failedLast), 'failed its last test', 'failed their last test'),
    say(count(({ secret }) => secret === 'not_set'), 'has no secret', 'have no secret'),
    say(count(({ changed }) => changed), 'changed since its last test', 'changed since their last test'),
    say(count(({ last_test: last }) => !last), 'was never tested', 'were never tested'),
  ].filter(Boolean)
  const all = live.length === 1 ? 'It answered its last test.' : 'Every one answered its last test.'
  return `${many(live.length, 'profile')} in ${level}, ${tags}. ${said.length ? `${live.length === 1 ? 'It ' : ''}${said.join(', ')}.` : count(isBeingTested) ? '' : all}`.trim()
}

/** `pipeline orders, preset nightly and 3 more`: the first of what names a profile. */
export function namedSaid(names: readonly string[], total: number): string {
  const shown = names.slice(0, 3)
  return `${shown.map(visible).join(', ')}${total > shown.length ? ` and ${number(total - shown.length)} more` : ''}`
}
export const things = (n: number): string => many(n, 'thing')
