// The half second before a box takes a yes, by its key and by a click: the second of two quick
// presses was made before anybody read what the box says.
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { createApp, h, reactive, type VNode } from 'vue'
import ConfirmBox from '../src/components/ConfirmBox.vue'
import FormBox from '../src/components/FormBox.vue'
import KeyButton from '../src/components/KeyButton.vue'
import { MOMENT } from '../src/moment'
import { later } from './page'

let app: ReturnType<typeof createApp> | undefined
beforeEach(() => { vi.useFakeTimers() })
afterEach(() => {
  app?.unmount()
  app = undefined
  document.body.replaceChildren()
  vi.useRealTimers()
})
async function show(box: () => VNode): Promise<void> {
  app = createApp({ render: box })
  app.mount(document.body.appendChild(document.createElement('div')))
  await later(0)
}
const button = (words: string) => [...document.querySelectorAll('button')].find((one) => one.textContent?.startsWith(words)) as HTMLElement
/** How often `yes` was said to by a click on `words`, just before the moment is over and just after. */
async function clicks(yes: ReturnType<typeof vi.fn>, words: string): Promise<number[]> {
  yes.mockClear()
  button(words).click()
  await later(MOMENT - 1)
  button(words).click()
  const before = yes.mock.calls.length
  await later(1)
  button(words).click()
  return [before, yes.mock.calls.length]
}

it.each([true, false])('a question takes no click for a moment, and none again when it asks something else (over the page: %s)', async (over) => {
  const [yes, keep] = [vi.fn(), vi.fn()]
  const says = reactive({ title: 'Stop it?', does: 'Stop' })
  await show(() => h(ConfirmBox, { ...says, over, keep: 'Keep', onAct: yes, onKeep: keep }))
  button('Keep').click()
  expect(keep).toHaveBeenCalledTimes(1) // a no counts at once
  expect(await clicks(yes, 'Stop')).toEqual([0, 1])
  says.title = 'It is production: stop it?'
  await later(0)
  expect(await clicks(yes, 'Stop')).toEqual([0, 1])
  says.does = 'Stop it for good'
  await later(0)
  expect(await clicks(yes, 'Stop')).toEqual([0, 1])
})
it('a form that opens filled in takes no yes for a moment, and from when its button could be pressed', async () => {
  const yes = vi.fn()
  const now = reactive({ why: 'It is being looked up' as string | null })
  await show(() => h(FormBox, { title: 'Add' }, () => [h('input'), h(KeyButton, { act: 'doIt', unavailable: now.why, onPress: yes }, () => 'Add')]))
  await later(5 * MOMENT)
  now.why = null
  await later(0)
  expect(await clicks(yes, 'Add')).toEqual([0, 1])
})
it('a form that something was typed in takes it at once, but not the yes to what it asks then', async () => {
  const [add, replace] = [vi.fn(), vi.fn()]
  const now = reactive({ asks: false })
  await show(() => h(FormBox, { title: 'Save' }, () => [
    h('input'), h(KeyButton, { act: 'doIt', onPress: add }, () => 'Save'), now.asks && h(KeyButton, { act: 'yes', onPress: replace }, () => 'Replace it'),
  ]))
  document.querySelector('input')?.dispatchEvent(new Event('input', { bubbles: true }))
  button('Save').click()
  expect(add).toHaveBeenCalledTimes(1)
  now.asks = true
  await later(0)
  expect(await clicks(replace, 'Replace')).toEqual([0, 1])
})
