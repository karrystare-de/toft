// SQL in the editor: its words, texts, numbers, binds and comments in colours, and its statements.
// What a piece is decides nothing but its colour: the server reads the text itself.
import { StateEffect, StateField, type Text } from '@codemirror/state'
import { Decoration, type DecorationSet, EditorView } from '@codemirror/view'
import { type Statement, statementsOf } from './statements'
import { type Token, tokensOf } from './tokens'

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
const BIND = /%\([A-Za-z_]\w*\)s|(?<!:):[A-Za-z_][\w$#]*/y
const NUMBER = /\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/y
/** A longer text is not coloured, and no statement of it is marked: all of it is read again at each
 * letter. */
export const COLOURED_MAX = 100_000

/** The pieces of `sql` that have a colour, in order. */
export function piecesOf(sql: string, engine: string, tokens: readonly Token[] = tokensOf(sql, engine)): Piece[] {
  const found: Piece[] = []
  let past = 0 // a bind and a number are several parts, which are one piece
  const add = (from: number, to: number, kind: Kind): void => { found.push({ from, to: past = to, kind }) }
  const end = (what: RegExp, from: number): number => {
    what.lastIndex = from
    return what.test(sql) ? what.lastIndex : 0
  }
  for (const { kind, from, to } of tokens) {
    if (from < past || kind === 'name') continue
    if (kind === 'other') {
      const [bind, number] = [end(BIND, from), end(NUMBER, from)]
      if (bind || number) add(from, bind || number, bind ? 'bind' : 'number')
    } else if (kind !== 'word') add(from, to, kind === 'string' ? 'text' : kind)
    else if (IS_WORD.has(sql.slice(from, to).toLowerCase())) add(from, to, kind)
  }
  return found
}

const mark = (kind: Kind) => Decoration.mark({ class: `sql-${kind}` })
const MARKS: Record<Kind, Decoration> = {
  word: mark('word'), text: mark('text'), number: mark('number'), bind: mark('bind'), comment: mark('comment'),
}

/** The engine whose SQL the text is. */
export const writtenFor = StateEffect.define<string>()
interface Read {
  engine: string
  colours: DecorationSet
  /** Null when the text is too long to be cut at each letter. */
  statements: readonly Statement[] | null
}
function readingOf(doc: Text, engine: string): Read {
  if (doc.length > COLOURED_MAX) return { engine, colours: Decoration.none, statements: null }
  const sql = doc.toString()
  const tokens = tokensOf(sql, engine)
  return {
    engine, statements: statementsOf(sql, engine, tokens),
    colours: Decoration.set(piecesOf(sql, engine, tokens).map(({ from, to, kind }) => MARKS[kind].range(from, to))),
  }
}
export const read = StateField.define<Read>({
  create: ({ doc }) => readingOf(doc, ''),
  update(was, { docChanged, effects, newDoc }) {
    const engine = effects.reduce((now, effect) => (effect.is(writtenFor) ? effect.value : now), was.engine)
    return docChanged || engine !== was.engine ? readingOf(newDoc, engine) : was
  },
  provide: (field) => EditorView.decorations.from(field, ({ colours }) => colours),
})

// It is as high as its text, between two bounds; the page says the higher one (`--sql-most`).
const look = EditorView.theme({
  '&': { height: 'auto', maxHeight: 'var(--sql-most)', backgroundColor: 'var(--sql-ground)', fontSize: '12.5px' },
  '.cm-scroller': { fontFamily: 'var(--mono)', lineHeight: '20px' },
  '.cm-content, .cm-gutter': { minHeight: '116px' },
  '.cm-content': { padding: '8px 0', tabSize: '4' },
  '.cm-line': { padding: '0 12px' },
  '.cm-gutters': { backgroundColor: 'var(--soft)', color: 'var(--muted)', borderRight: '1px solid var(--line-soft)', fontSize: 'inherit', lineHeight: '20px' },
  '.sql-word': { color: 'var(--run-ink)' },
  '.sql-text': { color: 'var(--good-ink)' },
  '.sql-number': { color: 'var(--warn-ink)' },
  '.sql-bind': { color: 'var(--dry-ink)', fontWeight: '600' },
  '.sql-comment': { color: 'var(--muted)' },
  '.cm-line.is-run': { backgroundColor: 'var(--tint)' },
  '.cm-gutterElement.is-run': { boxShadow: 'inset -3px 0 var(--accent)', color: 'var(--ink)', fontWeight: '600' },
  '.cm-gutterElement.is-wrong': { backgroundColor: 'var(--bad-soft)', color: 'var(--bad)', fontWeight: '600' },
  '.sql-wrong': { backgroundColor: 'var(--found-bad)', borderRadius: '2px', textDecoration: 'underline wavy var(--bad)', textDecorationSkipInk: 'none', textUnderlineOffset: '3px' },
  '.sql-wrong, .sql-wrong *': { color: 'var(--removed-ink)' },
})

export const sql = (engine: string) => [look, read.init(({ doc }) => readingOf(doc, engine))]
