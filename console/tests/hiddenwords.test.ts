// What a sighted reader sees beside a name, a part for a screen reader alone says in words: `Remove` and
// the hidden `sales`. Ctrl+K lists a button by the same words. Vue drops a space that stands between a tag
// and a `{{ … }}`, so `Remove<span class="hidden"> {{ name }}</span>` was "Removesales". This reads every
// template, so it finds one that no other test shows too.
import { type ElementNode, NodeTypes, parse, type TemplateChildNode } from '@vue/compiler-dom'
import { expect, it } from 'vitest'

const FILES = import.meta.glob<string>('../src/**/*.vue', { query: '?raw', import: 'default', eager: true })
/** What stands in a line with what is around it; all else is read, and named, by itself. */
const INLINE = ['span', 'b', 'i', 'em', 'strong', 'code', 'small', 'template']

const said = (node: ElementNode, name: string) => node.props.flatMap((prop) => (prop.type === NodeTypes.ATTRIBUTE && prop.name === name ? [prop.value?.content ?? ''] : []))[0]
const has = (node: TemplateChildNode, names: RegExp) => node.type === NodeTypes.ELEMENT && node.props.some((prop) => prop.type === NodeTypes.DIRECTIVE && names.test(prop.name))
/** The nodes beside the one `at`: without those that show only when it does not (`v-if`, `v-else`). */
function beside(nodes: readonly TemplateChildNode[], at: number): [before: TemplateChildNode[], after: TemplateChildNode[]] {
  const firstOf = (place: number): number => (has(nodes[place] as TemplateChildNode, /^else/) ? firstOf(place - 1) : place)
  const others = (from: number, to?: number) => nodes.slice(from, to).filter((_, n) => firstOf(from + n) !== firstOf(at))
  return [others(0, at), others(at + 1)]
}
/** Not a line that is read by itself, as a status is. */
const isHidden = (node: ElementNode) => node.tag === 'span' && !said(node, 'role') && (said(node, 'class') ?? '').split(' ').includes('hidden')

/** The texts that a node may say, as far as its template tells: `x` for one that is known only when it
 * runs, and `''` when it may say nothing. */
function textsOf(node: TemplateChildNode): string[] {
  if (node.type === NodeTypes.TEXT) return [node.content]
  if (node.type === NodeTypes.INTERPOLATION) {
    // `one ? 'pinned' : ''` says either; `` ` ${name}` `` begins with a space
    const parts = node.loc.source.slice(2, -2).trim().split(/(\s[?:]\s)/)
    return parts.filter((_, at) => at % 2 === 0 && parts[at + 1]?.trim() !== '?')
      .map((one) => (/^(['`]).*\1$/s.test(one) ? one.slice(1, -1).replace(/\$\{.*\}/s, 'x') : 'x'))
  }
  if (node.type !== NodeTypes.ELEMENT || said(node, 'aria-hidden') === 'true' || !node.children.length) return ['']
  return [...(INLINE.includes(node.tag) ? inLine(node.children) : [' ']), ...(has(node, /^(if|else|else-if|for)$/) ? [''] : [])]
}
const inLine = (nodes: readonly TemplateChildNode[]): string[] =>
  nodes.reduce<string[]>((texts, node) => [...new Set(textsOf(node).flatMap((one) => texts.map((text) => ends(text + one))))], [''])
/** No more of a text than how it begins and ends. */
const ends = (text: string) => (text.length < 3 ? text : text.slice(0, 1) + text.slice(-1))
const WORD = /[\p{L}\p{N}…]/u // `Delete…` too
const joins = (before: string[], after: string[]) => before.some((one) => WORD.test(one.at(-1) ?? '')) && after.some((one) => WORD.test(one[0] ?? ''))

/** The hidden parts of a template that run into the word before or after them: the line of each. */
function joinedIn(source: string): number[] {
  const found: number[] = []
  const look = (nodes: readonly TemplateChildNode[]) => {
    nodes.forEach((node, at) => {
      if (node.type !== NodeTypes.ELEMENT || node.tag === 'script') return
      const [before, after] = beside(nodes, at)
      const own = inLine(node.children)
      if (isHidden(node) && (joins(inLine(before), own) || joins(own, inLine(after)))) found.push(node.loc.start.line)
      look(node.children)
    })
  }
  look(parse(source).children)
  return found
}

it('no hidden part of a name runs into the word beside it', () => {
  expect(Object.keys(FILES).length).toBeGreaterThan(100)
  expect(Object.entries(FILES).flatMap(([file, source]) => joinedIn(source).map((line) => `${file}:${line}`))).toEqual([])
})
it('one that does is found, however it is written', () => {
  const page = `<template><div><p v-if="a">Remove<span class="hidden"> {{ name }}</span></p>
<p>Remove<span class="hidden">{{ \` \${name}\` }}</span> or keep <span class="hidden">it</span></p>
<p>{{ name }}<span class="small hidden">pinned</span></p>
<p><b>Name</b>
<span class="hidden">pinned</span></p>
<p><b aria-hidden="true">+</b><span class="hidden">added</span></p>
<p><span class="hidden">Colour of {{ name }}</span>{{ colour }}</p>
<p>Copy<span class="hidden">: {{ name }}</span><span class="hidden">{{ one ? ', of one' : \` of \${many}\` }}</span></p>
<p>Delete…<span class="hidden"> {{ name }}</span> <span class="hidden" role="status">{{ said }}</span></p>
<p><span class="hidden">{{ mine ? 'Personal' : '' }}</span><b v-if="one">one</b></p>
<p>{{ name }}<b v-if="one">, one</b><span class="hidden">read-only</span></p>
<p><b v-if="one">one</b><span v-else class="hidden">none</span> <RouterLink>x</RouterLink><span class="hidden">y</span></p></div></template>`
  expect(joinedIn(page)).toEqual([1, 3, 5, 7, 9, 10, 11])
})
