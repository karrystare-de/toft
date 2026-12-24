// The editor's own reader of Markdown says where a text is code, and the server reads the same text
// itself (`toft.core.markdown`). `mentions.json` has random texts with the links the server sees in
// each: those a rename may change, then the others (tests/unit/core/test_mentions.py writes it).
import { ensureSyntaxTree } from '@codemirror/language'
import { EditorState } from '@codemirror/state'
import { EditorView } from '@codemirror/view'
import { expect, it, vi } from 'vitest'
import { linkAt, links } from '../src/editor/links'
import { marked } from '../src/editor/look'
import texts from './mentions.json'

/** Where the links of a text start in the editor. */
function starts(text: string): number[] {
  const first = EditorState.create({ doc: text, extensions: marked() })
  expect(ensureSyntaxTree(first, text.length, 10_000)).not.toBeNull()
  const { state } = first.update({}) // the one before keeps what was read of the text in its first 20 ms
  const found: number[] = []
  for (let at = text.indexOf('[['), past = 0; at >= 0; at = text.indexOf('[[', at + past)) {
    // `[[a]][[b]]`: at a link's start the one before it ends, so it is asked for a letter on
    const target = text[at + 2] === '[' ? null : linkAt(state, at + 1)
    if (target !== null) found.push(at)
    const shows = target?.startsWith('![[') // all of the link, then: it starts a letter before
    past = target === null ? 1 : shows ? target.length - 1 : target.length + 4
  }
  return found
}
/** Do it on a computer so busy that each look at the clock is 15 ms after the last one. */
function busy<T>(work: () => T): T {
  let now = 0
  const clock = vi.spyOn(Date, 'now').mockImplementation(() => (now += 15))
  try {
    return work()
  } finally {
    clock.mockRestore()
  }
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

const LONG = `${'words\n\n'.repeat(5)}\`\`\`\n[[code]]\n\`\`\`\n[[link]]\n`
it('sees them on a busy computer too', () => {
  expect(busy(() => starts(LONG))).toEqual([LONG.indexOf('[[link')])
})
it('shows a link once it is known to be one, and no code for one meanwhile', async () => {
  const view = busy(() => new EditorView({ doc: LONG, extensions: [marked(), links(() => {})], parent: document.body }))
  const shown = () => [...view.dom.querySelectorAll('.cm-mention')].map((one) => one.textContent)
  expect(shown()).toEqual([])
  await vi.waitFor(() => { expect(shown()).toEqual(['[[link]]']) }, { timeout: 5000 })
  view.destroy()
})
