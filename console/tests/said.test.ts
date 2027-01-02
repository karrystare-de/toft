// An error's words: what stands in backticks is drawn as code, and all of it stays text.
import { NodeTypes, parse, type TemplateChildNode } from '@vue/compiler-dom'
import { createApp } from 'vue'
import { afterEach, expect, it } from 'vitest'
import { Failure } from '../src/api'
import ErrorBox from '../src/components/ErrorBox.vue'
import SaidWords from '../src/components/SaidWords.vue'
import { NAMES_NOTHING, tell, tellFailure } from '../src/notices'
import { close, open, settled } from './page'

afterEach(close)
function drawn(part: typeof SaidWords | typeof ErrorBox, props: object): HTMLElement {
  const at = document.createElement('div')
  createApp(part, props as never).mount(at)
  return at
}
const codes = (at: Element | undefined) => [...(at?.querySelectorAll('code.said') ?? [])].map((code) => code.textContent)

it.each([
  ['no profile `dwh_prod` in `acme`', ['`dwh_prod`', '`acme`']],
  ['nothing to mark', []],
  ['one ` alone, and `` none', []],
  ['`a\nb` is no word of one line', []],
  ['`<img src=x onerror=alert(1)>` is text', ['`<img src=x onerror=alert(1)>`']],
])('draws the words between two backticks as code: %s', (text, code) => {
  const at = drawn(SaidWords, { text })
  expect(codes(at)).toEqual(code)
  expect(at.textContent).toBe(text) // so it is copied as it was said
  expect(at.querySelector('img')).toBeNull()
})

it('shows what a terminal would act on as what it is', () => {
  const at = drawn(SaidWords, { text: 'a \u001b[31m`red\u001b[0m`' })
  expect(at.textContent).toBe('a ^[[31m`red^[[0m`')
})

it('does so in an error, its hint, a warning and a notice', async () => {
  const box = drawn(ErrorBox, { issue: { code: 'X', message: 'no `a`', hint: 'pass `b`' } })
  expect(codes(box)).toEqual(['`a`', '`b`'])
  const page = await open('/l/acme/runs')
  tellFailure(new Failure({ code: 'X', message: 'no `a`', hint: 'pass `b`' }))
  await settled()
  expect(codes(page.the('.notice', ''))).toEqual(['`a`', '`b`'])
  tell('Done', { on: NAMES_NOTHING, warnings: [{ code: 'W', message: 'but `c`', hint: 'try `d`' }] })
  await settled()
  expect(codes(page.the('.notice', ''))).toEqual(['`c`', '`d`'])
})

/** What a template shows of a `.message` or a `.hint` with no code in it, and why. */
const PLAIN: Record<string, string> = {
  'projects/ProjectsPage.vue': 'a tooltip, which is text alone',
  'search/RunForm.vue': 'it goes on to an ErrorBox, and into its key',
  'search/SearchPage.vue': 'the hint of a screen, which is no error',
  'shell/SearchPalette.vue': 'the hint of a find, which is no error',
  'shell/NotAnswered.vue': 'the key of an ErrorBox',
  'storage/ScopeSize.vue': 'said to a screen reader alone',
}
/** Each expression of a template that is drawn or passed on, but to `SaidWords`. */
const passed = (nodes: TemplateChildNode[]): string[] => nodes.flatMap((node) => {
  if (node.type === NodeTypes.INTERPOLATION) return [node.loc.source]
  if (node.type !== NodeTypes.ELEMENT || node.tag === 'script') return []
  const given = node.props.map((prop) => (prop.type === NodeTypes.DIRECTIVE && prop.name === 'bind' ? prop.loc.source : ''))
  return [...(node.tag === 'SaidWords' ? [] : given), ...passed(node.children)]
})

it('has the words of an error drawn by SaidWords in every template, or says why not', () => {
  const sources = import.meta.glob<string>('../src/**/*.vue', { query: '?raw', import: 'default', eager: true })
  const plain = Object.entries(sources)
    .filter(([, source]) => passed(parse(source).children).some((written) => /\.(message|hint)\b/.test(written)))
    .map(([path]) => path.replace(/^\.\.\/src\/(screens\/)?/, ''))
  expect(Object.keys(sources).length).toBeGreaterThan(100)
  expect(plain.sort()).toEqual(Object.keys(PLAIN).sort())
})
