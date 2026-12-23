// What is typed in a field is nobody's but the level's: a value of a bind, a name, a search. Edge
// writes it to its profile on the disk, in two places, unless the field says two things:
//
// - to `Web Data`, to offer it again, also with `autocomplete=off`. A text that is typed for once
//   (`one-time-code`) it leaves alone;
// - to its session files, as each page is left, to fill the field again after Back or a restart.
//   That it doesn't do for a field of a form with `autocomplete=off`: `nowhere`, in App.vue. A
//   password is never in these.
import type { ElementNode, TemplateChildNode } from '@vue/compiler-core'
import { afterEach, expect, it } from 'vitest'
import { parse } from 'vue/compiler-sfc'
import { close, open } from './page'

const FILES = import.meta.glob<string>('../src/**/*.vue', { query: '?raw', import: 'default', eager: true })
const NO_TEXT = ['checkbox', 'radio']

/** The fields of a template that take a text and may be kept: the line of each. */
function keptOf(source: string): number[] {
  const found: number[] = []
  const said = (node: ElementNode, name: string) => node.props.flatMap((prop) => (prop.type === 6 && prop.name === name ? [prop.value?.content] : []))[0]
  const look = (nodes: readonly TemplateChildNode[]) => {
    for (const node of nodes) {
      if (node.type !== 1) continue
      const type = said(node, 'type') ?? ''
      const [once, form] = [said(node, 'autocomplete'), said(node, 'form')]
      const safe = type === 'password' ? once === 'new-password' : once === 'one-time-code' && form === 'nowhere'
      if ((node.tag === 'textarea' || (node.tag === 'input' && !NO_TEXT.includes(type))) && !safe) found.push(node.loc.start.line)
      look(node.children)
    }
  }
  look(parse(source).descriptor.template?.ast?.children ?? [])
  return found
}
afterEach(close)

it('no field of the console lets the browser keep what is typed in it', () => {
  expect(Object.keys(FILES).length).toBeGreaterThan(80)
  expect(Object.entries(FILES).flatMap(([file, source]) => keptOf(source).map((line) => `${file}:${line}`))).toEqual([])
})
it('a field that does not say so is found, however deep it is', () => {
  const page = `<script setup lang="ts">const a = 1</script>
<template><div><p v-if="a">
<input type="search" form="nowhere">
<textarea form="nowhere" autocomplete="off" />
<input type="radio"><input v-for="b in 2" :type="b ? 'date' : 'text'">
<input type="text" autocomplete="one-time-code"><input type="password">
<textarea form="nowhere" autocomplete="one-time-code" /><input type="password" autocomplete="new-password"></p></div></template>`
  expect(keptOf(page)).toEqual([3, 4, 5, 6, 6])
})
it('the form they are of keeps nothing, and sends nothing when Enter is pressed in one', async () => {
  await open('/l/acme/queries', {})
  const form = document.querySelector<HTMLFormElement>('form#nowhere')
  expect(form?.getAttribute('autocomplete')).toBe('off')
  expect(form?.dispatchEvent(new Event('submit', { cancelable: true }))).toBe(false)
})
