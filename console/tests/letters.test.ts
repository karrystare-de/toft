// Words that somebody types while no field has them yet, or while none has them any more: no letter of
// them is one of the page's.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, h } from 'vue'
import type { Act } from '../src/acts'
import { hearNext, onKey, useOwnKeys } from '../src/keys'
import { isTextAwaited, meant, toText } from '../src/letters'

const offs: (() => void)[] = []
const heard: string[] = []
/** The page's G, F and ?, and what G waits for: Q is a screen, D is the first of two. */
beforeEach(() => {
  vi.useFakeTimers()
  meant()
  heard.length = 0
  const letters: Record<string, 'more' | 'done' | 'none'> = { Q: 'done', L: 'done', D: 'more' }
  offs.push(
    onKey('goTo', () => { heard.push('g'); hearNext('goTo', (letter) => { heard.push(letter); return letters[letter] ?? 'none' }, () => {}) }),
    onKey('follow', () => heard.push('f')), onKey('keysToo', () => heard.push('?')), onKey('remove', () => heard.push('Del')),
  )
})
afterEach(() => {
  while (offs.length) offs.pop()?.()
  document.body.replaceChildren()
  vi.useRealTimers()
})

const NAMED: Record<string, string> = { ' ': 'Space', '\n': 'Enter' }
function key(name: string, more: KeyboardEventInit = {}): boolean {
  const code = NAMED[name] ?? (/^[a-z]$/i.test(name) ? `Key${name.toUpperCase()}` : name)
  const event = new KeyboardEvent('keydown', { key: name === '\n' ? 'Enter' : name, code, bubbles: true, cancelable: true, composed: true, ...more })
  ;(document.activeElement ?? document.body).dispatchEvent(event)
  return event.defaultPrevented
}
/** Type `text`, a letter each `each` ms. */
function type(text: string, each = 150): void {
  for (const one of text) {
    key(one)
    vi.advanceTimersByTime(each)
  }
}
const wait = (ms: number) => vi.advanceTimersByTime(ms)
const click = (on: Element = document.body) => on.dispatchEvent(new Event('pointerdown', { bubbles: true, composed: true }))
function put<E extends HTMLElement>(tag: string, more: Record<string, string> = {}): E {
  const one = document.body.appendChild(document.createElement(tag))
  for (const [name, value] of Object.entries(more)) one.setAttribute(name, value)
  return one as E
}
/** A box over the page, with a `tag` in it. */
function boxOf(tag: string) {
  const box = createApp({ setup: () => { useOwnKeys(tag === 'input'); return () => h(tag) } })
  box.mount(put('div'))
  return box
}
/** All that the reader does on purpose, which no text is typed with. */
const ON_PURPOSE: [string, () => unknown][] = [
  ['Esc', () => key('Escape')], ['Tab', () => key('Tab')], ['an arrow', () => key('ArrowDown')], ['a click', () => click()],
  ['a key with Alt', () => key('2', { altKey: true })], ['a key with Ctrl', () => key('c', { ctrlKey: true })],
]

describe('a letter that follows a letter is typed', () => {
  it('so a word is dropped as a whole, from its first letter that does nothing', () => {
    type('ingot of gold? gq')
    expect(heard).toEqual([])
  })
  it('and what G had no use for is the first of them', () => {
    type('going to Gdansk, for what?')
    expect(heard).toEqual(['g', 'O'])
    wait(2000)
    type('gdzgq') // the second letter of two
    expect(heard.slice(2)).toEqual(['g', 'D', 'Z'])
  })
  it('until a second has gone by, or the reader does something on purpose', () => {
    type('x')
    key('g')
    wait(999)
    key('g') // it was typed as well: the second begins again
    wait(1001)
    expect(heard).toEqual([])
    type('gq')
    expect(heard).toEqual(['g', 'Q'])
    for (const [name, act] of ON_PURPOSE) {
      heard.length = 0
      type('x')
      act()
      type('gq')
      expect(heard, name).toEqual(['g', 'Q'])
    }
  })
  it('but no letter that did something: G Q and G L, as quick as one likes', () => {
    type('gqgl', 20)
    type('ff', 20)
    expect(heard).toEqual(['g', 'Q', 'g', 'L', 'f', 'f'])
  })
  it('nor a space by itself, which ticks a row or presses a button', () => {
    type(' gq')
    expect(heard).toEqual(['g', 'Q'])
  })
  it('nor one that a part of the page took', () => {
    const rows = put('div', { tabindex: '0' })
    rows.addEventListener('keydown', (event) => { if (event.key === 'x') event.preventDefault() })
    rows.focus()
    type('xgq')
    expect(heard).toEqual(['g', 'Q'])
  })
  it.each<[string, KeyboardEventInit]>([
    ['Process', { isComposing: true, keyCode: 229 }], ['g', { isComposing: true, keyCode: 229 }], ['g', { isComposing: true, keyCode: 71 }], ['Dead', {}],
    ['ą', { ctrlKey: true, altKey: true }],
  ])('of a word that an input method makes too, or AltGr: %s %o', (name, how) => {
    key(name, how)
    wait(500)
    key('g')
    expect(heard).toEqual([])
  })
  it('and Del takes nothing away then, as a letter that was typed wrong is taken back', () => {
    type('x')
    expect(key('Delete')).toBe(false)
    expect(heard).toEqual([])
    wait(1001)
    key('Delete')
    expect(heard).toEqual(['Del'])
  })
})

