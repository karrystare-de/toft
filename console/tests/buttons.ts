// Every button of the console as its template writes it: which act it names, and its words; and each
// other place in the sources that hears a key.
import { type ElementNode, NodeTypes, parse, type TemplateChildNode } from '@vue/compiler-dom'
import { type Act, ACTS, LEVELS, MENU } from '../src/acts'

/** Each component of the console as it is written, by its file. */
export const SOURCES = import.meta.glob('../src/**/*.vue', { eager: true, import: 'default', query: '?raw' }) as Record<string, string>
/** The files of the console whose source has `what`. */
export const filesWith = (what: RegExp): string[] => Object.entries(SOURCES).flatMap(([file, source]) => (what.test(source) ? [file.slice('../src/'.length)] : []))
export interface Written {
  file: string; tag: string
  /** The acts it can have, whatever its page is like then. */
  acts: Act[]
  alike: boolean; words: string; props: string[]
}
/** Those whose act is a name in their page's own list: the acts of that list. Their page's test finds one
 * that is there and does not stand here. */
const BY_NAME: Record<string, readonly Act[]> = {
  'screens/artifacts/ArtifactsPage.vue: act': ['type', 'kind', 'stage', 'level', 'status'],
  'screens/documents/DocumentPage.vue: one.act': ['checklist', 'filter', 'backlinks', 'unlinkedPanel', 'versions', 'links', 'graphPanel'],
  'screens/inbox/CaptureForm.vue: act': ['asNote', 'asTask', 'asIdea', 'asLink', 'asFile', 'asLog'],
  'screens/inbox/SortPart.vue: act': ['initiative', 'addLink'],
  'screens/projects/MoreMenu.vue: entry.act': Object.keys(MENU) as (keyof typeof MENU)[],
  'screens/queries/NamesOf.vue: acting': ['loadNames', 'stopReading'],
  'screens/runs/RunsPage.vue: act': ['status', 'runsIn', 'module', 'environment', 'startedFrom'],
  'screens/search/SearchPage.vue: facet.act': ['type', 'kind', 'level', 'stage'],
  'screens/storage/ScopesPage.vue: act': ['kind', 'status', 'classification'],
  'shell/LevelButton.vue: act': [...LEVELS, 'global'], 'shell/ArchivedLevels.vue: act': LEVELS.slice(1),
  'components/ConfirmBox.vue: by': ['confirm', 'yes'],
  // who has one of these names its act, and is read there
  'components/KeyButton.vue: act.value': [], 'components/ChoiceRow.vue: props.act': [], 'components/CheckRow.vue: props.act': [],
}
/** The acts of an expression, `now ? 'pin' : 'remove'`: all that can come of it. One that can't be read
 * here is refused, or no test would know of it before a page shows it. */
function actsIn(file: string, code: string): Act[] {
  // `v-bind="keyless ? { alike: true as const } : { act: 'mark' as const }"` is with its key, or without
  const said = code.replace(/^\(\) => /, '').replace(/^\((.*)\)$/, '$1').replace(/\{ act: (\S+)(?: as const)? \}/, '$1').replace(/\{ alike: true(?: as const)? \}/, 'undefined').trim()
  const [, one = said, other = 'undefined'] = /^.+? \? (\S+) : (\S+)$/.exec(said) ?? []
  return [one, other].flatMap((name) => {
    const [, act = ''] = /^'(\w+)'$/.exec(name) ?? []
    const listed = name === 'undefined' ? [] : BY_NAME[`${file}: ${name}`] ?? (act in ACTS ? [act as Act] : null)
    if (!listed) throw new Error(`${file}: which act is “${name}”? Write it out there, or name its acts in BY_NAME (tests/buttons.ts)`)
    return listed
  })
}
/** The words of a template: what stands there, and each text of an expression. */
const wordsOf = (nodes: TemplateChildNode[]): string => nodes.map((node) => {
  if (node.type === NodeTypes.TEXT) return node.content
  if (node.type === NodeTypes.INTERPOLATION) return ` {${node.content.loc.source.replaceAll('\n', ' ')}} `
  return node.type === NodeTypes.ELEMENT ? wordsOf(node.children) : ''
}).join('').replace(/\s+/g, ' ').trim()

