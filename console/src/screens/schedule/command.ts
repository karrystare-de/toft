// What the form does as a command of toft's, for who copies it.
import { quoted } from '../library/command'
import type { Params } from './fields'
import type { Which } from './changes'

/** The words after `toft`, or null when a value can't be typed the same in every shell. `of`: the entry
 * that is changed; none for a new one. */
export function commandOf(level: string, of: ({ id: string } & Which) | null, said: Params): string | null {
  const { title, ...rest } = said
  const words = ['--tenant', level, 'schedule', of ? 'update' : 'create', of ? of.id : String(title || 'TITLE')]
  if (of && title !== undefined) words.push('--title', String(title))
  if (of?.on && !of.every) words.push('--on', of.on)
  if (of?.every) words.push('--every', ...(of.on ? ['--on', of.on] : []))
  for (const [name, value] of Object.entries(rest)) {
    const flag = `--${name.replaceAll('_', '-')}`
    if (value === true) words.push(flag)
    else if (value === false) words.push(`--no-${name.replaceAll('_', '-')}`)
    else words.push(flag, Array.isArray(value) ? value.join(',') : String(value))
  }
  const typed = words.map(quoted)
  return typed.includes(null) ? null : typed.join(' ')
}
