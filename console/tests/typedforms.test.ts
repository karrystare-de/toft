// What is typed in a small form (`forms.ts`): there again for who comes back, until it is sent or thrown
// away; and the next one, begun while the last is on its way.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, defineComponent, h, nextTick, ref } from 'vue'
import { Failure } from '../src/api'
import FormBox from '../src/components/FormBox.vue'
import KeptHere from '../src/components/KeptHere.vue'
import KeyButton from '../src/components/KeyButton.vue'
import { type Came, forgetForms, useDrafted, useForm } from '../src/forms'
import { hide, notice } from '../src/notices'
import { useLeft } from '../src/screens/search/left'
import { unsavedNow } from '../src/unsaved'
import { later } from './page'

type Answer = (came: Came) => void
let app: ReturnType<typeof createApp> | undefined
const sent: { title: string; said: Answer }[] = []
const there = ref('Plan') // what the thing says that the form changes
const of = ref('one')
const level = ref('acme')
const typesOn = ref(false) // it changes the text of one thing
const Form = defineComponent({
  props: { open: Boolean },
  emits: ['close'],
  setup(_, { emit }) {
    const form = useForm({
      level: level.value, form: 'a.form', of: of.value, typesOn: typesOn.value, name: 'a new thing', hidden: ['secret'],
      begins: () => ({ title: there.value, about: '', secret: '' }), close: () => { emit('close') },
    })
    const { now } = form
    const press = () => void form.send(() => new Promise<Came>((said) => { sent.push({ title: now.title, said }) }), { what: `“${now.title}”`, done: 'made' })
    const field = (name: 'title' | 'about' | 'secret') => h('input', { 'aria-label': name, value: now[name], onInput: (event: Event) => { now[name] = (event.target as HTMLInputElement).value } })
    return () => h(FormBox, { title: 'A form', onCancel: () => { emit('close') } }, () => [
      h(KeptHere, { form }), field('title'), field('about'), field('secret'), form.refused && h('p', { class: 'refused' }, form.refused.message),
      h(KeyButton, { act: 'cancel', onPress: () => { emit('close') } }, () => 'Cancel'),
      h(KeyButton, { act: 'doIt', unavailable: form.going ? 'It is on its way' : null, onPress: press }, () => 'Make it'),
    ])
  },
})
const Page = defineComponent({
  setup() {
    const isOpen = ref(false)
    return () => [h('input', { 'aria-label': 'beneath' }), h(KeyButton, { act: 'add', onPress: () => { isOpen.value = true } }, () => 'New'), isOpen.value && h(Form, { key: of.value, onClose: () => { isOpen.value = false } })]
  },
})
beforeEach(() => {
  vi.useFakeTimers()
  app = createApp(Page)
  app.mount(document.body.appendChild(document.createElement('div')))
})
afterEach(() => {
  app?.unmount()
  forgetForms()
  hide()
  sent.length = 0
  there.value = 'Plan'
  of.value = 'one'
  typesOn.value = false
  level.value = 'acme'
  document.body.replaceChildren()
  vi.useRealTimers()
})
const field = (name: string) => document.querySelector(`dialog [aria-label=${name}]`) as HTMLInputElement
const box = () => document.querySelector('dialog')
const text = () => box()?.textContent ?? ''
async function press(keys: string): Promise<void> {
  const parts = keys.split('+')
  const key = parts.pop() ?? ''
  ;(document.activeElement ?? document.body).dispatchEvent(new KeyboardEvent('keydown', { key, code: /^[A-Z]$/.test(key) ? `Key${key}` : key, bubbles: true, cancelable: true, altKey: parts.includes('Alt'), ctrlKey: parts.includes('Ctrl') }))
  await later(0)
}
async function type(name: string, value: string): Promise<void> {
  field(name).focus()
  field(name).value = value
  field(name).dispatchEvent(new Event('input', { bubbles: true }))
  await nextTick()
}
/** Letters as a hand types them: each its key, and then into what has the focus, in place of what is picked. */
async function letters(words: string): Promise<void> {
  for (const letter of words) {
    await press(letter)
    const at = document.activeElement as HTMLInputElement
    if (!at.matches('input')) continue
    at.setRangeText(letter, at.selectionStart ?? 0, at.selectionEnd ?? 0, 'end')
    at.dispatchEvent(new Event('input', { bubbles: true }))
    await nextTick()
  }
}
const click = async (words: string) => {
  ([...document.querySelectorAll('button')].find((one) => one.textContent?.startsWith(words)) as HTMLElement).click()
  await later(0)
}
const values = () => [field('title').value, field('about').value]
const failure = (message: string) => new Failure({ code: 'NO', message, hint: 'Change it.' })
const begin = async () => { await press('Alt+N') }
async function make(title: string): Promise<void> {
  await type('title', title)
  await press('Ctrl+Enter')
}

