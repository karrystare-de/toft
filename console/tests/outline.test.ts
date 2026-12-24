// The editor's own reader of Markdown says where the points of a list and the headings of a text
// are, and the server reads the same text itself (`outline_of` in `toft.core.markdown`), to carry
// checklist lines over. `outline.json` has random texts with what the server sees in each
// (tests/unit/core/test_markdown.py writes it).
import { ensureSyntaxTree } from '@codemirror/language'
import { EditorState } from '@codemirror/state'
import { expect, it } from 'vitest'
import { marked } from '../src/editor/look'
import texts from './outline.json'

type Point = [line: number, end: number, text: number, under: number | null]
type Heading = [line: number, end: number, level: number]
interface Node { name: string; from: number; to: number; firstChild: Node | null; nextSibling: Node | null }

/** The points and headings that stand in no quote; those of a heading in no list either. */
function outlineOf(text: string): [Point[], Heading[]] {
  const state = EditorState.create({ doc: text, extensions: marked() })
  const lineAt = (at: number) => state.doc.lineAt(at).number - 1
  const tree = ensureSyntaxTree(state, text.length, 10_000)
  const points: Point[] = []
  const headings: Heading[] = []
  const read = (node: Node, under: number | null, listed: boolean): void => {
    for (let one = node.firstChild; one; one = one.nextSibling) {
      const heading = /^(?:ATX|Setext)Heading([1-6])$/.exec(one.name)
      const last = lineAt(one.from + text.slice(one.from, one.to).replace(/[ \t\n]+$/, '').length)
      if (heading && !listed) headings.push([lineAt(one.from), last + 1, Number(heading[1])])
      if (one.name === 'ListItem') {
        const mark = one.firstChild
        const after = mark?.to ?? one.to
        points.push([lineAt(one.from), last + 1, after + (/^[ \t]*/.exec(text.slice(after))?.[0].length ?? 0), under])
        read(one, points.length - 1, true)
      } else if (one.name !== 'Blockquote') read(one, under, listed)
    }
  }
  if (tree) read(tree.topNode as unknown as Node, null, false)
  return [points, headings]
}

it('sees the points and the headings where the server does', () => {
  const differ = (texts as unknown as [string, Point[], Heading[]][])
    .map(([text, ...said]) => ({ text, said, seen: outlineOf(text) }))
    .filter(({ said, seen }) => JSON.stringify(said) !== JSON.stringify(seen))
  expect(differ).toEqual([])
})
