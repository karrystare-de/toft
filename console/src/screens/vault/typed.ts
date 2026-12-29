// What a form for a profile holds, and what is sent of it: of a new one everything that was given, of
// one that is changed only what was changed. The secret is among it as it was typed, and in no
// other text this makes.
import type { Asked, PlatformForm, Profile, Settings } from './shapes'

export interface Typed {
  name: string
  platform: string
  tag: string
  /** '' for what the server gives by itself. */
  classification: string
  /** The settings that have a field, by their name. */
  settings: Record<string, string>
  /** The others, one `NAME=VALUE` a line. */
  more: string
  secret: string
}
export type Part = keyof Typed | `settings.${string}`
export interface Wrong { at: Part; message: string; hint: string }

const saidOf = (settings: Settings): Record<string, string> =>
  Object.fromEntries(Object.entries(settings).map(([name, value]) => [name, String(value)]))
const asked = (form: PlatformForm | undefined): Asked[] => form?.form.settings ?? []

/** The form of a profile as it is, or as the archived one was that is added again; empty for a new one. */
export function opened(one: Profile | null, form: PlatformForm | undefined): Typed {
  const settings = one ? saidOf(one.settings) : {}
  const own = new Set(asked(form).map(({ name }) => name))
  return {
    name: one?.name ?? '', platform: one?.platform ?? '', tag: one?.environment ?? '',
    classification: one?.classification ?? '',
    settings: Object.fromEntries(Object.entries(settings).filter(([name]) => own.has(name))),
    more: Object.entries(settings).filter(([name]) => !own.has(name)).map(([name, value]) => `${name}=${value}`).join('\n'),
    secret: '',
  }
}

/** The settings that are given: each field that is not empty, and each line; or what is `wrong`. */
export function settingsOf(typed: Typed, form: PlatformForm | undefined): { settings: Record<string, string>; wrong?: Wrong } {
  const settings: Record<string, string> = {}
  for (const { name } of asked(form)) {
    const text = typed.settings[name]?.trim()
    if (text) settings[name] = text
  }
  for (const line of typed.more.split('\n').map((one) => one.trim()).filter(Boolean)) {
    const at = line.indexOf('=')
    const name = line.slice(0, Math.max(at, 0)).trim()
    // the line is not repeated: a secret may have been typed there
    if (!name) return { settings, wrong: { at: 'more', message: 'A line here is no NAME=VALUE', hint: 'Give each setting a line of its own, such as port=1521.' } }
    if (name in settings) return { settings, wrong: { at: 'more', message: `${name} is given twice`, hint: 'Keep one of the two.' } }
    settings[name] = line.slice(at + 1).trim()
  }
  return { settings }
}

/** The settings that a platform needs and `settings` has not. Those that stand for one do so together
 * (`host` and `service` for `dsn`): with one of them given, the rest of them is missing. The server's
 * rule (`profiles.lacking`): `lacks.json` holds what both say. */
export function lacking(form: PlatformForm | undefined, settings: Record<string, string>): string[] {
  const without = asked(form).filter(({ name, required }) => required && !settings[name]).flatMap(({ name }) => {
    const forIt = (form?.form.more ?? []).filter((one) => one.stands_for.includes(name)).map((one) => one.name)
    const left = forIt.filter((one) => !settings[one])
    return left.length === forIt.length ? [name] : left
  })
  return [...new Set(without)]
}

/** The first setting to give before it is sent: not one that the profile lacked before, nor any while
 * a line is no setting, which is said when it is sent. */
export function missing(typed: Typed, form: PlatformForm | undefined, was: Profile | null): string | undefined {
  const { settings, wrong } = settingsOf(typed, form)
  const before = was ? lacking(form, saidOf(was.settings)) : []
  return wrong ? undefined : lacking(form, settings).find((name) => !before.includes(name))
}

/** What is sent: of a change only what changes, where null takes a setting away. */
export function given(typed: Typed, settings: Record<string, string>, was: Profile | null, form: PlatformForm | undefined): Record<string, unknown> {
  const { classification, tag } = typed
  const secret = form?.form.secret === null ? '' : typed.secret // of another platform that was picked before
  if (!was) {
    return {
      name: typed.name.trim(), platform: typed.platform, settings,
      ...(tag ? { tag } : {}), ...(classification ? { classification } : {}), ...(secret ? { secret } : {}),
    }
  }
  const before = saidOf(was.settings)
  const changes: Record<string, string | null> = {
    ...Object.fromEntries(Object.entries(settings).filter(([name, value]) => before[name] !== value)),
    ...Object.fromEntries(Object.keys(before).filter((name) => !(name in settings)).map((name) => [name, null])),
  }
  return {
    ...(Object.keys(changes).length ? { settings: changes } : {}),
    ...(tag !== (was.environment ?? '') ? { tag } : {}),
    ...(classification && classification !== was.classification ? { classification } : {}),
    ...(secret ? { secret } : {}),
  }
}

const ABOUT: Record<string, Part> = {
  INVALID_NAME: 'name', PROFILE_EXISTS: 'name', PROFILE_PLATFORM_UNOWNED: 'platform', SECRET_IN_SETTINGS: 'more', SETTING_NAME_CLASH: 'more', SETTINGS_INVALID: 'more',
}
/** The field that a refusal is about, by its code; of the settings the one it names, when that has
 * a field of its own. */
export function partOf({ code, message }: { code: string; message: string }, form: PlatformForm | undefined): Part | undefined {
  const at = ABOUT[code]
  if (at !== 'more') return at
  const named = asked(form).find(({ name }) => message.includes(`\`${name}\``))
  return named ? `settings.${named.name}` : at
}