describe('what is typed and not sent', () => {
  it('is there when the form is opened again for the same thing, with a word of it, and not for another', async () => {
    await begin()
    await type('title', 'Mine')
    await type('about', 'words')
    await press('Escape')
    expect([box(), notice.value?.text]).toEqual([null, 'What you typed for a new thing is kept, and not saved. Open it again to go on.'])
    of.value = 'two'
    await begin()
    expect(values()).toEqual(['Plan', ''])
    await press('Escape')
    of.value = 'one'
    level.value = 'personal'
    await begin()
    expect(values()).toEqual(['Plan', ''])
    await press('Escape')
    level.value = 'acme'
    await begin()
    expect(values()).toEqual(['Mine', 'words'])
    expect(text()).toContain('Filled in as you left it.')
  })
  it('goes with one press: in the form, and with what its notice offers', async () => {
    await begin()
    await type('title', 'Mine')
    await press('Escape')
    await begin()
    await click('Start over')
    expect([values(), document.activeElement === field('title')]).toEqual([['Plan', ''], true])
    await type('title', 'Again')
    await press('Escape')
    notice.value?.act?.run()
    await begin()
    expect(values()).toEqual(['Plan', ''])
  })
  it('is there from both when it was open twice, as beside, and a notice throws away its own alone', async () => {
    const shows = ref([true, true])
    const two = createApp({ setup: () => () => shows.value.map((is, at) => is && h(Form, { key: at })) })
    two.mount(document.body.appendChild(document.createElement('div')))
    for (const [at, title] of ['One', 'Two'].entries()) {
      const its = document.querySelectorAll<HTMLInputElement>('dialog [aria-label=title]')[at] as HTMLInputElement
      its.value = title
      its.dispatchEvent(new Event('input', { bubbles: true }))
    }
    shows.value = [false, true]
    await later(0)
    shows.value = [false, false]
    await later(0)
    notice.value?.act?.run()
    two.unmount()
    await begin()
    expect([values()[0], text().includes('Two')]).toEqual(['One', false])
  })
  it('has the browser ask before it goes, in the form and after it, and for nothing else', async () => {
    expect(unsavedNow.size).toBe(0)
    await begin()
    expect(unsavedNow.size).toBe(0)
    await type('title', 'Mine')
    expect(unsavedNow.size).toBe(1)
    await press('Escape')
    expect(unsavedNow.size).toBe(1)
    await begin()
    await type('title', 'Plan') // what it says already
    expect(unsavedNow.size).toBe(0)
    await press('Escape')
    await begin()
    expect(text()).not.toContain('as you left it')
  })
  it('does not have what was typed hidden, and says so', async () => {
    await begin()
    await type('title', 'Mine')
    await type('secret', 'hunter2')
    await press('Escape')
    await begin()
    expect([field('title').value, field('secret').value]).toEqual(['Mine', ''])
    expect(text()).toContain('Filled in as you left it, but for what is typed hidden: type that again.')
    await click('Start over')
    await type('secret', 'hunter2')
    await press('Escape')
    expect(notice.value?.text).toBe('What you typed hidden for a new thing is not kept.')
    expect(unsavedNow.size).toBe(0)
  })
  it('stands beside what the thing says by now, and what nobody typed in says that', async () => {
    await begin()
    await type('about', 'words')
    await press('Escape')
    there.value = 'Plan B'
    await begin()
    expect(values()).toEqual(['Plan B', 'words'])
    expect(text()).not.toContain('was changed since')
    await type('title', 'Mine')
    await press('Escape')
    there.value = 'Plan C'
    await begin()
    expect(values()).toEqual(['Mine', 'words'])
    expect(text()).toContain('The title was changed since you began. It says now: Plan C')
    await click('Go on with mine')
    expect([values()[0], text().includes('was changed since')]).toEqual(['Mine', false])
    there.value = 'Plan D' // under the open form
    await later(0)
    expect(text()).toContain('It says now: Plan D')
    await click('Take that')
    expect([values()[0], text().includes('was changed since')]).toEqual(['Plan D', false])
  })
})

