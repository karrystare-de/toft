// A page that is loaded when it is first opened: what stands there until it is, and when it can't be.
import { afterEach, expect, it, vi } from 'vitest'
import { type App, type Component, createApp, type FunctionalComponent, h } from 'vue'
import { lazily } from '../src/lazy'

let app: App | undefined
afterEach(() => { app?.unmount(); vi.useRealTimers() })
/** What stands in the place of a page that `load` gives, by now. */
function place(load: () => Promise<Component>): () => string | null {
  vi.useFakeTimers()
  const box = document.createElement('div')
  app = createApp(lazily(load), { name: 'nightly' })
  app.mount(box)
  return () => box.textContent
}
const Page: FunctionalComponent<{ name: string }> = ({ name }) => h('p', `the page of ${name}`)
Page.props = ['name']

it('says that it is on its way only when that takes a moment, and then is the page, with its props', async () => {
  let done: (page: Component) => void = () => undefined
  const shows = place(() => new Promise((ok) => { done = ok }))
  expect(shows()).toBe('')
  await vi.advanceTimersByTimeAsync(300)
  expect(shows()).toBe('Opening the page…')
  done(Page)
  await vi.advanceTimersByTimeAsync(0)
  expect(shows()).toBe('the page of nightly')
})
it('that can’t be loaded says so, and what to do', async () => {
  const shows = place(() => Promise.reject(new TypeError('Failed to fetch')))
  await vi.advanceTimersByTimeAsync(300)
  expect(shows()).toContain('PAGE_NOT_LOADED')
  expect(shows()).toContain('Reload the page.')
})
it('is a component to the router, not a function that loads one', () => {
  expect(lazily(() => Promise.resolve(Page))).toHaveProperty('displayName')
})