describe('a text is on its way', () => {
  it('no letter is heard until the cursor is there, however long that takes', () => {
    toText()
    wait(20_000)
    type('going to Gdansk?')
    wait(20_000)
    type('gq')
    expect([heard, isTextAwaited('intoText')]).toEqual([[], true])
    const text = put<HTMLInputElement>('input')
    text.focus()
    expect(isTextAwaited('intoText')).toBe(false)
    key('Tab')
    put('button').focus()
    type('gq')
    expect(heard).toEqual(['g', 'Q'])
  })
  it('nor is a G that was pressed before still waited after', () => {
    key('g')
    toText()
    type('q')
    expect(heard).toEqual(['g'])
  })
  it.each(ON_PURPOSE)('%s ends it, and what else is no typing', (_, act) => {
    toText()
    act()
    type('gq')
    expect([heard, isTextAwaited('intoText')]).toEqual([['g', 'Q'], false])
  })
  it('a Shift, a space and Enter do not, nor the page that puts the focus at its start', () => {
    toText()
    key('Shift', { shiftKey: true })
    type(' \n')
    put('main', { tabindex: '-1' }).focus()
    wait(2000)
    type('gq')
    expect(heard).toEqual([])
  })
  it('is over when it does not come, for the one that said so and no other', () => {
    const first = toText()
    const second = toText()
    first()
    type('gq')
    expect(heard).toEqual([])
    second()
    wait(1001)
    type('gq')
    expect(heard).toEqual(['g', 'Q'])
  })
  it('a key into a text that no page has yet says so for three seconds, or as long as one types', () => {
    key('e', { altKey: true })
    expect([isTextAwaited('intoText'), isTextAwaited('rename')]).toEqual([true, false])
    wait(2900)
    type('going to Gdansk, for long') // and longer than the three seconds
    expect([heard, isTextAwaited('intoText')]).toEqual([[], true])
    wait(3001)
    type('gq')
    expect([heard, isTextAwaited('intoText')]).toEqual([['g', 'Q'], false])
  })
  it('and a word that is typed after those does not have it come once more', () => {
    key('e', { altKey: true })
    wait(3001)
    type('x') // of no use here, so the next letters are not heard for a second
    expect(isTextAwaited('intoText')).toBe(false)
  })
  it.each<[Act, KeyboardEventInit & { key: string }]>([
    ['rename', { key: 'F2', code: 'F2' }], ['filter', { key: 'q', altKey: true }], ['add', { key: 'n', altKey: true }], ['tag', { key: 'g', altKey: true }], ['rowsAndBack', { key: 'F6', code: 'F6' }],
  ])('so does the key of %s, and not once a page has it', (act, { key: name, ...more }) => {
    key(name, more)
    type('gq')
    expect(heard).toEqual([])
    offs.push(onKey(act, () => heard.push(act)))
    key(name, more)
    type('gq')
    expect(heard).toEqual([act, 'g', 'Q'])
  })
})