function elements(): { file: string; node: ElementNode }[] {
  const found: { file: string; node: ElementNode }[] = []
  const walk = (file: string, nodes: TemplateChildNode[]) => {
    for (const node of nodes) {
      if (node.type !== NodeTypes.ELEMENT) continue
      found.push({ file, node })
      walk(file, node.children)
    }
  }
  for (const [file, source] of Object.entries(SOURCES)) walk(file.slice('../src/'.length), parse(source).children)
  return found
}
export const written = (...tags: string[]): Written[] => elements().filter(({ node }) => tags.includes(node.tag)).map(({ file, node }) => {
  const props = node.props.map((prop) => (prop.type === NodeTypes.ATTRIBUTE ? `${prop.name}=${prop.value?.content ?? ''}` : prop.loc.source))
  const say = (name: string) => props.find((prop) => prop.startsWith(`${name}=`))?.slice(name.length + 1).replace(/^"([^]*)"$/, '$1')
  // the act of a button in each row is one as any other
  const [plain, computed] = [say('act') ?? say('in-row'), say(':act') ?? say(':in-row') ?? say('v-bind')]
  return {
    file, tag: node.tag, acts: plain ? actsIn(file, `'${plain}'`) : computed ? actsIn(file, computed) : [], alike: say('alike') !== undefined, props,
    words: wordsOf(node.children) || (say('label') ?? say(':label') ?? say('name') ?? say(':name') ?? ''),
  }
})

/** The texts in the expressions of `code`, and what stands beside them: `{on ? 'Archive' : 'Restore'}`
 * says either. An act is written so too. */
export function literalsOf(code: string): string[] {
  if (/^\w+$/.test(code)) return [code]
  const between = code.replace(/\{[^{}]*(\{[^{}]*\}[^{}]*)*\}/g, ' ').replace(/\s+/g, ' ').trim()
  const texts = [...code.matchAll(/'([^']*)'|`([^`$]*)/g)].map(([, one, other]) => (one ?? other ?? '').trim())
  return [...new Set([between, ...texts])].filter((one) => /[A-Za-z]/.test(one))
}
/** What a button that is drawn says, without its key. */
export function saysOf(button: Element): string {
  const words = button.cloneNode(true) as Element
  for (const other of words.querySelectorAll('.keys, .tip, .count, .level-square')) other.remove()
  return button.getAttribute('aria-label') ?? (words.textContent ?? '').replace(/\s+/g, ' ').trim()
}
/** The table's keys, and what a button says that has one: nothing else is behind that key, and what says
 * so has no other. */
