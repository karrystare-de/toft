// Which names may stand at a place of a SQL text: words of its engine, the tables of the lakes or of a
// profile with their columns, the columns of the last result, the values that are named, and the names of
// the text itself.
// Only what is known is said: of a WITH, a sub-select or a table that nobody knows there are no columns.
// It reads the text no better than that needs. What may run is the server's to say.
import { folded } from '../marks'
import { bindOf } from './sql'
import { bindIn, isReserved, isStrict, nameIn, readAs, wordsFor } from './sqlwords'
import type { Statement } from './statements'
import type { Token } from './tokens'

export type Column = readonly [name: string, type: string]
export interface LakeTable { lake: string; name: string; columns: readonly Column[] }
/** A table or a view of a profile, by the name that the tenant keeps of it. One of the login's `own`
 * schema is named without that; when it has none here, the schema is called as its login is. */
export interface ProfileTable {
  number: number
  schema: string | null
  own: boolean
  name: string
  /** `table`, `view`, as the server says it. */
  type: string
  /** null: nobody has read them yet. */
  columns: readonly Column[] | null
  /** Columns that are not among them because their names can't be typed. */
  left_out?: number
}
type Table = LakeTable | ProfileTable
/** What there is to offer besides the engine's words and the text's own names. */
export interface Known {
  tables: readonly Table[]
  /** What there is to say, at its dot, of a table whose columns nobody has read. */
  unread?: (table: ProfileTable) => string
  /** What there is to say, to who asks at a dot, while a profile's names are not there. */
  none?: string
  /** Those that a value was typed for. */
  binds: readonly string[]
  /** The columns of the last result. */
  last: readonly Column[]
}
export interface Text { sql: string; engine: string; tokens: readonly Token[]; statements: readonly Statement[] }
export interface Offer {
  /** As it shows. */
  name: string
  /** What it writes. */
  text: string
  /** What it is: a column's type, `lake table`, `SQL word`. */
  kind: string
  /** What it is found by, when its name has more before that: `customer_id` of `o.customer_id`. */
  by?: string
  /** Of a table with what stands before it: what it is called itself, as one looks for it too. */
  its?: string
  /** Where what it writes begins, when that is before the letters: with the schema, written anew. */
  from?: number
}
/** The offers for the letters from `from` to `to`, `typed` being those before the cursor. With `wants` there
 * are none: they would be the columns of that table, which nobody has read. With none and `says`, that is all
 * there is. */
export interface Offered { from: number; to: number; typed: string; offers: readonly Offer[]; says?: string; wants?: ProfileTable }

