// SQL in the editor: its words, texts, numbers, binds and comments in colours. It only colours: what
// a piece is decides nothing, and the server reads the text itself.
import { type EditorState, StateField, type Text } from '@codemirror/state'
import { Decoration, type DecorationSet, EditorView } from '@codemirror/view'

type Kind = 'word' | 'text' | 'number' | 'bind' | 'comment'
interface Piece { from: number; to: number; kind: Kind }

const WORDS = `
  all and any as asc between by case cast coalesce cross current date desc distinct else end except
  exists extract false fetch first filter following from full group having in inner intersect
  interval is join last lateral left like limit minus natural next not null nulls offset on only or
  order outer over partition preceding range recursive right row rows select set sysdate systimestamp
  then timestamp to trunc true unbounded union using values when where window with
`.trim().split(/\s+/)
const IS_WORD = new Set(WORDS)
const PIECE = new RegExp([
  String.raw`(?<comment>--[^\n]*|/\*[\s\S]*?(?:\*/|$))`,
  String.raw`(?<text>'(?:[^']|'')*(?:'|$))`,
  String.raw`(?<named>"[^"\n]*(?:"|$))`, // a name in quotes: no word, and no bind in it
  String.raw`(?<bind>%\([A-Za-z_]\w*\)s|(?<!:):[A-Za-z_][\w$#]*)`,
  String.raw`(?<number>\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b)`,
  String.raw`(?<word>[A-Za-z_][\w$#]*)`,
].join('|'), 'g')
/** A longer text is not coloured: all of it is read again at each letter. */
export const COLOURED_MAX = 100_000

/** The pieces of `sql` that have a colour, in order. */
export function piecesOf(sql: string): Piece[] {
  const found: Piece[] = []
  for (const { 0: its, index: from, groups } of sql.matchAll(PIECE)) {
    const { comment, text, bind, number, word } = groups ?? {}
    const kind = comment ? 'comment' : text ? 'text' : bind ? 'bind' : number ? 'number'
      : word && IS_WORD.has(word.toLowerCase()) ? 'word' : null
    if (kind) found.push({ from, to: from + its.length, kind })
  }
  return found
}

const mark = (kind: Kind) => Decoration.mark({ class: `sql-${kind}` })
const MARKS: Record<Kind, Decoration> = {
  word: mark('word'), text: mark('text'), number: mark('number'), bind: mark('bind'), comment: mark('comment'),
}
const marksOf = (doc: Text): DecorationSet =>
  (doc.length > COLOURED_MAX ? Decoration.none
    : Decoration.set(piecesOf(doc.toString()).map(({ from, to, kind }) => MARKS[kind].range(from, to))))
const colours = StateField.define<DecorationSet>({
  create: ({ doc }: EditorState) => marksOf(doc),
  update: (was, { docChanged, newDoc }) => (docChanged ? marksOf(newDoc) : was),
  provide: (field) => EditorView.decorations.from(field),
})

// It is as high as its text, between two bounds; the page says the higher one (`--sql-most`).
const look = EditorView.theme({
  '&': { height: 'auto', maxHeight: 'var(--sql-most)', backgroundColor: 'var(--sql-ground)', fontSize: '12.5px' },
  '.cm-scroller': { fontFamily: 'var(--mono)', lineHeight: '20px' },
  '.cm-content, .cm-gutter': { minHeight: '116px' },
  '.cm-content': { padding: '8px 0', tabSize: '4' },
  '.cm-line': { padding: '0 12px' },
  '.cm-gutters': { backgroundColor: 'var(--soft)', color: '#6a6c72', borderRight: '1px solid var(--line-soft)', fontSize: 'inherit', lineHeight: '20px' },
  '.sql-word': { color: '#234cb8' },
  '.sql-text': { color: '#1b6e3d' },
  '.sql-number': { color: '#8a4b00' },
  '.sql-bind': { color: '#5338b0', fontWeight: '600' },
  '.sql-comment': { color: '#6a6c72' },
})

export const sql = [look, colours]
