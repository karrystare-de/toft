// A page that is loaded when it is first shown.
import { createApp, type FunctionalComponent, h } from 'vue'
import { expect, it } from 'vitest'
import { failureOf } from '../src/api'
import { lazily } from '../src/lazily'

const Page: FunctionalComponent<{ name: string }> = ({ name }) => h('p', `Hello ${name}`)
Page.props = ['name']
async function shown(page: ReturnType<typeof lazily>): Promise<[string, unknown]> {
  const place = document.createElement('div')
  const app = createApp(page, { name: 'Ana' })
  let threw: unknown = null
  app.config.errorHandler = (error) => { threw = error }
  app.config.warnHandler = () => undefined
  app.mount(place)
  await new Promise((over) => { window.setTimeout(over, 10) })
  const text = place.textContent ?? ''
  app.unmount()
  return [text, threw]
}

it('shows with what it was given', async () => {
  expect(await shown(lazily(() => Promise.resolve({ Page }), 'Page'))).toEqual(['Hello Ana', null])
})
it('that can’t be had says what to do, and not what the browser said', async () => {
  const [text, threw] = await shown(lazily(() => Promise.reject<{ Page: typeof Page }>(new TypeError('Failed to fetch dynamically imported module')), 'Page'))
  expect(text).toBe('')
  expect(failureOf(threw)).toMatchObject({ code: 'PAGE_NOT_LOADED', message: expect.not.stringContaining('dynamically'), hint: expect.stringContaining('Reload the page') })
})
