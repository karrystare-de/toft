// The notice of the last change, and its Undo, can be read and pressed whatever is open over the
// page: a browser lets nothing be pressed that is outside the dialog on top.
import { afterEach, expect, it } from 'vitest'
import { createApp, h, ref } from 'vue'
import { Failure } from '../src/api'
import ConfirmBox from '../src/components/ConfirmBox.vue'
import FormBox from '../src/components/FormBox.vue'
import { changed, nextAct, tell, tellFailure } from '../src/notices'
import { inPage } from '../src/undos'
import { close, open, settled } from './page'

const over = ref<string[]>([])
let boxes: ReturnType<typeof createApp> | undefined
/** What is open over the page, the last one on top. */
async function shows(...names: string[]) {
  over.value = names
  if (!boxes) {
    boxes = createApp({ render: () => over.value.map((name) => (name === 'confirm'
      ? h(ConfirmBox, { key: name, title: name, keep: 'Keep', does: 'Do it', over: true })
      : h(FormBox, { key: name, title: name }, () => [h('input')]))) })
    boxes.mount(document.body.appendChild(document.createElement('div')))
  }
  await settled()
}
afterEach(() => {
  boxes?.unmount()
  boxes = undefined
  close()
})

const place = () => document.querySelector('.notice')?.closest('dialog')?.getAttribute('aria-label') ?? 'the page'

it('the notice is in what is open over the page, and in the page again after it', async () => {
  await open('/l/acme/runs', {})
  changed('Renamed a to b', inPage('acme', 'something in the page was changed', async () => {}))
  await settled()
  expect(place()).toBe('the page')
  for (const names of [['form'], ['form', 'confirm'], ['form'], ['other form'], []]) {
    await shows(...names)
    expect(place()).toBe(names.at(-1) ?? 'the page')
    expect(document.querySelectorAll('.notice')).toHaveLength(1)
  }
})
it('it is in the search over the page too', async () => {
  const page = await open('/l/acme/runs', {})
  tell('Copied')
  await page.press('Ctrl+K')
  expect(document.querySelector('.notice')?.closest('dialog')).toBe(page.the('dialog', ''))
  await page.press('Escape')
  expect(place()).toBe('the page')
})
it('what is open over the page hides what was changed: nothing goes back there without a notice', async () => {
  const page = await open('/l/acme/runs', {})
  await shows('confirm')
  for (const keys of ['Ctrl+Z', 'Alt+Z']) await page.press(keys)
  expect([page.of('/changes'), document.querySelector('.notice')]).toEqual([[], null])
  await shows()
  await page.press('Ctrl+Z')
  expect(page.of('/changes')).toHaveLength(1)
})
it.each([[[]], [['form']], [['confirm']], [['form', 'confirm']]])('its keys and its buttons do what they say with %j open', async (names) => {
  const page = await open('/l/acme/runs', {})
  const done: string[] = []
  await shows(...names)
  for (const how of ['key', 'press']) {
    const does = async (keys: string, label: string) => (how === 'key' ? page.press(keys) : page.click(page.button(label)))
    changed('Renamed a to b', inPage('acme', 'something in the page was changed', async () => { done.push(`undone by ${how}`) }))
    await settled()
    await does('Alt+Z', 'Undo')
    expect(page.text).toContain('Undone: Renamed a to b')
    tellFailure(new Failure({ code: 'X', message: 'It failed.' }), nextAct('Open it', () => { done.push(`opened by ${how}`) }))
    await settled()
    await does('Alt+D', 'Open it')
    tell('Copied')
    await settled()
    await does('Alt+H', 'Hide')
    expect(document.querySelector('.notice')).toBeNull()
  }
  expect(done).toEqual(['undone by key', 'opened by key', 'undone by press', 'opened by press'])
  expect(over.value).toEqual(names)
})