describe('what is sent', () => {
  it('has the form go once it is done, and nothing of it is there again', async () => {
    await begin()
    await make('Mine')
    await press('Ctrl+Enter')
    expect([sent.length, !!box()]).toEqual([1, true])
    sent[0]?.said(true)
    await later(0)
    expect([box(), unsavedNow.size, notice.value]).toEqual([null, 0, null])
    await begin()
    expect(values()).toEqual(['Plan', ''])
  })
  it('stays when it is refused, with why, and the cursor where it was', async () => {
    await begin()
    await type('title', 'Mine')
    await type('about', 'words')
    await press('Ctrl+Enter')
    expect(document.activeElement).toBe(field('title')) // for the next one
    sent[0]?.said(failure('it is taken'))
    await later(0)
    expect([values(), document.querySelector('.refused')?.textContent, document.activeElement === field('about')]).toEqual([['Mine', 'words'], 'it is taken', true])
    await press('Escape')
    await begin()
    expect(document.querySelector('.refused')?.textContent).toBe('it is taken')
  })
  it('takes no cursor back when it is refused, once its reader is in another field', async () => {
    await begin()
    await type('about', 'words')
    await press('Ctrl+Enter')
    field('secret').focus()
    sent[0]?.said(failure('it is taken'))
    await later(0)
    expect(document.activeElement).toBe(field('secret'))
  })
  it('is there again when it is refused after its form was left', async () => {
    await begin()
    await make('Mine')
    await press('Escape')
    await begin()
    expect(values()).toEqual(['Plan', '']) // the next one: that is on its way
    await press('Escape')
    sent[0]?.said(failure('it is taken'))
    await later(0)
    expect(notice.value).toMatchObject({ failed: true, text: '“Mine” was not made: it is taken', hint: 'Change it. What you typed is there when you open the form again.' })
    await begin()
    expect([values()[0], document.querySelector('.refused')?.textContent]).toEqual(['Mine', 'it is taken'])
  })
})

describe('the next one, while the last is on its way', () => {
  it.each(['its key', 'a letter'])('is begun by %s, in the form, which stays for it', async (by) => {
    await begin()
    await type('about', 'words')
    await make('First')
    if (by === 'its key') await begin()
    await letters('Second')
    expect(values()).toEqual(['Second', ''])
    sent[0]?.said(true)
    await later(0)
    expect(values()).toEqual(['Second', ''])
    await press('Ctrl+Enter')
    sent[1]?.said(true)
    await later(0)
    expect([sent.map(({ title }) => title), box()]).toEqual([['First', 'Second'], null])
  })
  it('waits for the last one, so that they are done in their order', async () => {
    await begin()
    await make('First')
    await letters('S')
    await press('Ctrl+Enter')
    expect(sent.map(({ title }) => title)).toEqual(['First'])
    sent[0]?.said(true)
    await later(0)
    expect(sent.map(({ title }) => title)).toEqual(['First', 'S'])
  })
  it('is there beside the last one, when that is refused', async () => {
    await begin()
    await make('First')
    await letters('Second')
    sent[0]?.said(failure('it is taken'))
    await later(0)
    expect(values()[0]).toBe('Second')
    expect(text()).toContain('Not done, and still here: “First”. it is taken')
    await click('Put it in the form')
    expect([values()[0], text().includes('“Second”')]).toEqual(['First', true])
    await click('Put it in the form')
    await press('Ctrl+Enter')
    sent[1]?.said(true) // and the form stays for the one that is left
    await later(0)
    expect([values()[0], document.querySelector('.refused')?.textContent]).toEqual(['First', 'it is taken'])
    await click('Start over')
    await press('Escape')
    expect(unsavedNow.size).toBe(0)
  })
  it('has the refused one in its place while nothing is typed yet', async () => {
    await begin()
    await make('First')
    await begin()
    sent[0]?.said(failure('it is taken'))
    await later(0)
    expect([values()[0], document.querySelector('.refused')?.textContent]).toEqual(['First', 'it is taken'])
  })
  it('is not begun by what is typed elsewhere', async () => {
    await begin()
    await make('First')
    const beneath = document.querySelector<HTMLInputElement>('[aria-label=beneath]') as HTMLInputElement
    beneath.focus()
    await letters('S')
    expect([values()[0], beneath.value]).toEqual(['First', 'S'])
  })
  it('is begun by no key that types nothing', async () => {
    await begin()
    await make('First')
    for (const keys of ['Shift', 'ArrowLeft', 'Tab', 'Backspace', 'Ctrl+C', 'Alt+J']) {
      await press(keys)
      expect([keys, values()[0]]).toEqual([keys, 'First'])
    }
    expect(values()[0]).toBe('First')
    sent[0]?.said(true)
    await later(0)
    expect(box()).toBeNull()
  })
})

