// Where the focus is after what had it is gone: a keyboard goes on from there.
import { afterEach, expect, it, vi } from 'vitest'
import { createApp, h, nextTick, ref } from 'vue'
import ConfirmBox from '../src/components/ConfirmBox.vue'
import FormBox from '../src/components/FormBox.vue'
import KeyButton from '../src/components/KeyButton.vue'
import { followLost, isNobodys } from '../src/focus'
import { artifactOf, REAL } from './answers'
import { type Answers, close, focused, open } from './page'

afterEach(close)
const LEVEL = '/api/levels/acme'
const { artifact } = artifactOf('linked')
const AT = `${LEVEL}/artifacts/${artifact.id}`
const RUN = REAL.changed.runs_made?.[0]?.run_id ?? ''
const ANSWERS: Answers = {
  [`${LEVEL}/artifacts`]: REAL.artifacts, [`${LEVEL}/artifacts/counts`]: REAL.artifact_counts, [`${LEVEL}/artifacts/words`]: REAL.words,
  [`${LEVEL}/views`]: REAL.views, [AT]: artifactOf('linked'), [`${AT}/runs`]: REAL.touched, [`POST ${AT}/visit`]: {},
  [`POST ${AT}/status`]: REAL.changed, [`POST ${LEVEL}/changes/${RUN}/undo`]: {},
}
type Page = Awaited<ReturnType<typeof open>>
const follow = async (page: Page, link: HTMLElement) => {
  link.focus()
  await page.click(link)
}

it('is at the start of a page that a link opened, and back on that link after Back', async () => {
  const page = await open('/l/acme/artifacts', ANSWERS)
  const link = () => page.the('.artifacts tbody [data-row] a', 'sales')
  await follow(page, link())
  expect(page.the('main h1', '').textContent).toBe('sales')
  expect(document.activeElement?.id).toBe('main')
  await page.press('Alt+ArrowLeft')
  expect(document.activeElement).toBe(link())
})

it('stays where it is when the reader left by the levels or the screens beside the page', async () => {
  const page = await open('/l/acme/artifacts', ANSWERS)
  await follow(page, page.the('nav a', 'Runs and jobs'))
  expect(document.activeElement?.textContent).toContain('Runs and jobs')
})

it('is not taken by the first page: the browser puts it where it was', async () => {
  await open('/l/acme/artifacts', ANSWERS)
  expect(document.activeElement).toBe(document.body)
})

it('is back where it was before the notice, once its Undo or its Hide was pressed', async () => {
  for (const name of ['Undo', 'Hide']) {
    const page = await open(`/l/acme/artifacts/${artifact.id}`, ANSWERS)
    const archive = page.button('Archive')
    archive.focus()
    await page.click(archive)
    const button = page.button(name)
    button.focus()
    await page.click(button)
    expect(focused()).toContain('Archive')
    close()
  }
})

it('goes to the page after a notice when what had it before is gone', async () => {
  const page = await open(`/l/acme/artifacts/${artifact.id}`, ANSWERS)
  await page.press('Delete')
  const undo = page.button('Undo')
  undo.focus()
  await page.click(undo)
  expect(document.activeElement?.id).toBe('main')
})

it.each([['Ctrl+K', 'dialog.palette', 'main'], ['F1', 'dialog.key-sheet', 'main'], ['Ctrl+Shift+Space', 'dialog.form-box', '']])('goes to the page, or to the button of %s, as what that opened with nothing focused is closed', async (keys, box, has) => {
  const page = await open('/l/acme/artifacts', ANSWERS)
  expect(document.activeElement).toBe(document.body)
  await page.press(keys)
  expect(page.the(box, '').contains(document.activeElement)).toBe(true)
  await page.press('Escape')
  expect(page.all('dialog')).toEqual([])
  expect(document.activeElement?.id).toBe(has)
  if (!has) expect(focused()).toContain('Capture')
})

it('goes to the page as a box closes and what opened it is gone, unless the list that it was in knows better', async () => {
  const [shown, by, next] = [ref(false), ref<'here' | 'gone'>('here'), ref(false)]
  const host = document.body.appendChild(document.createElement('div'))
  const app = createApp({
    setup: () => {
      followLost(by, () => (next.value ? document.getElementById('next') : null))
      return () => h('main', { id: 'main', tabindex: -1 }, [
        by.value === 'gone' ? null : h('button', { key: 'by', id: 'by' }, 'Open'), h('button', { key: 'next', id: 'next' }, 'The next one'),
        shown.value ? h(FormBox, { title: 'A box' }, () => h('input')) : null,
      ])
    },
  })
  app.mount(host)
  for (const [then, has, knows] of [['here', 'by', false], ['gone', 'main', false], ['gone', 'next', true]] as const) {
    ;[by.value, next.value] = ['here', knows]
    await nextTick()
    document.getElementById('by')?.focus()
    shown.value = true
    await nextTick()
    ;[shown.value, by.value] = [false, then]
    for (let i = 0; i < 6; i += 1) await nextTick()
    expect(document.activeElement?.id, then).toBe(has)
    expect(isNobodys(), has).toBe(has === 'main') // a list that comes back later may still take it from the page
  }
  app.unmount()
  host.remove()
})

it.each([[true, 0], [false, 1]])('is shown where it is back, after a question that the page scrolled to, and moves nothing after one over the page (over: %s)', async (over, times) => {
  const host = document.body.appendChild(document.createElement('div'))
  const shown = ref(false)
  const app = createApp(() => [h('button', { id: 'by' }, 'Go'), shown.value ? h(ConfirmBox, { title: 'Go?', keep: 'No', does: 'Yes', over }) : null])
  app.mount(host)
  const by = document.getElementById('by') as HTMLElement
  const into = vi.fn()
  by.scrollIntoView = into
  by.focus()
  const focus = vi.spyOn(by, 'focus')
  shown.value = true
  await nextTick()
  shown.value = false
  for (let i = 0; i < 6; i += 1) await nextTick()
  expect(document.activeElement).toBe(by)
  expect([focus.mock.calls, into.mock.calls]).toEqual([[[{ preventScroll: true }]], Array.from({ length: times }, () => [{ block: 'nearest' }])])
  app.unmount()
  host.remove()
})

it('is in the first field of a box whose Try again was pressed, where nothing stood before that button', async () => {
  const [isAway, host] = [ref(true), document.body.appendChild(document.createElement('div'))]
  const again = () => h(KeyButton, { act: 'tryAgain', onPress: () => { isAway.value = false } }, () => 'Try again')
  const app = createApp(() => h('dialog', { open: true, tabindex: -1 }, isAway.value ? [again()] : [h('button', 'Look at it'), h('input')]))
  app.mount(host)
  const button = host.querySelector('button')
  button?.focus()
  button?.click()
  for (let i = 0; i < 6; i += 1) await nextTick()
  expect(document.activeElement).toBe(host.querySelector('input'))
  app.unmount()
  host.remove()
})

it('stays where it is when a key takes the change back', async () => {
  const page = await open(`/l/acme/artifacts/${artifact.id}`, ANSWERS)
  await page.press('Delete')
  page.button('Copy link').focus()
  await page.press('Alt+Z')
  expect(focused()).toContain('Copy link')
})
