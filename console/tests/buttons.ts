// Every button of the console as its template writes it: which act it names, and its words.
import { NodeTypes, parse, type TemplateChildNode } from '@vue/compiler-dom'

const SOURCES = import.meta.glob('../src/**/*.vue', { eager: true, import: 'default', query: '?raw' }) as Record<string, string>
export interface Written { file: string; tag: string; act: string; alike: boolean; words: string; props: string[] }
/** The words of a template: what stands there, and each text of an expression. */
const wordsOf = (nodes: TemplateChildNode[]): string => nodes.map((node) => {
  if (node.type === NodeTypes.TEXT) return node.content
  if (node.type === NodeTypes.INTERPOLATION) return ` {${node.content.loc.source.replaceAll('\n', ' ')}} `
  return node.type === NodeTypes.ELEMENT ? wordsOf(node.children) : ''
}).join('').replace(/\s+/g, ' ').trim()

export function written(...tags: string[]): Written[] {
  const found: Written[] = []
  const walk = (file: string, nodes: TemplateChildNode[]) => {
    for (const node of nodes) {
      if (node.type !== NodeTypes.ELEMENT) continue
      if (tags.includes(node.tag)) {
        const props = node.props.map((prop) => (prop.type === NodeTypes.ATTRIBUTE ? `${prop.name}=${prop.value?.content ?? ''}` : prop.loc.source))
        const say = (name: string) => props.find((prop) => prop.startsWith(`${name}=`))?.slice(name.length + 1)
        found.push({
          file: file.slice('../src/'.length), tag: node.tag, act: say('act') ?? say(':act') ?? say('v-bind') ?? '', alike: say('alike') !== undefined, props,
          words: wordsOf(node.children) || (say('label') ?? say(':label') ?? say('name') ?? say(':name') ?? ''),
        })
      }
      walk(file, node.children)
    }
  }
  for (const [file, source] of Object.entries(SOURCES)) walk(file, parse(source).children)
  return found
}

/** The acts that a component registers in its script, with no button that shows them. */
export function registered(): { file: string; act: string }[] {
  return Object.entries(SOURCES).flatMap(([file, source]) => [...source.matchAll(/\buse(Filter)?Key\(\s*(?:\(\) => ([^,]*(?:'[^']*'[^,]*)*),)?/g)]
    .flatMap(([, filter, code = '']) => (filter ? ['filter'] : literalsOf(code))).map((act) => ({ file: file.slice('../src/'.length), act })))
}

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
  for (const other of words.querySelectorAll('.keys, .tip, .count')) other.remove()
  return button.getAttribute('aria-label') ?? (words.textContent ?? '').replace(/\s+/g, ' ').trim()
}
/** The table's keys, and what a button says that has one: nothing else is behind that key, and what says
 * so has no other. */
export const KEY_OF_WORDS: [keys: string, words: RegExp][] = [
  ['Delete', /^(Archive\b|Delete\b|Move to( the)? trash|Remove\b(?! a package)|Trash\b|Clear it$)/],
  ['F2', /^Rename\b/],
  ['Alt+X', /^(Clear( filters)?$|All modules$|Show all\b|Show them all$|Show every task$)/],
  ['Alt+M', /^(More\b(?=.)|Older (versions|runs)|Next .*rows|Show( \{.*)? more\b|older revision|rows|more$)/],
  ['Alt+R', /^(Run\b(?! a uv command)|Re-run\b|Doctor$)/],
  ['Ctrl+S', /^Save( version| as rev.*)?$/],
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
