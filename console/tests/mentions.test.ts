// The editor's own reader of Markdown says where a text is code, and the server reads the same text
// itself (`toft.core.markdown`). `mentions.json` has random texts with the links the server sees in
// each: those a rename may change, then the others (tests/unit/core/test_mentions.py writes it).
import { ensureSyntaxTree } from '@codemirror/language'
import { EditorState } from '@codemirror/state'
import { expect, it } from 'vitest'
import { linkAt } from '../src/editor/links'
import { marked } from '../src/editor/look'
import texts from './mentions.json'

/** Where the links of a text start in the editor. */
function starts(text: string): number[] {
  const state = EditorState.create({ doc: text, extensions: marked() })
  ensureSyntaxTree(state, text.length, 10_000)
  const found: number[] = []
  for (let at = text.indexOf('[['), past = 0; at >= 0; at = text.indexOf('[[', at + past)) {
    // `[[a]][[b]]`: at a link's start the one before it ends, so it is asked for a letter on
    const target = text[at + 2] === '[' ? null : linkAt(state, at + 1)
    if (target !== null) found.push(at)
    past = target === null ? 1 : target.length + 4
  }
  return found
}
const kinds = texts as unknown as Record<'ordinary' | 'odd', [string, number[], number[]][]>

it('sees a link where the server does, whatever holds the code beside it', () => {
  for (const [text, sure, others] of kinds.ordinary) {
    expect(starts(text), JSON.stringify(text)).toEqual([...sure, ...others].sort((a, b) => a - b))
  }
})
it('takes nothing for code that a rename would change', () => {
  let changed = 0
  for (const [text, sure] of kinds.odd) {
    const seen = starts(text)
    for (const at of sure) expect(seen, JSON.stringify(text)).toContain(at)
    changed += sure.length
  }
  expect(changed).toBeGreaterThan(200)
})
