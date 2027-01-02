// What is typed in a small form (`forms.ts`): there again for who comes back, until it is sent or thrown
// away; and the next one, begun while the last is on its way.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, defineComponent, h, nextTick, ref } from 'vue'
import { Failure } from '../src/api'
import FormBox from '../src/components/FormBox.vue'
import KeptHere from '../src/components/KeptHere.vue'
import KeyButton from '../src/components/KeyButton.vue'
import { type Came, type Store, useDrafted, useForm } from '../src/forms'
import { forgetForms, keptNow } from '../src/keptforms'
import { hide, notice } from '../src/notices'
import HiddenInput from '../src/screens/search/HiddenInput.vue'
import { useLeft } from '../src/screens/search/left'
import { unsavedNow } from '../src/unsaved'
import { later } from './page'

type Answer = (came: Came) => void
let app: ReturnType<typeof createApp> | undefined
const sent: { title: string; secret?: string; said: Answer }[] = []
const there = ref('Plan') // what the thing says that the form changes
const of = ref('one')
const level = ref('acme')
const typesOn = ref(false) // it changes the text of one thing
const stays = ref(false) // it is open still when what it was sent for is done
const hides = ref('') // what the thing itself says in the field that is typed hidden
const unkept = ref<Record<string, 'hidden' | 'history'>>({}) // the fields that are not kept beside that one
interface Says { title: string; about: string; kind: string; secret: string }
let store: Store<Says> | undefined // where the form keeps it, when that is not with the others
let says: Says | undefined // the values of the form that was opened last, also once it is gone
const Form = defineComponent({
  props: { open: Boolean },
  emits: ['close'],
  setup(_, { emit }) {
    const form = useForm({
      level: level.value, form: 'a.form', of: of.value, typesOn: typesOn.value, store, name: 'a new thing',
      begins: () => ({ title: there.value, about: '', kind: 'note', secret: hides.value }), close: () => { if (!stays.value) emit('close') }, unkept: () => unkept.value,
    })
    const { now } = form
    says = now
    const press = () => void form.send(() => new Promise<Came>((said) => { sent.push({ title: now.title, secret: now.secret, said }) }), { what: `“${now.title}”`, done: 'made' })
    const field = (name: 'title' | 'about') => h('input', { 'aria-label': name, value: now[name], onInput: (event: Event) => { now[name] = (event.target as HTMLInputElement).value } })
    return () => h(FormBox, { title: 'A form', onCancel: () => { emit('close') } }, () => [
      h(KeptHere, { form }), field('title'), field('about'),
      h('select', { 'aria-label': 'kind', value: now.kind, onChange: (event: Event) => { now.kind = (event.target as HTMLSelectElement).value } }, ['note', 'plan'].map((one) => h('option', one))),
      h(HiddenInput, { id: 'secret', field: 'secret', value: now.secret, label: 'secret', describedBy: '', invalid: false, onSet: (text: string) => { now.secret = text } }),
      h(KeyButton, { alike: true, onPress: () => { now.about = 'a guess' } }, () => 'Guess'), h(KeyButton, { alike: true, onPress: () => { form.forgetHidden() } }, () => 'Used'), form.refused && h('p', { class: 'refused' }, form.refused.message),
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
  hides.value = ''
  unkept.value = {}
  app?.unmount()
  forgetForms()
  hide()
  sent.length = 0
  there.value = 'Plan'
  of.value = 'one'
  typesOn.value = stays.value = false
  store = undefined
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
/** Something comes into what has the focus, in place of what is picked there, as the browser does it: it says so
 * first, and changes what is there after that. */
async function puts(text: string, how = 'insertText'): Promise<void> {
  const before = document.activeElement as HTMLInputElement
  if (!before.matches('input')) return
  before.dispatchEvent(new InputEvent('beforeinput', { inputType: how, data: text, bubbles: true, cancelable: true }))
  await later(0)
  const at = document.activeElement as HTMLInputElement
  const [from, to] = [at.selectionStart ?? 0, at.selectionEnd ?? 0]
  const had = at.value
  at.setRangeText(text, how === 'deleteContentBackward' && from === to ? Math.max(from - 1, 0) : from, to, 'end')
  if (at.value !== had) at.dispatchEvent(new InputEvent('input', { inputType: how, data: text, bubbles: true }))
  await nextTick()
}
/** Letters as a hand types them: each its key, and then into what has the focus. */
async function letters(words: string): Promise<void> {
  for (const letter of words) {
    await press(letter)
    await puts(letter)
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
  it('goes on at its end when the form is opened again', async () => {
    await begin()
    await type('title', 'Mine')
    await press('Escape')
    await begin()
    expect(document.activeElement).toBe(field('title'))
    await letters('s!')
    expect(values()).toEqual(['Mines!', ''])
  })
  it('goes on at its end when a refused one is put in the form again', async () => {
    await begin()
    await make('First')
    await letters('Second')
    sent[0]?.said(failure('it is taken'))
    await later(0)
    await click('Put it in the form')
    await letters('s!')
    expect(values()[0]).toBe('Firsts!')
  })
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
  it('is kept of the next one too, in a form that stays when the first is done', async () => {
    stays.value = true
    await begin()
    await type('title', 'First')
    await press('Ctrl+Enter')
    sent[0]?.said(true)
    await later(0)
    expect(values()[0]).toBe('Plan')
    await type('title', 'Second')
    await press('Escape')
    expect(notice.value?.text).toBe('What you typed for a new thing is kept, and not saved. Open it again to go on.')
    await begin()
    expect(values()[0]).toBe('Second')
  })
  it('is called by its name in its own level alone, once it is left and as it is refused', async () => {
    const inBorealis = () => notice.value?.on?.('borealis')
    await begin()
    await type('title', 'Merger')
    await press('Escape')
    for (const here of ['borealis', null]) expect(notice.value?.on?.(here)).toEqual({ text: 'In acme: what you typed is kept, and not saved. Open it again to go on.', hint: null })
    expect(notice.value?.on?.('acme')).toBe(null) // as it says it everywhere else
    await begin()
    await later(1000) // a form that is complete as it opens takes no yes at once
    await press('Ctrl+Enter')
    await press('Escape')
    sent[0]?.said(failure('“Merger” is taken'))
    await later(0)
    expect(notice.value?.text).toBe('“Merger” was not made: “Merger” is taken')
    expect(inBorealis()).toEqual({ text: 'In acme: what you sent was not done.', hint: 'A page of acme says why here. What you typed is there when you open the form again.' })
    await begin()
    await later(1000)
    await press('Ctrl+Enter')
    await press('Escape')
    sent[1]?.said(new Failure({ code: 'LOST', message: 'the connection broke', unsure: true }))
    await later(0)
    expect(inBorealis()?.text).toBe('In acme: what you sent may be done or not.')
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
  it('is begun by no key that changes nothing, as Enter in a line', async () => {
    await begin()
    await make('First')
    for (const keys of ['Shift', 'ArrowLeft', 'Tab', 'Ctrl+C', 'Alt+J']) {
      await press(keys)
      expect([keys, values()[0]]).toEqual([keys, 'First'])
    }
    field('title').dispatchEvent(new InputEvent('beforeinput', { inputType: 'insertLineBreak', bubbles: true }))
    await later(0)
    expect(values()[0]).toBe('First')
    sent[0]?.said(true)
    await later(0)
    expect(box()).toBeNull()
  })
})

describe('the next one begins with the first change of the form', () => {
  const pick = async (name: string, value: string) => {
    field(name).value = value
    field(name).dispatchEvent(new Event('change', { bubbles: true }))
    await later(0)
  }
  /** What a hand does while the first is on its way, and what the next one says by then. */
  const CHANGES: [by: string, go: () => Promise<void>, is: string[]][] = [
    ['a letter', () => puts('S'), ['S', '', 'note']],
    ['a letter of AltGr, whose key says Ctrl+Alt', () => puts('@'), ['@', '', 'note']],
    ['the first word of an input method', async () => {
      field('title').dispatchEvent(new CompositionEvent('compositionstart', { bubbles: true }))
      await later(0)
      await puts('đ', 'insertCompositionText')
    }, ['đ', '', 'note']],
    ['a text that is pasted by the menu', () => puts('Second', 'insertFromPaste'), ['Second', '', 'note']],
    ['a text that is dropped', () => puts('Second', 'insertFromDrop'), ['Second', '', 'note']],
    ['one that comes with no word before it, as from a list of names', () => type('title', 'Second'), ['Second', '', 'note']],
    ['a letter in another field', async () => { field('about').focus(); await puts('S') }, ['Plan', 'S', 'note']],
    ['a select', () => pick('kind', 'plan'), ['Plan', '', 'plan']],
    ['a button that fills something in', () => click('Guess'), ['Plan', 'a guess', 'note']],
  ]
  const says = () => [...values(), field('kind').value]
  it.each(CHANGES)('by %s: it stays for that once the first is done', async (_, go, is) => {
    await begin()
    await type('about', 'words')
    await make('First')
    await go()
    expect(says()).toEqual(is)
    sent[0]?.said(true)
    await later(0)
    expect([says(), !!box()]).toEqual([is, true])
  })
  it('by the key that opened it only from the form, or from nowhere', async () => {
    await begin()
    await make('First')
    ;(document.querySelector('[aria-label=beneath]') as HTMLElement).focus()
    await press('Alt+N')
    expect(values()[0]).toBe('First')
    ;(document.activeElement as HTMLElement).blur()
    await press('Alt+N')
    expect(values()[0]).toBe('Plan')
  })
  it.each(CHANGES)('by %s: both are there when the first is refused', async (_, go, is) => {
    await begin()
    await type('about', 'words')
    await make('First')
    await go()
    sent[0]?.said(failure('it is taken'))
    await later(0)
    expect(says()).toEqual(is)
    expect(text()).toContain('Not done, and still here: “First, words”. it is taken')
  })
  it('says of the one that waits what was picked by its name, and of several settings those that say something', () => {
    const now = { typed: 'or', target: { id: '01M', name: 'orders' }, settings: { host: 'db.test', port: '' } }
    app = createApp(KeptHere, { form: { asides: [{ now, was: {}, why: null }], takeUp: () => undefined, throwAway: () => undefined } })
    app.mount(document.body.appendChild(document.createElement('div')))
    expect(document.body.textContent).toContain('Not done, and still here: “or, orders, db.test”.')
  })
  it.each(['deleteContentBackward', 'deleteContentForward', 'deleteByCut', 'historyUndo'])('by %s, which leaves it empty: the refused one is there whole', async (how) => {
    await begin()
    await type('about', 'words')
    there.value = ''
    await make('First')
    await puts('', how)
    expect(says()).toEqual(['', '', 'note'])
    sent[0]?.said(failure('it is taken'))
    await later(0)
    expect([says(), document.querySelector('.refused')?.textContent]).toEqual([['First', 'words', 'note'], 'it is taken'])
  })
  it('keeps the cursor where its reader is', async () => {
    await begin()
    await make('First')
    field('about').focus()
    await letters('Se')
    expect([values(), document.activeElement === field('about')]).toEqual([['Plan', 'Se'], true])
  })
  it('and one that is taken up while another is on its way stays when that is done', async () => {
    await begin()
    await make('First')
    await letters('Second')
    sent[0]?.said(failure('it is taken'))
    await later(0)
    await press('Ctrl+Enter')
    await click('Put it in the form')
    expect([values()[0], text().includes('“Second”')]).toEqual(['First', false])
    sent[1]?.said(true)
    await later(0)
    expect(values()[0]).toBe('First')
  })
})

describe('what is typed hidden is in nothing that is kept', () => {
  const SECRET = 'S3CRET'
  const fill = async () => { await type('title', 'Mine'); await type('secret', SECRET) }
  const answer = async (came: Came) => { sent.at(-1)?.said(came); await later(0) }
  const no = failure('no')
  interface Way { typesOn?: boolean; keeps?: string; go: () => Promise<void> }
  const WAYS: Record<string, Way> = {
    'Esc': { keeps: 'Mine', async go() { await fill(); await press('Escape') } },
    'Esc after a refusal': { keeps: 'Mine', async go() { await fill(); await press('Ctrl+Enter'); await answer(no); await press('Escape') } },
    'Esc while it is sent, which is refused': { keeps: 'Mine', async go() { await fill(); await press('Ctrl+Enter'); await press('Escape'); await answer(no) } },
    'Esc while it is sent, which is done': { async go() { await fill(); await press('Ctrl+Enter'); await press('Escape'); await answer(true) } },
    'done': { async go() { await fill(); await press('Ctrl+Enter'); await answer(true) } },
    'typed on, and Esc': { typesOn: true, keeps: 'since', async go() { await fill(); await press('Ctrl+Enter'); await type('about', 'since'); await press('Escape') } },
    'typed on, Esc, done': { typesOn: true, keeps: 'since', async go() { await fill(); await press('Ctrl+Enter'); await type('about', 'since'); await press('Escape'); await answer(true) } },
    'typed on, Esc, refused': { typesOn: true, keeps: 'Mine', async go() { await fill(); await press('Ctrl+Enter'); await type('about', 'since'); await press('Escape'); await answer(no) } },
    'typed on, done, Esc': { typesOn: true, keeps: 'since', async go() { await fill(); await press('Ctrl+Enter'); await type('about', 'since'); await answer(true); await press('Escape') } },
    'typed on, refused, Esc': { typesOn: true, keeps: 'Mine', async go() { await fill(); await press('Ctrl+Enter'); await type('about', 'since'); await answer(no); await press('Escape') } },
    'the secret alone typed on, and Esc': { typesOn: true, keeps: 'Mine', async go() { await fill(); await press('Ctrl+Enter'); await type('secret', `${SECRET}2`); await press('Escape') } },
    'put aside by the next one': { keeps: 'Mine', async go() { await fill(); await press('Ctrl+Enter'); await letters('N'); await answer(no) } },
    'put aside as another is taken up': { keeps: 'Mine', async go() { await make('First'); await letters('N'); await fill(); await answer(no); await click('Put it in the form') } },
    'taken up, and Esc': { keeps: 'Mine', async go() { await make('First'); await letters('N'); await fill(); await answer(no); await click('Put it in the form'); await click('Put it in the form'); await type('secret', SECRET); await press('Escape') } },
    'opened again, and Esc': { keeps: 'Mine', async go() { await fill(); await press('Escape'); await begin(); await type('secret', SECRET); await press('Escape') } },
    'another level': { keeps: 'Mine', async go() { await fill(); await press('Escape'); level.value = 'beta'; await begin() } },
    'Start over': { async go() { await fill(); await press('Escape'); await begin(); await type('secret', SECRET); await click('Start over') } },
  }
  it.each(Object.entries(WAYS))('%s', async (_, { typesOn: on = false, keeps, go }) => {
    typesOn.value = on
    await begin()
    await go()
    expect(keptNow()).not.toContain(SECRET)
    if (keeps) expect(keptNow()).toContain(keeps)
    else expect(keptNow()).toBe('[]')
    expect(notice.value?.text ?? '').not.toContain(SECRET)
  })
  it.each(['Esc', 'Esc while it is sent'])('and the form itself has it no longer once it is gone, by %s', async (how) => {
    await begin()
    await type('title', 'Mine')
    await type('secret', SECRET)
    expect(says?.secret).toBe(SECRET)
    if (how !== 'Esc') await press('Ctrl+Enter')
    await press('Escape')
    expect([box(), says?.title, says?.secret]).toEqual([null, 'Mine', ''])
  })
  it.each(['Esc', 'Esc, refused'])('nor what the thing itself says there, by %s', async (how) => {
    hides.value = SECRET
    await begin()
    await type('title', 'Mine')
    if (how !== 'Esc') await press('Ctrl+Enter')
    await press('Escape')
    if (how !== 'Esc') await answer(no)
    expect([keptNow().includes('Mine'), keptNow().includes(SECRET)]).toEqual([true, false])
  })
  it('and the form says that it is missing, also of one that was put aside', async () => {
    await begin()
    await make('First')
    await letters('N')
    await fill()
    sent[0]?.said(no)
    await later(0)
    await click('Put it in the form')
    expect(text()).not.toContain('type that again')
    await click('Put it in the form')
    expect(values()[0]).toBe('Mine')
    expect(text()).toContain('but for what is typed hidden: type that again')
  })
  it('and is told as lost only once it is: not while it is on its way, but when that is refused', async () => {
    typesOn.value = true
    await begin()
    await fill()
    await press('Ctrl+Enter')
    await type('about', 'since')
    await press('Escape')
    expect(notice.value?.text).toBe('What you typed for a new thing is kept, and not saved. Open it again to go on.')
    await answer(no)
    hide()
    await begin()
    expect(text()).toContain('but for what is typed hidden: type that again')
    await type('about', 'and more')
    await press('Escape')
    expect(notice.value?.text).toContain('is kept, but for what is typed hidden, and not saved.')
  })
  it('and that it is not kept is said by name in its own level alone', async () => {
    const elsewhere = () => ['borealis', null].map((here) => notice.value?.on?.(here)?.text)
    await begin()
    await type('secret', SECRET)
    await press('Escape')
    expect(notice.value?.text).toBe('What you typed hidden for a new thing is not kept.')
    expect(elsewhere()).toEqual(Array(2).fill('In acme: what you typed hidden is not kept.'))
    unkept.value = { about: 'history' }
    await begin()
    await type('about', 'a reason')
    await press('Escape')
    expect(notice.value?.text).toBe('What you typed for a new thing is not kept, as run history does not keep it.')
    expect(elsewhere()).toEqual(Array(2).fill('In acme: what you typed is not kept, as run history does not keep it.'))
  })
  it('and stays told as lost when something else is lost after it', async () => {
    unkept.value = { about: 'history' }
    await begin()
    await fill()
    await press('Escape')
    expect(notice.value?.text).toContain('is kept, but for what is typed hidden, and not saved.')
    await begin()
    await type('about', 'a reason')
    await press('Escape')
    expect(notice.value?.text).toContain('is kept, but for what is typed hidden and what run history does not keep, and not saved.')
    await begin()
    expect(text()).toContain('but for what is typed hidden and what run history does not keep: type that again')
  })
  it('and is sent once: its field is empty after a save that was typed on', async () => {
    typesOn.value = true
    await begin()
    await fill()
    await press('Ctrl+Enter')
    await type('about', 'since')
    sent[0]?.said(true)
    await later(0)
    expect([values(), field('secret').value, text().includes('typed hidden')]).toEqual([['Mine', 'since'], '', false])
    await press('Ctrl+Enter')
    expect(sent.map(({ secret }) => secret)).toEqual([SECRET, ''])
  })
  it('and goes as soon as it did what it was for: that begins no next one', async () => {
    await begin()
    await fill()
    await press('Ctrl+Enter')
    await click('Used')
    expect([values()[0], field('secret').value]).toEqual(['Mine', ''])
    sent[0]?.said(no)
    await later(0)
    expect([values()[0], document.querySelector('.refused')?.textContent]).toEqual(['Mine', 'no'])
    await press('Escape')
    await begin()
    expect(text()).toContain('but for what is typed hidden: type that again')
  })
  it('but stays when it was typed since', async () => {
    typesOn.value = true
    await begin()
    await fill()
    await press('Ctrl+Enter')
    await type('secret', 'another')
    sent[0]?.said(true)
    await later(0)
    expect(field('secret').value).toBe('another')
  })
  it('and a hidden field whose form has no such name is refused as it is drawn', () => {
    const wrong = createApp({
      setup() {
        useForm({ level: 'acme', form: 'wrong', name: 'it', begins: () => ({ password: '' }), close: () => undefined })
        return () => h(HiddenInput, { id: 'x', field: 'secret', value: '', label: 'x', describedBy: '', invalid: false })
      },
    })
    wrong.config.errorHandler = (why) => { throw why }
    expect(() => wrong.mount(document.createElement('div'))).toThrow('the form wrong has no field secret')
  })
})

describe('a form that keeps what is typed elsewhere, as an operation’s own', () => {
  let there: Partial<Says> = {}
  let started = 0
  beforeEach(() => {
    [there, started] = [{}, 0]
    store = { at: 'elsewhere', now: () => there, keep: (all) => { there = all }, drop: () => { there = {} }, sent() { started += 1; return () => undefined } }
  })
  it('has nothing hidden there, nor when that is all that is typed', async () => {
    await begin()
    await type('secret', 'S3CRET')
    expect(there).toEqual({})
    await type('title', 'Mine')
    expect(there).toEqual({ title: 'Mine', about: '', kind: 'note' })
  })
  it.each([[true, 'S3CRET'], [false, '']])('says that something hidden is missing: %s, when “%s” was typed there', async (isSaid, secret) => {
    await begin()
    await type('title', 'Mine')
    await type('secret', secret)
    for (const time of ['once', 'twice']) {
      await press('Escape')
      expect(notice.value?.text.includes('but for what is typed hidden'), time).toBe(isSaid)
      await begin()
      expect(text(), time).toContain('Filled in as you left it')
      expect(text().includes('but for what is typed hidden: type that again'), time).toBe(isSaid)
    }
    await type('secret', 'another')
    await press('Ctrl+Enter')
    sent[0]?.said(failure('no'))
    await later(0)
    await press('Escape')
    await begin()
    expect(text()).toContain('type that again') // it went with what was refused
  })
  it('goes once it is done, with no word of what was typed: that was started', async () => {
    await begin()
    await make('Mine')
    sent[0]?.said(true)
    await later(0)
    expect([box(), started, notice.value, keptNow()]).toEqual([null, 1, null, '[]'])
  })
  it('has it once when it was left while it was sent and is refused, and says why where it was opened again', async () => {
    await begin()
    await make('Mine')
    await press('Escape')
    sent[0]?.said(failure('it is taken'))
    await later(0)
    expect([there.title, keptNow()]).toEqual(['Mine', '[]'])
    await begin()
    expect([values()[0], text().includes('Not done, and still here')]).toEqual(['Mine', false])
    await later(1000)
    await press('Ctrl+Enter')
    await press('Escape')
    await begin()
    sent[1]?.said(failure('it is taken still'))
    await later(0)
    expect([values()[0], document.querySelector('.refused')?.textContent, text().includes('Not done, and still here')]).toEqual(['Mine', 'it is taken still', false])
  })
  it('has the refused one beside another that is typed there by then', async () => {
    await begin()
    await make('First')
    await letters('Second')
    await press('Escape')
    sent[0]?.said(failure('it is taken'))
    await later(0)
    await begin()
    expect([there.title, values()[0], text().includes('Not done, and still here: “First”')]).toEqual(['Second', 'Second', true])
  })
})

describe('a form whose draft the server keeps', () => {
  const draft = ref<{ title: string } | null>(null)
  const Drafted = defineComponent({
    emits: ['close'],
    setup(_, { emit }) {
      const form = useDrafted({ level: 'acme', form: 'a.draft', typesOn: typesOn.value, text: () => draft.value, type: (now) => { draft.value = now }, close: () => { emit('close') } })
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
    await letters('s!')
    expect(title()).toBe('Firsts!') // at its end, and not in its place
  })
  it('is called by its name in its own level alone, as it is refused after its form was left', async () => {
    await make('Merger')
    draft.value = null
    isOpen.value = false
    await later(0)
    sent[0]?.said(failure('“Merger” is taken'))
    await later(0)
    expect(notice.value?.text).toContain('“Merger” is taken')
    for (const here of ['borealis', null]) expect(notice.value?.on?.(here)?.text).toBe('In acme: what you sent was not done.')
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
  const leave = async () => {
    isOpen.value = false
    await later(0)
  }
  it('has it once, as its draft, when it was left while it was sent and is refused', async () => {
    await make('First')
    await leave()
    sent[0]?.said(failure('it is taken'))
    await later(0)
    expect([draft.value, keptNow()]).toEqual([{ title: 'First' }, '[]'])
    isOpen.value = true
    await later(0)
    expect([title(), text().includes('Not done, and still here')]).toEqual(['First', false])
  })
  it('says why in the form that was opened again meanwhile', async () => {
    await make('First')
    await leave()
    isOpen.value = true
    await later(0)
    sent[0]?.said(failure('it is taken'))
    await later(0)
    expect([title(), document.querySelector('.refused')?.textContent, text().includes('Not done, and still here')]).toEqual(['First', 'it is taken', false])
  })
  it('begins the next one with Backspace too, and has the first again when it is refused', async () => {
    await make('First')
    await puts('', 'deleteContentBackward')
    expect(title()).toBe('')
    sent[0]?.said(failure('it is taken'))
    await later(0)
    expect([title(), document.querySelector('.refused')?.textContent]).toEqual(['First', 'it is taken'])
  })
  describe('of the text of one thing', () => {
    beforeEach(async () => {
      await leave()
      typesOn.value = isOpen.value = true
      await later(0)
    })
    it('stays for who types on, with that, and goes when nothing was typed since', async () => {
      await make('First')
      await letters('!') // its field has the focus, and what is there is not picked
      expect(title()).toBe('First!')
      sent[0]?.said(true)
      await later(0)
      expect([!!box(), title()]).toEqual([true, 'First!'])
      await press('Ctrl+Enter')
      sent[1]?.said(true)
      await later(0)
      expect(box()).toBeNull()
    })
    it('has it all in its draft when it was left meanwhile and is refused', async () => {
      await make('First')
      await letters('!')
      await leave()
      sent[0]?.said(failure('it is taken'))
      await later(0)
      expect([draft.value, keptNow()]).toEqual([{ title: 'First!' }, '[]'])
    })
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
  const LEFT = 'What you typed for a new thing is kept, and not saved. Open it again to go on.'
  it('is all there, against what the thing says, when it was left meanwhile and is refused', async () => {
    await begin()
    await make('Plan B')
    await type('about', 'since')
    await press('Escape')
    expect(notice.value?.text).toBe(LEFT)
    sent[0]?.said(failure('it is taken'))
    await later(0)
    expect(notice.value?.hint).toContain('What you typed is there when you open the form again.')
    await begin()
    expect([values(), document.querySelector('.refused')?.textContent]).toEqual([['Plan B', 'since'], 'it is taken'])
    expect(text()).not.toContain('was changed since')
    await later(1000) // a form that is complete as it opens takes no yes at once
    await press('Ctrl+Enter')
    expect(sent[1]?.title).toBe('Plan B')
  })
  it('is there against what was saved, and only what was typed since, when it was left meanwhile and is done', async () => {
    await begin()
    await make('Plan B')
    await type('about', 'since')
    await press('Escape')
    sent[0]?.said(true)
    await later(0)
    there.value = 'Plan C' // changed by another since
    await begin()
    expect([values(), text().includes('was changed since')]).toEqual([['Plan C', 'since'], false])
  })
  it('is there when it was opened again before the answer: refused, it says why there', async () => {
    await begin()
    await make('Plan B')
    await type('about', 'since')
    await press('Escape')
    await begin()
    expect(values()).toEqual(['Plan B', 'since'])
    hide()
    sent[0]?.said(failure('it is taken'))
    await later(0)
    expect([values(), document.querySelector('.refused')?.textContent, notice.value]).toEqual([['Plan B', 'since'], 'it is taken', null])
  })
  it('and done, that is what the rest was typed since', async () => {
    await begin()
    await make('Plan B')
    await type('title', 'Plan B, the long one')
    await press('Escape')
    await begin()
    sent[0]?.said(true)
    await later(0)
    expect([values()[0], text().includes('was changed since')]).toEqual(['Plan B, the long one', false])
    there.value = 'Plan B'
    await later(0)
    expect(text()).not.toContain('was changed since')
    there.value = 'Plan' // an Undo of the save
    await later(0)
    expect(text()).toContain('It says now: Plan')
  })
  it('stays for who types on, and does not go from under the hand', async () => {
    await begin()
    await make('Plan B')
    await type('title', 'Plan B, the')
    sent[0]?.said(true)
    await later(0)
    expect(box()).not.toBeNull()
    await type('title', 'Plan B, the long one')
    expect(text()).not.toContain('was changed since')
    await press('Escape')
    expect(notice.value?.text).toBe(LEFT)
  })
  it('that is sent and thrown away meanwhile is there when it is refused', async () => {
    await begin()
    await make('Plan B')
    await type('about', 'since')
    await press('Escape')
    notice.value?.act?.run()
    sent[0]?.said(failure('it is taken'))
    await later(0)
    await begin()
    expect(values()).toEqual(['Plan B', ''])
  })
})
