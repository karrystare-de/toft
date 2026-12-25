// An error's words: what stands in backticks is drawn as code, and all of it stays text.
import { createApp } from 'vue'
import { afterEach, expect, it } from 'vitest'
import ErrorBox from '../src/components/ErrorBox.vue'
import SaidWords from '../src/components/SaidWords.vue'
import { tell, tellFailure } from '../src/notices'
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
  tellFailure({ code: 'X', message: 'no `a`', hint: 'pass `b`' })
  await settled()
  expect(codes(page.the('.notice', ''))).toEqual(['`a`', '`b`'])
  tell('Done', { warnings: [{ code: 'W', message: 'but `c`', hint: 'try `d`' }] })
  await settled()
  expect(codes(page.the('.notice', ''))).toEqual(['`c`', '`d`'])
})