describe('a form whose draft the server keeps', () => {
  const draft = ref<{ title: string } | null>(null)
  const Drafted = defineComponent({
    emits: ['close'],
    setup(_, { emit }) {
      const form = useDrafted({ level: 'acme', form: 'a.draft', text: () => draft.value, type: (now) => { draft.value = now }, close: () => { emit('close') } })
      const press = () => void form.send(() => new Promise<Came>((said) => { sent.push({ title: draft.value?.title ?? '', said }) }), { what: 'it', done: 'made' })
      return () => h(FormBox, { title: 'A form', onCancel: () => { emit('close') } }, () => [
        h(KeptHere, { form, drafted: true }), h('input', { 'aria-label': 'title', value: draft.value?.title ?? '', onInput: (event: Event) => { draft.value = { title: (event.target as HTMLInputElement).value } } }),
        form.refused && h('p', { class: 'refused' }, form.refused.message), h(KeyButton, { act: 'doIt', onPress: press }, () => 'Make it'),
      ])
    },
  })
  const isOpen = ref(true)
  let its: ReturnType<typeof createApp> | undefined
  beforeEach(() => {
    [draft.value, isOpen.value] = [null, true]
    its = createApp({ setup: () => () => isOpen.value && h(Drafted, { onClose: () => { isOpen.value = false } }) })
    its.mount(document.body.appendChild(document.createElement('div')))
  })
  afterEach(() => { its?.unmount() })
  const title = () => field('title').value
  it('is empty for the next one, and has both when the first is refused', async () => {
    await make('First')
    await letters('Second')
    expect([draft.value, sent.length]).toEqual([{ title: 'Second' }, 1])
    sent[0]?.said(failure('it is taken'))
    await later(0)
    expect([title(), text().includes('Not done, and still here: “First”. it is taken')]).toEqual(['Second', true])
    await click('Put it in the form')
    expect([title(), document.querySelector('.refused')?.textContent, text().includes('“Second”')]).toEqual(['First', 'it is taken', true])
  })
  it('is the draft again when it is refused after its form was left', async () => {
    await make('First')
    await letters('S')
    await type('title', '')
    draft.value = null
    isOpen.value = false
    await later(0)
    sent[0]?.said(failure('it is taken'))
    await later(0)
    expect(draft.value).toEqual({ title: 'First' })
  })
})

it('what a run form was started with stays until the run ended well, and what was typed since stays after it', () => {
  let left: ReturnType<typeof useLeft> | undefined
  const one = createApp({ setup() { left = useLeft('acme', ['projects', 'new']); return () => null } })
  one.mount(document.createElement('div'))
  left?.keep({ name: 'orders' })
  const first = left?.sent()
  expect(left?.now()).toEqual({ name: 'orders' })
  left?.keep({ name: 'returns' })
  first?.()
  expect(left?.now()).toEqual({ name: 'returns' })
  left?.sent()()
  expect(left?.now()).toEqual({})
  one.unmount()
})

describe('the text of one thing, typed on while it is saved', () => {
  beforeEach(() => { typesOn.value = true })
  it('stays with what was typed since, which is sent by the next press', async () => {
    await begin()
    await make('Plan B')
    await type('title', 'Plan B, the long one')
    there.value = 'Plan B' // the page says it already
    sent[0]?.said(true)
    await later(0)
    expect([values()[0], unsavedNow.size]).toEqual(['Plan B, the long one', 1])
    expect(text()).not.toContain('was changed since')
    await press('Ctrl+Enter')
    sent[1]?.said(true)
    await later(0)
    expect([sent.map(({ title }) => title), box(), unsavedNow.size]).toEqual([['Plan B', 'Plan B, the long one'], null, 0])
  })
  it('is there again when it was left meanwhile, and goes when nothing was typed since', async () => {
    await begin()
    await make('Plan B')
    await type('title', 'Plan B, the long one')
    await press('Escape')
    there.value = 'Plan B'
    sent[0]?.said(true)
    await later(0)
    await begin()
    expect(values()[0]).toBe('Plan B, the long one')
    await click('Start over')
    await make('Plan C')
    sent[1]?.said(true)
    await later(0)
    expect([box(), unsavedNow.size]).toEqual([null, 0])
  })
})