const LEAST = 2 // letters until the list opens by itself
const isLetter = (sign: string | undefined): boolean => !!sign && /[\p{L}\p{M}\p{N}_$#]/u.test(sign)
/** The token that ends last before `at`, or that `at` is in; -1 when there is none. */
function before(tokens: readonly Token[], at: number): number {
  let [low, high] = [0, tokens.length]
  while (low < high) {
    const middle = (low + high) >> 1
    if ((tokens[middle]?.from ?? 0) < at) low = middle + 1
    else high = middle
  }
  return low - 1
}

// -- where the tables of a statement are ------------------------------------------------------

/** A bracket, or the whole statement: a table is known in its own one and in those that stand in it. */
interface Frame {
  up: Frame | null
  /** Which SELECT of a UNION it is now, and which one of `up` the bracket stands in. */
  part: number
  upPart: number
  /** Where the tables of `up` end that are known in it: a bracket in a FROM, a JOIN or a WITH knows those
   * that stand before it. */
  sees: number
  selects: boolean
  clause: '' | 'from' | 'with'
  /** Whether the next name is a table's; of a WITH, one that it makes. */
  expects: boolean
  /** Its rows are a table's: the name behind it is an alias. */
  isTable: boolean
  isCall: boolean
  isUsing: boolean
}
interface Source {
  key: string
  /** As it is written before a dot: its alias or its name, and with its lake when it has no alias. */
  as: string
  path: string
  columns: readonly Column[] | null
  says?: string
  /** The table that it is, when nobody has read its columns. */
  wants?: ProfileTable
  /** It is a table, or may be one, that is not among the names. */
  isMissing?: boolean
  frame: Frame
  part: number
  at: number
}
interface Place { frame: Frame; part: number; sees: number; expects: boolean }

const ENDS = new Set('where group order having limit offset fetch window qualify connect start for returning set into'.split(' '))
const UNITES = new Set(['union', 'intersect', 'except', 'minus'])
const NO_ALIAS = new Set([...ENDS, ...UNITES, ...'select join left right inner full cross natural on using as lateral asof positional semi anti tablesample sample pivot unpivot model partition with'.split(' ')])
const keyOf = (of: string, name: string): string => `${of}.${name}`.toLowerCase()
const isLakes = (table: Table): table is LakeTable => 'lake' in table
/** What stands before its name. */
const placeOfIts = (table: Table): string | null => (isLakes(table) ? table.lake : table.schema)
const isOwn = (table: Table): boolean => !isLakes(table) && table.own
interface Index {
  /** Every table by each way to name it, in small letters: two may differ by their case alone. */
  all: Map<string, Table[]>
  /** What the names have before a table, in small letters. */
  places: Set<string>
  /** Whether nobody knows what the login's own schema is called, as it is called as the login. */
  isOwnUnnamed: boolean
}
const indexes = new WeakMap<readonly Table[], Index>()
function indexOf(tables: readonly Table[]): Index {
  const had = indexes.get(tables)
  if (had) return had
  const [all, places] = [new Map<string, Table[]>(), new Set<string>()]
  const add = (key: string, table: Table) => {
    const same = all.get(key)
    if (same) same.push(table)
    else all.set(key, [table])
  }
  for (const table of tables) {
    const of = placeOfIts(table)
    if (of !== null) {
      add(keyOf(of, table.name), table)
      places.add(of.toLowerCase())
    }
    if (isOwn(table)) add(keyOf('', table.name), table)
  }
  const index = { all, places, isOwnUnnamed: tables.some((table) => isOwn(table) && placeOfIts(table) === null) }
  indexes.set(tables, index)
  return index
}
/** Whether the schema that is written is the login's own: that is the one that the names don't know, when they
 * don't have what it is called. */
function isOwnSchema(tables: readonly Table[], { name }: Written): boolean {
  const { places, isOwnUnnamed } = indexOf(tables)
  return isOwnUnnamed && !places.has(name.toLowerCase())
}
/** A name of the text: as it is called, as its engine reads it, and what that makes it the same as. */
interface Written { name: string; read: string; key: string }
/** The table that `path` names, `orders` or `sales.orders`; null of one that nobody knows here, or that the
 * engine would not find by it. */
function tableOf(tables: readonly Table[], path: readonly Written[], engine: string): { table: Table; says?: string } | null {
  const [of, last] = path.length === 1 ? [null, path[0]] : path.length === 2 ? path : []
  if (!last || of === undefined) return null
  const [, its = last.name, version] = (engine === 'duckdb' && /^(.+)@(\d+)$/.exec(last.name)) || []
  const within = of && !isOwnSchema(tables, of) ? of : null
  const same = indexOf(tables).all.get(keyOf(within?.name ?? '', its)) ?? []
  const table = isStrict(engine) ? same.find((one) => one.name === last.read && (!within || placeOfIts(one) === within.read)) : same[0]
  // an older version of a table: nobody knows its columns, and most often they are the same
  return table ? { table, ...(version && isLakes(table) && { says: `As ${table.lake}.${table.name} is now: version ${version} may have others` }) } : null
}
type Behind = Pick<Source, 'columns' | 'says' | 'wants' | 'isMissing'>
const leftOut = (many: number): string => (many === 1 ? '1 column is left out: its name can’t be typed' : `${many} columns are left out: their names can’t be typed`)
/** What a dot behind the table offers, or that nobody has read its columns. */
const columnsIn = (found: ReturnType<typeof tableOf>): Behind => {
  if (!found) return { columns: null, isMissing: true }
  const { table, says } = found
  if (isLakes(table)) return { columns: table.columns, says }
  return { columns: table.columns, ...(table.left_out && { says: leftOut(table.left_out) }), ...(!table.columns && { wants: table }) }
}

/** What the statement of `parts` reads, and what is wanted at `start`, where the word at the cursor begins. */
function reading({ sql, engine }: Text, parts: readonly Token[], start: number, known: Known): { sources: Source[]; here: Place; made: Set<string> } {
  const sources: Source[] = []
  const seen = (frame: Frame | null, at: number): number => (frame?.clause ? at : Infinity)
  const inFrame = (up: Frame | null, more: Partial<Frame> = {}): Frame =>
    ({ up, part: 0, upPart: up?.part ?? 0, sees: Infinity, selects: false, clause: '', expects: false, isTable: false, isCall: false, isUsing: false, ...more })
  const made = new Set<string>() // the names of its WITHs
  let frame = inFrame(null)
  let isFirst = true // of its frame
  let here: Place | null = null
  const isSign = (i: number, sign: string) => parts[i]?.kind === 'other' && sql[parts[i]?.from ?? 0] === sign
  const isName = (i: number) => parts[i]?.kind === 'word' || parts[i]?.kind === 'name'
  const isJoined = (i: number) => parts[i - 1]?.to === parts[i]?.from // nothing between them
  const word = (i: number) => (parts[i]?.kind === 'word' && !(isSign(i - 1, '.') && isJoined(i)) ? sql.slice(parts[i]?.from, parts[i]?.to).toLowerCase() : '')
  const placeOf = (its: Frame, expects: boolean): Place => ({ frame: its, part: its.part, sees: seen(its, start), expects })
  const passes = (i: number, expects = false) => { if (!here && (parts[i]?.from ?? 0) >= start) here = placeOf(frame, expects) }
  const alias = (i: number): number => {
    const at = word(i) === 'as' ? i + 1 : i
    return isName(at) && !NO_ALIAS.has(word(at)) ? at : -1
  }
  /** Take the table that ends before `i`, which has the `names` of its path from the token `first` on, and
   * its alias: where it goes on. */
  const takes = (i: number, names: Written[], first = i - 1): number => {
    const at = alias(i)
    const [only] = names
    // a name alone may be that of a WITH, which goes before a table's
    const isWith = names.length === 1 && !!only && made.has(only.key)
    const its = parts[at < 0 ? i - 1 : at]
    const key = at < 0 ? names.at(-1)?.key : its && writtenOf(sql, its, engine).key
    if (at >= 0) passes(at)
    if (key && its) {
      const from = parts[first]?.from ?? its.from
      const as = sql.slice(its.from, its.to)
      // `o(a, b)` gives them names of its own
      const isTable = names.length > 0 && !isWith && !(at >= 0 && isSign(at + 1, '('))
      sources.push({ key, as, path: at < 0 ? sql.slice(from, its.to) : as, frame, part: frame.part, at: from, ...(isTable ? columnsIn(tableOf(known.tables, names, engine)) : { columns: null }) })
    }
    return at < 0 ? i : at + 1
  }
  /** Whether `i` is the DISTINCT of IS [NOT] DISTINCT FROM. */
  const isApart = (i: number) => word(i) === 'distinct' && (word(i - 1) === 'is' || (word(i - 1) === 'not' && word(i - 2) === 'is'))
  for (let i = 0; i < parts.length;) {
    const [now, first] = [word(i), isFirst]
    passes(i, frame.clause !== 'with' && frame.expects)
    isFirst = false
    if (isSign(i, '(')) {
      const isTable = frame.clause === 'from' && frame.expects
      frame.expects = false
      frame = inFrame(frame, { isTable, sees: seen(frame, parts[i]?.from ?? 0), isCall: isName(i - 1) && isJoined(i), isUsing: word(i - 1) === 'using' })
      isFirst = true
    } else if (isSign(i, ')')) {
      const { isTable, up } = frame
      frame = up ?? frame
      if (isTable && up) {
        i = takes(i + 1, [])
        continue
      }
    } else if (isSign(i, ',')) frame.expects = frame.clause !== ''
    else if (now === 'with' && first) [frame.clause, frame.expects] = ['with', true]
    else if (now === 'select') [frame.clause, frame.expects, frame.selects] = ['', false, true]
    else if (now === 'from' && !isApart(i - 1) && (frame.selects || (first && !frame.isCall))) [frame.clause, frame.expects] = ['from', true]
    else if (now === 'join') [frame.clause, frame.expects] = ['from', true]
    else if (UNITES.has(now) && frame.selects) [frame.part, frame.clause, frame.expects, frame.selects] = [frame.part + 1, '', false, false]
    else if (ENDS.has(now) && frame.clause !== 'with') [frame.clause, frame.expects] = ['', false]
    else if (now === 'on' || now === 'using') frame.expects = false
    else if (frame.expects && isName(i) && now !== 'lateral' && now !== 'recursive' && now !== 'only') {
      if (frame.clause === 'with') {
        frame.expects = false
        made.add(writtenAt(i).key)
      } else {
        const [names, first] = [[writtenAt(i)], i]
        while (isSign(i + 1, '.') && isJoined(i + 1) && isName(i + 2) && isJoined(i + 2)) names.push(writtenAt(i += 2))
        if (isSign(i + 1, '.') && isJoined(i + 1)) i += 1 // its name is still to come
        if (!isSign(i + 1, '(')) {
          frame.expects = false
          i = takes(i + 1, names, first)
          continue
        } // else it is a function, whose bracket is the table
      }
    }
    i += 1
  }
  return { sources, made, here: here ?? placeOf(frame, frame.clause !== 'with' && frame.expects) }
  function writtenAt(i: number): Written {
    const token = parts[i]
    return token ? writtenOf(sql, token, engine) : { name: '', read: '', key: '' }
  }
}
/** A name as it is called, without its quotes. */
const nameOf = (sql: string, { kind, from, to }: Token): string => {
  const text = sql.slice(from, to)
  return kind === 'name' ? text.slice(1, -1).replaceAll('""', '"') : text
}
const writtenOf = (sql: string, token: Token, engine: string): Written => {
  const name = nameOf(sql, token)
  const read = token.kind === 'name' ? name : readAs(name, engine)
  return { name, read, key: sameAs(read, engine) }
}
/** What a name, as `engine` reads it, is the same as: most look at no case. */
const sameAs = (read: string, engine: string): string => (isStrict(engine) ? read : read.toLowerCase())
/** Those that are known at `here`, the nearest first. */
function sourcesAt({ sources, here }: ReturnType<typeof reading>): Source[] {
  const found: Source[] = []
  let { part, sees } = here
  for (let frame: Frame | null = here.frame; frame; [part, sees, frame] = [frame.upPart, frame.sees, frame.up]) {
    found.push(...sources.filter((source) => source.frame === frame && source.part === part && source.at < sees))
  }
  return found
}

// -- what is offered --------------------------------------------------------------------------

const offerOf = (engine: string, isPart = false) => ([name, kind]: Column): Offer => ({ name, text: nameIn(name, engine, isPart), kind })
/** The columns of `sources`, where one is named alone: one that several have goes with the name of its table,
 * or the statement would be refused. In a USING it is those alone, and as they are. */
function columnsOf(sources: readonly Source[], engine: string, isUsing: boolean): Offer[] {
  const has = new Map<string, number>()
  for (const { columns } of sources) for (const key of new Set(columns?.map(([name]) => sameAs(name, engine)))) has.set(key, (has.get(key) ?? 0) + 1)
  const isShared = (name: string) => (has.get(sameAs(name, engine)) ?? 0) > 1
  const isOneUnread = sources.length > 1 && sources.some(({ wants }) => wants) // it may have any of them too
  if (isUsing) return sources.flatMap(({ columns }) => (columns ?? []).filter(([name]) => isShared(name)).map(offerOf(engine)))
  return sources.flatMap((source) => {
    const of = sources.some((other) => other !== source && other.key === source.key) ? source.path : source.as
    return (source.columns ?? []).map((column) => {
      const [name, kind] = column
      return isShared(name) || isOneUnread ? { name: `${of}.${name}`, text: `${of}.${nameIn(name, engine, true)}`, kind, by: name } : offerOf(engine)(column)
    })
  })
}
/** The `lake.table`s that the text names; with `alone`, every other name of it too, which may be a table's. */
function tablesIn({ sql, tokens }: Text, alone: boolean): Set<string> {
  const found = new Set<string>()
  tokens.forEach((token, i) => {
    if (alone && (token.kind === 'word' || token.kind === 'name')) found.add(keyOf('', nameOf(sql, token)))
    const [dot, lake] = [tokens[i - 1], tokens[i - 2]]
    if (dot?.to !== token.from || lake?.to !== dot.from || sql[dot.from] !== '.' || dot.kind !== 'other') return
    if ((token.kind === 'word' || token.kind === 'name') && (lake.kind === 'word' || lake.kind === 'name')) found.add(keyOf(nameOf(sql, lake), nameOf(sql, token)))
  })
  return found
}
/** The words of SQL that stand right before the token after `i`, the nearest last, in small letters. */
function wordsBefore({ sql, tokens }: Text, i: number): string[] {
  const found: string[] = []
  for (let at = i; at >= 0 && found.length < 3; at -= 1) {
    const token = tokens[at]
    if (token?.kind === 'comment') continue
    if (token?.kind !== 'word' || sql[token.from - 1] === '.') break
    found.unshift(sql.slice(token.from, token.to).toLowerCase())
  }
  return found
}
/** `offers`, words of SQL, behind those that stand there already: what goes together and has begun goes on
 * with its rest, and then nothing else is found by its second word. */
function goingOn(offers: readonly Offer[], behind: readonly string[], typed: string): Offer[] {
  const rests = offers.flatMap(({ name, kind }): Offer[] => {
    const all = name.split(' ')
    for (let n = Math.min(all.length - 1, behind.length); n > 0; n -= 1) {
      if (behind.slice(-n).join(' ') !== all.slice(0, n).join(' ').toLowerCase()) continue
      const rest = all.slice(n).join(' ')
      return [{ name: rest, text: rest, kind }]
    }
    return []
  })
  if (!rests.some(({ name }) => folded(name).startsWith(typed))) return [...offers]
  return [...rests, ...offers.filter(({ name }) => !typed || !name.includes(' '))]
}

const LAKE_TABLE = 'lake table'
const offered = new WeakMap<readonly Table[], { engine: string; all: { table: Table; offer: Offer }[] }>()
/** The tables as they are offered where one is wanted. Made once for each list: there may be 20,000, at
 * every letter. */
function tableOffers(tables: readonly Table[], engine: string): { table: Table; offer: Offer }[] {
  const had = offered.get(tables)
  if (had?.engine === engine) return had.all
  const all = tables.map((table): { table: Table; offer: Offer } => {
    const [of, { name }, kind] = [placeOfIts(table), table, isLakes(table) ? LAKE_TABLE : table.type]
    if (of === null || isOwn(table)) return { table, offer: { name, text: nameIn(name, engine), kind } }
    return { table, offer: { name: `${of}.${name}`, text: `${nameIn(of, engine)}.${nameIn(name, engine, true)}`, kind, its: name } }
  })
  offered.set(tables, { engine, all })
  return all
}
const VALUE = 'value'
/** A result calls a column that has no name by what it computes: `COUNT(*)`. */
const IS_NAME = /^[\p{L}_][\p{L}\p{M}\p{N}_$#]*(?: [\p{L}\p{M}\p{N}_$#]+)*$/u

/** The `:day`, `%(day)s` or `$day` of the text, but for the one that `but` is in. */
function bindsOf({ sql, engine, tokens }: Text, but: number): string[] {
  const found = new Set<string>()
  const bind = bindOf(engine)
  for (const { kind, from } of tokens) {
    if (kind !== 'other') continue
    bind.lastIndex = from
    const [text] = bind.exec(sql) ?? []
    if (text && (but <= from || but > from + text.length) && text.startsWith('%') === (engine === 'postgres')) found.add(text.replace(/^[:$]|^%\(|\)s$/g, ''))
  }
  return [...found]
}
/** What a bind of an engine begins with. */
const SIGNS: Record<string, string> = { oracle: ':', sqlite: ':', postgres: '%', duckdb: '$' }

/** The names that the text has, but for the word at `but`, the engine's own words and an alias of one letter. */
function ownNames({ sql, engine, tokens }: Text, but: number, own: ReadonlySet<string>): Offer[] {
  const found = new Map<string, Offer>()
  for (const token of tokens) {
    if ((token.kind !== 'word' && token.kind !== 'name') || token.from === but || token.to - token.from < 2) continue
    const text = sql.slice(token.from, token.to)
    const sign = sql[token.from - 1]
    const [low, key] = [text.toLowerCase(), readOf(text, engine)]
    if (found.has(key) || (token.kind === 'word' && (own.has(low) || isReserved(low, engine) || /[\p{N}$#@:]/u.test(sign ?? '') || (sign === '(' && sql[token.from - 2] === '%')))) continue
    if (token.kind === 'name' && (token.to - token.from < 4 || !/["`\]]$/.test(text))) continue
    found.set(key, { name: text, text, kind: 'in the text' })
  }
  return [...found.values()]
}

/** How well `offer` begins with or holds what is `typed` (`folded`): 0 is best; null when it doesn't. One
 * letter is in nearly all names, so it finds only what begins with it; and a word of SQL is found by the
 * start of a word alone. */
function fits(offer: Offer, typed: string): number | null {
  if (!typed) return 1
  const { text, kind } = offer
  const { all, its } = soughtIn(offer)
  if (all === typed || text === typed) return 0
  if (all.startsWith(typed) || all.startsWith(typed, its)) return 1
  if (kind === WORD || kind === FUNCTION) return all.includes(` ${typed}`) ? 2 : null
  return typed.length > 1 && all.includes(typed) ? 2 : null
}
interface Sought { all: string; its: number }
const sought = new WeakMap<Offer, Sought>()
/** What it is found by, folded, and where in that what it is called itself begins: kept with it, as many stay
 * from one letter to the next. */
function soughtIn(offer: Offer): Sought {
  const had = sought.get(offer)
  if (had) return had
  const { name, kind, by, its } = offer
  const all = folded(by ?? (kind === VALUE ? name.replace(/^[:$]|^%\(/, '') : name)).replace(/^["`[]/, '')
  const found = { all, its: its ? all.length - folded(its).length : 0 }
  sought.set(offer, found)
  return found
}
const PARTS = /"(?:[^"]|"")*"|[^".]+/g
/** A name or a path of names as `engine` reads it: two texts that give the same are the same name there. */
const readOf = (text: string, engine: string): string =>
  (isStrict(engine) ? text.replace(PARTS, (part) => (part.startsWith('"') ? part : `"${readAs(part, engine)}"`)) : text.toLowerCase())
const reads = new WeakMap<Offer, string>()
function readIn(offer: Offer, engine: string): string {
  const had = reads.get(offer)
  if (had !== undefined) return had
  const read = readOf(offer.text, engine)
  reads.set(offer, read)
  return read
}
const WORD = 'SQL word'
const FUNCTION = 'function'
const byEngine = new Map<string, { offers: Offer[]; capitals: Offer[]; own: Set<string> }>()
function wordsOf(engine: string) {
  const had = byEngine.get(engine)
  if (had) return had
  const { words, functions } = wordsFor(engine)
  const said = (as: (word: string) => string) => [...words.map((word) => ({ name: as(word), text: as(word), kind: WORD })), ...functions.map((name) => ({ name: as(name), text: as(name), kind: FUNCTION }))]
  const made = { offers: said((word) => word), capitals: said((word) => word.toUpperCase()), own: new Set([...words.flatMap((word) => word.split(' ')), ...functions]) }
  byEngine.set(engine, made)
  return made
}

/** What may stand at `at`; null when that is nothing. `asked`: its reader asked for it. Else it is for a word
 * of two letters or more that is being typed at its end, or for what is behind a dot, a `:` or a `$`, and not for a
 * word that is there already. */
export function namesAt(text: Text, at: number, known: Known, asked: boolean): Offered | null {
  const { sql, engine, tokens, statements } = text
  let last = before(tokens, at)
  const its = tokens[last]
  let [from, to] = [at, at]
  if (its && its.to >= at) {
    if (its.kind === 'word') {
      [from, to] = [its.from, its.to]
      last -= 1
    } else if (its.kind !== 'other' || /\p{N}/u.test(sql[its.from] ?? '')) return null // a text, a comment, a name in quotes, a number
  } else if (its?.kind === 'comment' && its.to === at) return null
  const typed = sql.slice(from, at)
  const next = tokens[last + (typed ? 2 : 1)]
  if (!asked && (to > at || (next?.from === at && isLetter(sql[at])))) return null
  const isBehind = (sign: string, i = last, end = from) => tokens[i]?.kind === 'other' && tokens[i]?.to === end && sql[tokens[i]?.from ?? 0] === sign
  const behind = wordsBefore(text, last)
  const answer = (offers: Offer[], end = to, says?: string): Offered | null =>
    narrowed({ from, to: end, typed, offers, ...(says && { says }) }, engine, asked, { before: behind.at(-1), isWord: wordsOf(engine).own.has(typed.toLowerCase()) })

  const sign = SIGNS[engine]
  const binds = () => (sign ? [...new Set([...bindsOf(text, from), ...known.binds.filter((name) => name !== sql.slice(from, to))])] : [])
  if (isBehind(':') && (sign !== ':' || isBehind(':', last - 1, from - 1))) return null
  if (sign && sign !== '%' && isBehind(sign)) return answer(binds().map((name) => ({ name: bindIn(engine, name), text: name, kind: VALUE })))
  if (engine === 'postgres' && isBehind('(') && isBehind('%', last - 1, from - 1)) {
    return answer(binds().map((name) => ({ name: bindIn(engine, name), text: `${name})s`, kind: VALUE })), to + (/^\)s?/.exec(sql.slice(to))?.[0].length ?? 0))
  }
  if (!isBehind('.') && /[\p{N}$#@?]/u.test(sql[from - 1] ?? '')) return null

  const path: Written[] = [] // `sales`, `orders` of `sales.orders.`
  let start = from
  while (isBehind('.', last, start)) {
    const part = tokens[last - 1]
    if (!part || (part.kind !== 'word' && part.kind !== 'name') || part.to !== tokens[last]?.from || /[\p{N}$#@:]/u.test(sql[part.from - 1] ?? '')) return null
    path.unshift(writtenOf(sql, part, engine))
    start = part.from
    last -= 2
  }
  const statement = statements.find((one) => one.from <= start && start <= one.end)
  const parts = statement ? tokens.slice(Math.max(0, before(tokens, statement.from + 1)), before(tokens, statement.end) + 1).filter(({ kind }) => kind !== 'comment') : []
  const read = reading(text, parts, start, known)
  const columns = (some: readonly Column[], isPart = false): Offer[] => some.map(offerOf(engine, isPart))
  /** The tables, first those that the text names already. */
  const tables = (): { table: Table; offer: Offer }[] => {
    const all = tableOffers(known.tables, engine)
    const isNamed = tablesIn(text, all.some(({ table }) => isOwn(table)))
    const its = ({ table }: { table: Table }) => isNamed.has(keyOf(placeOfIts(table) ?? '', table.name)) || (isOwn(table) && isNamed.has(keyOf('', table.name)))
    const first = isNamed.size ? all.filter(its) : []
    return first.length ? [...first, ...all.filter((one) => !its(one))] : all
  }
  if (path.length) {
    if (!asked && !typed && isLetter(sql[at])) return null
    const [first] = path
    if (!first) return null
    const only = (what: string | undefined): Offered | null => (what ? { from, to, typed, offers: [], says: what } : null)
    const behindTable = ({ columns: some, says, wants, isMissing }: Behind): Offered | null => {
      if (wants) return { from, to, typed, offers: [], wants }
      if (some) return some.length ? answer(columns(some, true), to, says) : only(says)
      return asked && isMissing ? only(known.none) : null
    }
    if (path.length > 1) return behindTable(columnsIn(tableOf(known.tables, path, engine)))
    const source = read.here.expects ? undefined : sourcesAt(read).find(({ key }) => key === first.key)
    if (source) return behindTable(source)
    const its = tablesOf(tables(), first, start, engine)
    if (its.length) return answer(its)
    if (read.here.expects) return isOwnSchema(known.tables, first) ? answer(tables().filter(({ table }) => isOwn(table)).map(inSchema(engine))) : asked ? only(known.none) : null
    // its FROM is still to come
    return read.made.has(first.key) ? null : behindTable(columnsIn(tableOf(known.tables, path, engine)))
  }

  if (!asked && [...typed].length < LEAST) return null
  const { offers, capitals, own } = wordsOf(engine)
  const said = typed || wordBefore(text, last, own)
  const words = goingOn(said !== said.toLowerCase() && said === said.toUpperCase() ? capitals : offers, behind, folded(typed))
  if (!parts.length || parts[0]?.from === start) return answer(words)
  const names = ownNames(text, from, own)
  const all = tables().map(({ offer }) => offer)
  if (read.here.expects) return answer([...all, ...names, ...words])
  return answer([
    ...columnsOf(sourcesAt(read), engine, read.here.frame.isUsing), ...columns(known.last.filter(([name]) => IS_NAME.test(name))).map((one) => ({ ...one, kind: 'last result' })),
    ...binds().map((name) => ({ name: bindIn(engine, name), text: bindIn(engine, name), kind: VALUE })), ...names, ...words, ...all,
  ])
}
const inSchema = (engine: string) => ({ table: { name }, offer: { kind } }: { table: Table; offer: Offer }): Offer => ({ name, text: nameIn(name, engine, true), kind })
/** The tables of the schema or the lake that is `written` from `start` on. When the server would find none by
 * that, and one is called so but for its case, each table is offered with its schema as that is to be written. */
function tablesOf(tables: readonly { table: Table; offer: Offer }[], written: Written, start: number, engine: string): Offer[] {
  const near = tables.filter(({ table }) => placeOfIts(table)?.toLowerCase() === written.name.toLowerCase())
  if (!isStrict(engine)) return near.map(inSchema(engine))
  const its = near.filter(({ table }) => placeOfIts(table) === written.read)
  return its.length ? its.map(inSchema(engine)) : near.map(({ table: { name }, offer: { text, kind } }) => ({ name: text, text, kind, by: name, from: start }))
}
/** The last word of SQL up to the token `i`: who writes it in capitals wants the next one so. */
function wordBefore({ sql, tokens }: Text, i: number, own: ReadonlySet<string>): string {
  for (let at = i; at > i - 50; at -= 1) {
    const token = tokens[at]
    const word = token?.kind === 'word' ? sql.slice(token.from, token.to) : ''
    if (word && own.has(word.toLowerCase())) return word
  }
  return ''
}

/** Those that fit what is typed, the best first, each text once, and none that would say the word before it
 * once more. By itself the list stays closed over a word of the engine that is typed out (`isWord`), unless
 * a name begins so: Down is most often meant for the next line there. */
function narrowed(found: Offered, engine: string, asked: boolean, { before, isWord }: { before: string | undefined; isWord: boolean }): Offered | null {
  const typed = folded(found.typed)
  const seen = new Set<string>() // the names, as the engine reads them
  const best: Offer[][] = [[], [], []]
  for (const offer of found.offers) {
    const how = fits(offer, typed)
    if (how === null) continue
    const key = readIn(offer, engine)
    if (seen.has(key) || (before && before !== 'end' && offer.text.toLowerCase().split(' ', 1)[0] === before)) continue
    seen.add(key)
    best[how]?.push(offer)
  }
  const offers = best.flat()
  const [first] = offers
  if (!asked && isWord && ![best[0], best[1]].flat().some((offer) => offer && offer.kind !== WORD && offer.kind !== FUNCTION)) return null
  if (!first || (!asked && offers.length === 1 && best[0]?.length && first.text.toLowerCase() === found.typed.toLowerCase())) return null
  return { ...found, offers }
}