export const KEY_OF_WORDS: [keys: string, words: RegExp][] = [
  ['Delete', /^(Archive\b|Delete\b|Move to( the)? trash|Remove\b(?! a package)|Trash\b|Clear it$)/],
  ['F2', /^Rename\b/],
  ['Alt+X', /^(Clear( filters)?$|All modules$|Show all\b|Show them all$|Show every (task|capture)$|Back to the order they came in$)/],
  ['Alt+M', /^(More\b(?=.)|Older (versions|runs)|Next .*rows|Show( \{.*)? more\b|older revision|rows|more$)/],
  ['Alt+R', /^(Run\b(?! a uv command)|Re-run\b|Doctor$)/],
  ['Ctrl+S', /^Save( version| the template| as rev.*| as query…)?$/],
]
/** The key that a button with these words has, when the table has one for them. */
export const wordsKey = (said: string): string | undefined => KEY_OF_WORDS.find(([, words]) => words.test(said))?.[0]

/** What the browser does with a key wherever its reader is, or in a text. Alt+D goes to its address and
 * Alt+E and Alt+F open its menu only where a page leaves them; Alt+I it keeps in a text of several
 * lines, where the page hears no key after it (tried in Edge, 2026-12-25). */
export const BROWSERS = [
  'Ctrl+N', 'Ctrl+T', 'Ctrl+W', 'Ctrl+Shift+N', 'Ctrl+Shift+T', 'Ctrl+Shift+W', 'Ctrl+Tab', 'Ctrl+Shift+Tab', 'Ctrl+PageUp', 'Ctrl+PageDown', 'Tab', 'Shift+Tab',
  'F3', 'F5', 'F7', 'F11', 'F12', 'Ctrl+R', 'Ctrl+Shift+R', 'Ctrl+Shift+I', 'Ctrl+Shift+J', 'Ctrl+Shift+C', 'Ctrl+C', 'Ctrl+V', 'Ctrl+X', 'Ctrl+A', 'Ctrl+P', 'Ctrl+J', 'Ctrl+H',
  'Ctrl+L', 'Ctrl+D', 'Ctrl+O', 'Ctrl+U', 'Ctrl+G', 'Ctrl+0', 'Alt+F4', 'Alt+Tab', 'Alt+Space', 'Alt+Home', 'Alt+I',
]

// -- where a key is heard --------------------------------------------------------------------------

const ALL = { ...SOURCES, ...import.meta.glob(['../src/**/*.ts', '../public/*.js'], { eager: true, import: 'default', query: '?raw' }) } as Record<string, string>
/** The acts that a component registers in its script, with no button that shows them. */
export const registered = (): { file: string; acts: Act[]; run: string }[] => Object.entries(ALL).filter(([path]) => path !== '../src/keys.ts').flatMap(([path, source]) => {
  const file = path.slice('../src/'.length)
  return [...source.matchAll(/\buse(?:(Filter)Key|Key\((?:\s*(\(\) => [^,]+),\s*([\w.]+|\(\) => [^,{]+)?)?)/g)]
    .map(([, filter, code = '', run = '']) => ({ file, acts: filter ? ['filter'] : actsIn(file, code.trim()), run }))
})

/** A key of one line of text, on the field itself: Enter, Esc and the arrows, with no Ctrl or Alt. */
const OF_A_FIELD = /^@keydown(\.(enter|esc|up|down|shift|exact|prevent|stop))+="/
/** Each file that hears a key by itself, beside the fields of its template: what it says of that. */
export function hearing(): Map<string, string[]> {
  const fields = new Map<string, string[]>()
  for (const { file, node } of elements()) {
    if (!/^(input|textarea)$/.test(node.tag)) continue
    for (const { loc } of node.props) if (OF_A_FIELD.test(loc.source)) fields.set(file, [...fields.get(file) ?? [], loc.source])
  }
  return new Map(Object.entries(ALL).map(([path, source]): [string, string[]] => {
    const file = path.replace(/^\.\.\/(src\/)?/, '')
    const bare = (fields.get(file) ?? []).reduce((text, one) => text.replace(one, ''), source).replace(/\/\*[^]*?\*\/|\/\/ .*|<!--[^]*?-->/g, '')
    return [file, [...new Set(bare.match(/access-?key|\bon-?key\w*|\w*key(down|up|press|map)\b/gi) ?? [])]]
  }).filter(([, found]) => found.length))
}
/** The lines that listen to keys in all of a window or a document, by their file: not to those of a text alone. */
export const listeners = (): Record<string, string[]> => Object.fromEntries(Object.entries(ALL).map(([path, source]): [string, string[]] => [
  path.replace(/^\.\.\/(src\/)?/, ''),
  source.split('\n').filter((line) => /(?<!contentDOM\.)addEventListener\(/.test(line) && /['"]key(down|up|press)['"]/.test(line)).map((line) => line.trim().replace(/ \/\/ .*/, '')),
]).filter(([file, found]) => found.length && !file.startsWith('public/'))) // JupyterLab’s page is another window
/** The names of the parts that take keys themselves (`usePartKeys`). */
export const partsWritten = (): string[] => Object.entries(ALL).filter(([path]) => path !== '../src/keys.ts')
  .flatMap(([path, source]) => [...source.matchAll(/\busePartKeys\((?:\{\s*name: '([^']+)')?/g)].map(([, name]) => name ?? `${path}: a part whose name can’t be read`))
