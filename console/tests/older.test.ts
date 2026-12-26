// A page that was open while toft was updated: it says so before what it asks for fails, keeps its
// texts, and says which of them are nowhere else.
import { afterEach, expect, it, vi } from 'vitest'
import type { Component } from 'vue'
import { createApp, effectScope, nextTick, ref } from 'vue'
import { isOlder } from '../src/api'
import { lazily } from '../src/lazy'
import { notice } from '../src/notices'
import { failing } from '../src/poll'
import { askBeforeLosing } from '../src/unsaved'
import { taskOf } from './answers'
import { close, later, open, refused, START } from './page'

afterEach(close)
const task = { ...taskOf('waiting'), title: 'Call the bank', description: 'Ask Ana.' }
const AT = `/api/levels/acme/tasks/${task.id}`
const NEWER = { ...START, built: 'another' }
const nothing = () => refused(404, 'NOT_FOUND', 'the console has nothing at this address', 'Go to /')
const show = () => open(`/l/acme/tasks/${task.id}`, { [AT]: task, '/api/start': START })
const told = () => [...failing.values()].map(({ failure }) => `${failure.message}. ${failure.hint ?? ''}`)

it('says so within half a minute, and that every draft is kept', async () => {
  const page = await show()
  await page.press('Alt+E')
  await page.fill('Description', 'Ask Ana twice')
  await later(2000)
  page.answers['/api/start'] = NEWER
  await later(30_000)
  expect(page.the('.note[role=alert]', 'toft was updated').textContent).toContain('reload this page (F5). Every draft is kept')
  page.answers['/api/start'] = START // the one before is back
  await later(30_000)
  expect(page.text).not.toContain('toft was updated')
})
it('asks which toft it is as soon as one has no such address, and has the text copied that it does not take', async () => {
  const copied: string[] = []
  vi.stubGlobal('navigator', { clipboard: { writeText: (text: string) => { copied.push(text); return Promise.resolve() } } })
  const page = await show()
  await page.press('Alt+E')
  page.answers['/api/start'] = NEWER
  page.drafts.fail = 'NOT_FOUND'
  await page.fill('Description', 'Ask Ana twice')
  await later(2100)
  expect(page.the('.note[role=alert]', 'toft was updated').textContent).toContain('but copy first what you typed that is not kept')
  expect(page.the('.unkept', '').textContent).toContain('it asks for what is not there any more')
  expect(page.the('.unkept', '').textContent).toContain('What you typed is on this page only: copy it before you reload the page.')
  expect(page.text).not.toContain('Go to /')
  await page.click(page.button('Copy it'))
  expect([copied, notice.value?.text]).toEqual([['Ask Ana twice'], 'Copied what you typed for the description of Call the bank.'])
  page.drafts.fail = null
})
it('keeps the words of a console that is the one it began with', async () => {
  const page = await open(`/l/acme/tasks/${task.id}`, { [AT]: nothing(), '/api/start': START })
  expect(page.text).toContain('the console has nothing at this address')
  expect(isOlder.value).toBe(false)
})
it('counts what the browser would ask about before a reload, as what is typed for a profile', async () => {
  const [typed, scope] = [ref(true), effectScope()]
  const page = await show()
  scope.run(() => { askBeforeLosing(() => typed.value) })
  typed.value = false
  page.answers['/api/start'] = NEWER
  await later(30_000)
  expect(page.text).toContain('Every draft is kept; a form that has none starts anew.')
  typed.value = true
  await nextTick()
  expect(page.text).toContain('but copy first what you typed that is not kept')
  scope.stop() // the form is gone, and its text with it
  await nextTick()
  expect(page.text).toContain('Every draft is kept')
})
it('that can’t load one of its parts says why, and never that a text is lost', async () => {
  const page = await show()
  const visit = async () => {
    failing.clear()
    const app = createApp(lazily(() => Promise.reject<Component>(new TypeError('Failed to fetch')), 'the design space'))
    app.mount(document.createElement('div'))
    await later(300)
    const said = told()
    app.unmount()
    return said
  }
  const [before = ''] = await visit()
  expect(before).toMatch(/^the design space could not be loaded\. Try again\./)
  page.answers['/api/start'] = NEWER
  const [after = ''] = await visit()
  expect(after).toMatch(/^the design space could not be loaded: toft was updated, and this page is of the one before\. Reload the page\./)
  expect(`${before}${after}`).not.toMatch(/lost|page that opens/)
})
