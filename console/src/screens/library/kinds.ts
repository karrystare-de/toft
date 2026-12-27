// The sign and the group of a file: what is in it decides (`kind`), and its name's ending tells
// slides from sheets, which toft does not look into.
export const GROUPS = {
  pdf: 'PDF', image: 'Images', text: 'Text', slides: 'Slides', sheet: 'Spreadsheets', other: 'Other',
} as const
export type Group = keyof typeof GROUPS
/** What each sign is drawn on, and with. */
export const COLOURS: Record<Group, readonly [ground: string, ink: string]> = {
  pdf: ['var(--bad-soft)', 'var(--bad)'], image: ['var(--dry-soft)', 'var(--dry-ink)'], text: ['var(--good-soft)', 'var(--good-ink)'],
  slides: ['var(--warn-soft)', 'var(--warn-ink)'], sheet: ['var(--teal-soft)', 'var(--teal-ink)'], other: ['var(--inset)', 'var(--ink-2)'],
}

const BY_ENDING: Record<string, Group> = Object.fromEntries([
  ...['ppt', 'pptx', 'pptm', 'odp', 'key'].map((ending) => [ending, 'slides'] as const),
  ...['xls', 'xlsx', 'xlsm', 'xlsb', 'ods'].map((ending) => [ending, 'sheet'] as const),
])
/** Those a name promises, for a file nobody has looked into yet. */
const PROMISED: Record<string, Group> = {
  pdf: 'pdf', png: 'image', jpg: 'image', jpeg: 'image', gif: 'image', webp: 'image', avif: 'image', bmp: 'image', svg: 'image',
  txt: 'text', md: 'text', csv: 'text', tsv: 'text', sql: 'text', json: 'text', log: 'text', py: 'text', xml: 'text', yaml: 'text', yml: 'text', html: 'text',
}

/** `pdf` of `a.b.PDF`; '' for a name without one. */
export const endingOf = (name: string): string => /.\.([\p{L}\p{N}][\p{L}\p{N}-]{0,11})$/u.exec(name)?.[1]?.toLowerCase() ?? ''

export function groupOf(name: string | null, kind?: string | null): Group {
  if (kind === 'pdf' || kind === 'image' || kind === 'text') return kind
  const ending = endingOf(name ?? '')
  return BY_ENDING[ending] ?? (kind ? 'other' : PROMISED[ending] ?? 'other')
}
/** The few letters of its sign. */
export const signOf = (name: string | null): string => (endingOf(name ?? '') || 'file').toUpperCase().slice(0, 5)
