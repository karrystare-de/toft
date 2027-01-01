// What is typed in a field is nobody's but the level's: a value of a bind, a name, a search. Edge
// writes it to its profile on the disk, in two places, unless the field says two things:
//
// - to `Web Data`, to offer it again, also with `autocomplete=off`. A text that is typed for once
//   (`one-time-code`) it leaves alone;
// - to its session files, as each page is left, to fill the field again after Back or a restart.
//   That it doesn't do for a field of a form with `autocomplete=off`: `nowhere`, in App.vue. A
//   password is never in these.
//
// And Edge as it comes asks Microsoft while one types, in any field where its spell help is on. The page
// says at its root that it is off, which holds for all that is in it, a shadow tree too; the editor of a
// document alone says otherwise.
import type { ElementNode, TemplateChildNode } from '@vue/compiler-core'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { parse } from 'vue/compiler-sfc'
import root from '../index.html?raw'
import { addresses } from './addresses'
import { close, open, settled } from './page'

const FILES = import.meta.glob<string>('../src/**/*.vue', { query: '?raw', import: 'default', eager: true })
const SCRIPTS = import.meta.glob<string>('../src/**/*.ts', { query: '?raw', import: 'default', eager: true })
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

describe('the browser’s spell help', () => {
  /** Where a source says anything of it but that it is off: the line of each. */
  const saysMore = (source: string) => [...source.matchAll(/spell-?check(?!="false"|: 'false')/gi)].map(({ index }) => source.slice(0, index).split('\n').length)
  const placesIn = (files: Record<string, string>) => Object.entries(files).flatMap(([file, source]) => saysMore(source).map((line) => `${file}:${line} ${source.split('\n')[line - 1]?.trim()}`))

  it('is off for the whole page, and no file but the editor’s says otherwise', () => {
    expect(new DOMParser().parseFromString(root, 'text/html').documentElement.getAttribute('spellcheck')).toBe('false')
    expect(Object.keys(SCRIPTS).length).toBeGreaterThan(200)
    const [its, ...others] = placesIn({ ...FILES, ...SCRIPTS })
    expect(its).toMatch(/^\.\.\/src\/editor\/editor\.ts:\d+ /)
    expect(others).toEqual([])
  })
  it('is asked for by the editor of documents, designs and the daily log alone', () => {
    expect(Object.entries({ ...FILES, ...SCRIPTS }).flatMap(([file, source]) => (/\bspells:/.test(source) ? [file] : []))).toEqual(['../src/screens/documents/EditorBox.vue'])
  })
  it('a place that says otherwise is found, in a template and in a script', () => {
    expect(saysMore(`<input spellcheck="false">
<input spellcheck><textarea spellcheck="true" /><p contenteditable :spellcheck="isText">
field.spellcheck = true
const no = { spellcheck: 'false' }
const attributes = { spellcheck: 'true' }
field.setAttribute('spellcheck', '')`)).toEqual([2, 2, 2, 3, 5, 6])
  })
  it.each([
    ['documents/:id', 'true'], ['design/:id', 'true'], ['daily', 'true'],
    ['templates/:name', 'false'], ['projects/:name', 'false'], ['queries/:name', 'false'], ['scratch', 'false'],
  ])('in the text of %s is it on: %s', async (path, want) => {
    const { address, answers, typed } = addresses.find((one) => one.path === path) ?? {}
    const page = await open(address ?? '', answers, typed)
    const texts = () => page.all('*').flatMap((one) => one.shadowRoot?.querySelector('.cm-content') ?? [])
    await vi.waitFor(async () => { await settled(); expect(texts()).not.toEqual([]) }, { timeout: 5000 })
    expect(texts().map((one) => one.getAttribute('spellcheck'))).toEqual([want])
  })
})