describe('the field is gone', () => {
  const FIELDS: [string, () => HTMLElement][] = [
    ['a field', () => put('input')], ['a text', () => put('textarea')], ['an editor', () => put('div', { contenteditable: 'true', tabindex: '0' })],
    ['a choice', () => put('select')],
  ]
  it.each(FIELDS)('%s: no letter is heard, however long one waits, until something is done on purpose', (_, make) => {
    for (const [name, act] of ON_PURPOSE) {
      const field = make()
      field.focus()
      type('go')
      field.remove()
      type('ing to Gdansk')
      wait(60_000)
      type('gq')
      expect(heard, name).toEqual([])
      act()
      type('gq')
      expect(heard, name).toEqual(['g', 'Q'])
      heard.length = 0
    }
  })
  it('one that nothing was typed in yet as well, and one that can’t be typed in any more', () => {
    const field = put<HTMLInputElement>('input')
    field.focus()
    field.remove()
    type('gq')
    expect(heard).toEqual([])
    meant()
    const other = put<HTMLInputElement>('input')
    other.focus()
    other.disabled = true
    other.blur() // as a browser does
    type('gq')
    expect(heard).toEqual([])
  })
  it('also when the page gives the focus to something else', () => {
    const field = put('input')
    field.focus()
    type('go')
    field.remove()
    put('button').focus()
    wait(5000)
    type('gq')
    expect(heard).toEqual([])
  })
  it('also as its form closes by itself, which gives the focus back while the field is still there', async () => {
    const field = put('input')
    field.focus()
    type('go')
    put('button').focus()
    field.remove()
    await Promise.resolve()
    wait(5000)
    type('gq')
    expect(heard).toEqual([])
  })
  it('but one that is left is not gone: by Tab, a click, Esc, Enter, a key with Alt, F6, Ctrl+Enter', async () => {
    const LEFT: [string, (field: HTMLElement) => unknown][] = [
      ['Tab', (field) => { key('Tab'); put('button').focus(); field.remove() }],
      ['a click', (field) => { click(); field.blur() }],
      ['Esc that closes it', (field) => { key('Escape'); field.remove() }],
      ['Alt+2', (field) => { key('2', { altKey: true }); field.remove() }],
      ['Ctrl+Enter', (field) => { key('Enter', { ctrlKey: true }); wait(3000); field.remove() }],
      ['Enter, and a second', (field) => { key('Enter'); wait(1001); field.remove() }],
      ['F6 after a save', () => { key('s', { ctrlKey: true }); key('F6'); put('a', { href: '#' }).focus() }],
      ['the page, which goes on from it', () => { key('ArrowDown'); put('a', { href: '#' }).focus() }],
    ]
    for (const [name, leave] of LEFT) {
      const field = put('input')
      field.focus()
      type('orders')
      leave(field)
      await Promise.resolve() // a key is pressed after that, never in the middle of it
      type('gq')
      expect(heard, name).toEqual(['g', 'Q'])
      heard.length = 0
      field.remove()
    }
  })
  it.each([['Enter', {}], ['Enter', { ctrlKey: true }], ['s', { ctrlKey: true }]])('what is typed on at once after %s %o is no letter of the page, nor as the field closes for it', (sends, more) => {
    const field = put('input')
    field.focus()
    type('red')
    key(sends, more)
    type('gold, great')
    expect(heard).toEqual([])
    const button = put('button')
    const closes = [
      (other: Element) => { other.remove(); button.focus() },
      (other: Element) => { button.focus(); other.remove() }, // as a dialog does, which is there until the button has it
    ]
    for (const close of closes) for (const slow of [0, 3000]) {
      const other = put('input')
      other.focus()
      key(sends, more)
      wait(slow)
      close(other)
      wait(900)
      type('gold, great')
      expect(heard).toEqual([])
      wait(1001)
      type('gq')
      expect(heard).toEqual(['g', 'Q'])
      heard.length = 0
      wait(1001)
    }
  })
  it('nor as a form closes and nothing has the focus then, which no event says', () => {
    const form = boxOf('input')
    document.querySelector('input')?.focus()
    type('red')
    key('Enter', { ctrlKey: true })
    wait(3000)
    form.unmount()
    expect(document.activeElement).toBe(document.body)
    wait(900)
    type('gold, great')
    expect(heard).toEqual([])
    wait(1001)
    type('gq')
    expect(heard).toEqual(['g', 'Q'])
  })
  it('nor as a box closes beside an editor, which is a tree of its own, and then that is gone', async () => {
    const box = boxOf('p')
    const editor = put('div')
    const text = editor.attachShadow({ mode: 'open' }).appendChild(document.createElement('div'))
    text.contentEditable = 'true'
    text.tabIndex = 0
    text.focus()
    text.dispatchEvent(new FocusEvent('focusin', { bubbles: true, composed: true })) // as a browser says it
    box.unmount()
    await Promise.resolve()
    editor.remove()
    type('gq')
    expect(heard).toEqual([])
  })
  it('Enter is one more line in a text of several, and Ctrl+S or a copy leaves no field', () => {
    for (const act of [() => key('\n'), () => key('s', { ctrlKey: true }), () => key('ArrowLeft')]) {
      const text = put('textarea')
      text.focus()
      type('one')
      act()
      wait(5000)
      text.remove()
      type('gq')
      expect(heard).toEqual([])
      meant()
    }
  })
  it('a click into the field that has the focus is no leaving of it', () => {
    const field = put('input')
    field.focus()
    click(field)
    field.remove()
    type('gq')
    expect(heard).toEqual([])
  })
})
