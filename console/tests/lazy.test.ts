// A page that is loaded when it is first opened: what stands there until it is, and when it can't be.
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { type App, type Component, createApp, type FunctionalComponent, h, nextTick } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { lazily } from '../src/lazy'
import { failing } from '../src/poll'

const apps: App[] = []
const leave = () => { for (const app of apps.splice(0)) app.unmount() }
beforeEach(() => { vi.useFakeTimers() })
afterEach(() => { leave(); vi.useRealTimers() })
const passes = async (ms: number) => { await vi.advanceTimersByTimeAsync(ms); await nextTick() }
/** What stands in the place of `page` from now on. */
function visit(page: Component): () => string | null {
  const box = document.createElement('div')
  const app = createApp(page, { of: 'nightly' })
  app.mount(box)
  apps.push(app)
  return () => box.textContent
}
const Page: FunctionalComponent<{ of: string }> = ({ of }) => h('p', `the page of ${of}`)
Page.props = ['of']
const lost = () => Promise.reject(new TypeError('Failed to fetch'))
const said = () => [...failing.values()].map(({ failure: { code, message, hint } }) => `${code} ${message}. ${hint ?? ''}`)
const again = async () => { for (const { now } of [...failing.values()]) await now?.(); await nextTick() } // as the shell's Try again does

it('says that it is on its way only when that takes a moment, and then is the page, with its props', async () => {
  let done: (page: Component) => void = () => undefined
  const shows = visit(lazily(() => new Promise((ok) => { done = ok })))
  expect(shows()).toBe('')
  await passes(300)
  expect(shows()).toBe('Opening the page…')
  done(Page)
  await passes(0)
  expect(shows()).toBe('the page of nightly')
})
it('is loaded once, and there at once from then on', async () => {
  const load = vi.fn(() => Promise.resolve<Component>(Page))
  const page = lazily(load)
  const first = visit(page)
  await passes(0)
  expect(first()).toBe('the page of nightly')
  expect(visit(page)()).toBe('the page of nightly')
  expect(load).toHaveBeenCalledTimes(1)
})
it('that can’t be loaded is among what the shell says it could not have, and is there once that is asked again', async () => {
  const load = vi.fn<() => Promise<Component>>(lost)
  const shows = visit(lazily(load))
  await passes(300)
  expect(said()).toEqual([expect.stringMatching(/^PAGE_NOT_LOADED the page could not be loaded\. Try again\. .*toft console/)])
  expect(shows()).toBe('Not loaded: the page. Why stands above.')
  await again()
  expect([load.mock.calls.length, said().length]).toEqual([2, 1])
  load.mockResolvedValue(Page)
  await again()
  expect([shows(), said()]).toEqual(['the page of nightly', []])
})
it('is tried again by the next visit, and asked for no more by one that was left', async () => {
  const load = vi.fn<() => Promise<Component>>(lost)
  const page = lazily(load)
  visit(page)
  await passes(300)
  leave()
  expect(said()).toEqual([])
  visit(page)
  leave() // before it is known
  await passes(300)
  expect(said()).toEqual([])
  load.mockResolvedValue(Page)
  const shows = visit(page)
  await passes(0)
  expect(shows()).toBe('the page of nightly')
})
it('may be a part of a page, which it names', async () => {
  const shows = visit(lazily(lost, 'the design space'))
  await passes(300)
  expect(said()[0]).toContain('the design space could not be loaded')
  expect(shows()).toBe('Not loaded: the design space. Why stands above.')
})
it('is a page to the router, not a function that loads one', async () => {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component: lazily(() => Promise.resolve<Component>(Page)) }] })
  const warned = vi.spyOn(console, 'warn')
  await router.push('/')
  expect(warned).not.toHaveBeenCalled()
})
