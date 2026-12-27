// A part of a text that was put there: `swap` puts one thing in the place of another, that place alone, and
// what takes it back changes only what it put there itself. `¦` is the cursor.
import { undo } from '@codemirror/commands'
import { describe, expect, it } from 'vitest'
import { swap } from '../src/editor/stands'
import { now, opened, useEditors } from './hands'

useEditors()
const FROM = 'See '.length

describe('swap', () => {
  it('puts it in the place, as one step that Ctrl+Z takes back, and the cursor stays', () => {
    const view = opened('See [[Ordrs]] and [[Ordrs]].¦')
    expect(swap(view, FROM, '[[Ordrs]]', '[[Orders]]')).not.toBeNull()
    expect(now(view)).toBe('See [[Orders]] and [[Ordrs]].¦')
    undo(view)
    expect(now(view)).toBe('See [[Ordrs]] and [[Ordrs]].¦')
  })
  it('puts nothing in when the place says something else, or the text is read-only', () => {
    const view = opened('See [[Orders]] and more.¦')
    expect(swap(view, FROM, '[[Ordrs]]', '[[Other]]')).toBeNull()
    expect(swap(view, FROM, '', '[[Other]]')).toBeNull()
    expect(now(view)).toBe('See [[Orders]] and more.¦')
    const fixed = opened('See [[Ordrs]].¦', { readOnly: true })
    expect(swap(fixed, FROM, '[[Ordrs]]', '[[Orders]]')).toBeNull()
  })
  it('is taken back where it stands by then, and only as it was put there', () => {
    const view = opened('See [[Ordrs]].¦')
    const put = swap(view, FROM, '[[Ordrs]]', '[[Orders]]')
    view.dispatch({ changes: { from: 0, insert: 'Now. ' } })
    expect([put?.out(), now(view)]).toEqual([true, 'Now. See [[Ordrs]].¦'])
    put?.again()
    expect(now(view)).toBe('Now. See [[Orders]].¦')
    view.dispatch({ changes: { from: 'Now. See [['.length, insert: 'My ' } })
    expect([put?.out(), now(view)]).toEqual([false, 'Now. See [[My Orders]].¦'])
  })
  it('is the link alone, not what is typed right before and behind it', () => {
    const view = opened('See [[Ordrs]].¦')
    const put = swap(view, FROM, '[[Ordrs]]', '[[Orders]]')
    view.dispatch({ changes: { from: FROM, insert: 'my ' } })
    view.dispatch({ changes: { from: 'See my [[Orders]]'.length, insert: 's' } })
    expect([put?.out(), now(view)]).toEqual([true, 'See my [[Ordrs]]s.¦'])
  })
  it('is not taken back in a text that is closed', () => {
    const view = opened('See [[Ordrs]].¦')
    const put = swap(view, FROM, '[[Ordrs]]', '[[Orders]]')
    view.destroy()
    expect([put?.out(), view.state.doc.toString()]).toEqual([false, 'See [[Orders]].'])
  })
})
