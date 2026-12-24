// The commands that do what a form does: a path is typed as it is in bash and in PowerShell.
import { start } from '../../levels'
import type { Row } from './adding'
import type { Details } from './copying'

/** `text` as one word of a command, in both shells alike; null for one they read differently. */
export function quoted(text: string): string | null {
  if (/^[\w@%+=:,./-]+$/.test(text)) return text
  if (/[\r\n\0]/.test(text)) return null
  if (!text.includes('\'')) return `'${text}'`
  return /["$`!“”„]/.test(text) || /\\\\|\\$/.test(text) ? null : `"${text}"`
}

/** What adds the one file of a form that is named by its path. */
export function addCommand(level: string, { from, title, own, said, move, yes }: Row, { source, tags }: Details): string | null {
  const words = [
    '--tenant', level, 'docs', 'library-add', String(from),
    ...(title.trim() && !own ? ['--title', title.trim()] : []),
    ...(said?.takes_over ? ['--take-over'] : []),
    ...(source ? ['--source', source] : []),
    ...(tags?.length ? ['--tags', tags.join(',')] : []),
    ...(move ? ['--mode', 'move'] : []),
    ...(yes ? ['--confirm'] : []),
  ].map(quoted)
  return words.includes(null) ? null : words.join(' ')
}

/** A command after what the owner types for toft, as the clipboard gets it. */
export const whole = (command: string) => {
  const toft = start.value?.toft ?? 'toft'
  return { command: `${toft} ${command}`, lacks: [], folder: toft !== 'toft' }
}
