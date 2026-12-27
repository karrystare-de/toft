// Which names may stand at a place of a SQL text: words of its engine, the lakes' tables with their
// columns, the columns of the last result, the values that are named, and the names of the text itself.
// Only what is known is said: of a WITH, a sub-select or a table that nobody knows there are no columns.
// It reads the text no better than that needs. What may run is the server's to say.
import { folded } from '../marks'
import { BIND } from './sql'
import { bindIn, isReserved, nameIn, wordsFor } from './sqlwords'
import type { Statement } from './statements'
import type { Token } from './tokens'

export type Column = readonly [name: string, type: string]
export interface LakeTable { lake: string; name: string; columns: readonly Column[] }
/** What there is to offer besides the engine's words and the text's own names. */
export interface Known {
  tables: readonly LakeTable[]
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
}
/** The offers for the letters from `from` to `to`, `typed` being those before the cursor. */
export interface Offered { from: number; to: number; typed: string; offers: Offer[]; says?: string }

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
  frame: Frame
  part: number
  at: number
}
interface Place { frame: Frame; part: number; sees: number; expects: boolean }

const ENDS = new Set('where group order having limit offset fetch window qualify connect start for returning set into'.split(' '))
const UNITES = new Set(['union', 'intersect', 'except', 'minus'])
const NO_ALIAS = new Set([...ENDS, ...UNITES, ...'select join left right inner full cross natural on using as lateral asof positional semi anti tablesample sample pivot unpivot model partition with'.split(' ')])
const keyOf = (lake: string, name: string): string => `${lake}.${name}`.toLowerCase()
const maps = new WeakMap<readonly LakeTable[], Map<string, LakeTable>>()
function tableOf(tables: readonly LakeTable[], lake: string, name: string): { table: LakeTable; says?: string } | null {
  const all = maps.get(tables) ?? new Map(tables.map((table) => [keyOf(table.lake, table.name), table]))
  maps.set(tables, all)
  const [, its = name, version] = /^(.+)@(\d+)$/.exec(name) ?? []
  const table = all.get(keyOf(lake, its))
  // an older version of a table: nobody knows its columns, and most often they are the same
  return table ? { table, ...(version && { says: `As ${table.lake}.${table.name} is now: version ${version} may have others` }) } : null
}

/** What the statement of `parts` reads, and what is wanted at `start`, where the word at the cursor begins. */
function reading({ sql }: Text, parts: readonly Token[], start: number, known: Known): { sources: Source[]; here: Place } {
  const sources: Source[] = []
  const seen = (frame: Frame | null, at: number): number => (frame?.clause ? at : Infinity)
  const inFrame = (up: Frame | null, more: Partial<Frame> = {}): Frame =>
    ({ up, part: 0, upPart: up?.part ?? 0, sees: Infinity, selects: false, clause: '', expects: false, isTable: false, isCall: false, isUsing: false, ...more })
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
  const takes = (i: number, names: string[], first = i - 1): number => {
    const at = alias(i)
    const [lake, name] = names.length === 2 ? names : []
    const found = lake !== undefined && name !== undefined ? tableOf(known.tables, lake, name) : null
    const its = parts[at < 0 ? i - 1 : at]
    const key = at < 0 ? names.at(-1) : plainOf(sql, its)
    if (at >= 0) passes(at)
    // `o(a, b)` gives them names of its own
    if (key && its) {
      const from = parts[first]?.from ?? its.from
      const as = sql.slice(its.from, its.to)
      sources.push({
        key: key.toLowerCase(), as, path: at < 0 ? sql.slice(from, its.to) : as, columns: at >= 0 && isSign(at + 1, '(') ? null : found?.table.columns ?? null, says: found?.says,
        frame, part: frame.part, at: from,
      })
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
      if (frame.clause === 'with') frame.expects = false
      else {
        const [names, first] = [[plainOf(sql, parts[i])], i]
        while (isSign(i + 1, '.') && isJoined(i + 1) && isName(i + 2) && isJoined(i + 2)) names.push(plainOf(sql, parts[i += 2]))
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
  return { sources, here: here ?? placeOf(frame, frame.clause !== 'with' && frame.expects) }
  function plainOf(text: string, token: Token | undefined): string { return token ? nameOf(text, token) : '' }
}
/** A name as it is called, without its quotes. */
const nameOf = (sql: string, { kind, from, to }: Token): string => {
  const text = sql.slice(from, to)
  return kind === 'name' ? text.slice(1, -1).replaceAll('""', '"') : text
}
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
  for (const { columns } of sources) for (const [name] of columns ?? []) has.set(name.toLowerCase(), (has.get(name.toLowerCase()) ?? 0) + 1)
  const isShared = (name: string) => (has.get(name.toLowerCase()) ?? 0) > 1
  if (isUsing) return sources.flatMap(({ columns }) => (columns ?? []).filter(([name]) => isShared(name)).map(offerOf(engine)))
  return sources.flatMap((source) => {
    const of = sources.some((other) => other !== source && other.key === source.key) ? source.path : source.as
    return (source.columns ?? []).map((column) => {
      const [name, kind] = column
      return isShared(name) ? { name: `${of}.${name}`, text: `${of}.${nameIn(name, engine, true)}`, kind, by: name } : offerOf(engine)(column)
    })
  })
}
/** The `lake.table`s that the text names, but for the one at `but`. */
function tablesIn({ sql, tokens }: Text, but: number): Set<string> {
  const found = new Set<string>()
  tokens.forEach((token, i) => {
    const [dot, lake] = [tokens[i - 1], tokens[i - 2]]
    if (token.from === but || dot?.to !== token.from || lake?.to !== dot.from || sql[dot.from] !== '.' || dot.kind !== 'other') return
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
const VALUE = 'value'
/** A result calls a column that has no name by what it computes: `COUNT(*)`. */
const IS_NAME = /^[\p{L}_][\p{L}\p{M}\p{N}_$#]*(?: [\p{L}\p{M}\p{N}_$#]+)*$/u

/** The `:day` or `%(day)s` of the text, but for the one that `but` is in. */
function bindsOf({ sql, engine, tokens }: Text, but: number): string[] {
  const found = new Set<string>()
  for (const { kind, from } of tokens) {
    if (kind !== 'other' || (sql[from] !== ':' && sql[from] !== '%')) continue
    BIND.lastIndex = from
    const [text] = BIND.exec(sql) ?? []
    if (text && (but <= from || but > from + text.length) && text.startsWith('%') === (engine === 'postgres')) found.add(text.replace(/^:|^%\(|\)s$/g, ''))
  }
  return [...found]
}
const hasBinds = (engine: string): boolean => engine === 'oracle' || engine === 'postgres' || engine === 'sqlite'

/** The names that the text has, but for the word at `but`, the engine's own words and an alias of one letter. */
function ownNames({ sql, engine, tokens }: Text, but: number, own: ReadonlySet<string>): Offer[] {
  const found = new Map<string, Offer>()
  for (const token of tokens) {
    if ((token.kind !== 'word' && token.kind !== 'name') || token.from === but || token.to - token.from < 2) continue
    const text = sql.slice(token.from, token.to)
    const sign = sql[token.from - 1]
    const low = text.toLowerCase()
    if (found.has(low) || (token.kind === 'word' && (own.has(low) || isReserved(low, engine) || /[\p{N}$#@:]/u.test(sign ?? '') || (sign === '(' && sql[token.from - 2] === '%')))) continue
    if (token.kind === 'name' && (token.to - token.from < 4 || !/["`\]]$/.test(text))) continue
    found.set(low, { name: text, text, kind: 'in the text' })
  }
  return [...found.values()]
}

/** How well `offer` begins with or holds what is `typed` (`folded`): 0 is best; null when it doesn't. One
 * letter is in nearly all names, so it finds only what begins with it; and a word of SQL is found by the
 * start of a word alone. */
function fits({ name, text, kind, by }: Offer, typed: string): number | null {
  if (!typed) return 1
  const all = folded(by ?? (kind === VALUE ? name.replace(/^:|^%\(/, '') : name)).replace(/^["`[]/, '')
  if (all === typed || text === typed) return 0
  if (all.startsWith(typed) || (kind === LAKE_TABLE && all.slice(all.indexOf('.') + 1).startsWith(typed))) return 1
  if (kind === WORD || kind === FUNCTION) return all.includes(` ${typed}`) ? 2 : null
  return typed.length > 1 && all.includes(typed) ? 2 : null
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
 * of two letters or more that is being typed at its end, or for what is behind a dot or a `:`, and not for a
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
    narrowed({ from, to: end, typed, offers, ...(says && { says }) }, asked, { before: behind.at(-1), isWord: wordsOf(engine).own.has(typed.toLowerCase()) })

  const binds = () => (hasBinds(engine) ? [...new Set([...bindsOf(text, from), ...known.binds.filter((name) => name !== sql.slice(from, to))])] : [])
  if (isBehind(':')) {
    if (engine === 'postgres' || isBehind(':', last - 1, from - 1)) return null
    return answer(binds().map((name) => ({ name: `:${name}`, text: name, kind: VALUE })))
  }
  if (engine === 'postgres' && isBehind('(') && isBehind('%', last - 1, from - 1)) {
    return answer(binds().map((name) => ({ name: bindIn(engine, name), text: `${name})s`, kind: VALUE })), to + (/^\)s?/.exec(sql.slice(to))?.[0].length ?? 0))
  }
  if (!isBehind('.') && /[\p{N}$#@?]/u.test(sql[from - 1] ?? '')) return null

  const path: string[] = [] // `sales`, `orders` of `sales.orders.`
  let start = from
  while (isBehind('.', last, start)) {
    const part = tokens[last - 1]
    if (!part || (part.kind !== 'word' && part.kind !== 'name') || part.to !== tokens[last]?.from || /[\p{N}$#@:]/u.test(sql[part.from - 1] ?? '')) return null
    path.unshift(nameOf(sql, part))
    start = part.from
    last -= 2
  }
  const statement = statements.find((one) => one.from <= start && start <= one.end)
  const parts = statement ? tokens.slice(Math.max(0, before(tokens, statement.from + 1)), before(tokens, statement.end) + 1).filter(({ kind }) => kind !== 'comment') : []
  const read = reading(text, parts, start, known)
  const columns = (some: readonly Column[], isPart = false): Offer[] => some.map(offerOf(engine, isPart))
  const isNamed = tablesIn(text, from)
  /** The lakes' tables, first those that the text names already. */
  const lakes = isNamed.size ? [true, false].flatMap((is) => known.tables.filter(({ lake, name }) => isNamed.has(keyOf(lake, name)) === is)) : known.tables
  if (path.length) {
    if (!asked && !typed && isLetter(sql[at])) return null
    const [first = '', second] = path
    if (second !== undefined) {
      const found = path.length === 2 ? tableOf(known.tables, first, second) : null
      return found && answer(columns(found.table.columns, true), to, found.says)
    }
    const source = read.here.expects ? undefined : sourcesAt(read).find(({ key }) => key === first.toLowerCase())
    if (source) return source.columns && answer(columns(source.columns, true), to, source.says)
    return answer(lakes.filter(({ lake }) => lake.toLowerCase() === first.toLowerCase()).map(({ name }) => ({ name, text: nameIn(name, engine, true), kind: LAKE_TABLE })))
  }

  if (!asked && [...typed].length < LEAST) return null
  const { offers, capitals, own } = wordsOf(engine)
  const said = typed || wordBefore(text, last, own)
  const words = goingOn(said !== said.toLowerCase() && said === said.toUpperCase() ? capitals : offers, behind, folded(typed))
  if (!parts.length || parts[0]?.from === start) return answer(words)
  const names = ownNames(text, from, own)
  const tables = lakes.map(({ lake, name }) => ({ name: `${lake}.${name}`, text: `${nameIn(lake, engine)}.${nameIn(name, engine, true)}`, kind: LAKE_TABLE }))
  if (read.here.expects) return answer([...tables, ...names, ...words])
  return answer([
    ...columnsOf(sourcesAt(read), engine, read.here.frame.isUsing), ...columns(known.last.filter(([name]) => IS_NAME.test(name))).map((one) => ({ ...one, kind: 'last result' })),
    ...binds().map((name) => ({ name: bindIn(engine, name), text: bindIn(engine, name), kind: VALUE })), ...names, ...words, ...tables,
  ])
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
function narrowed(found: Offered, asked: boolean, { before, isWord }: { before: string | undefined; isWord: boolean }): Offered | null {
  const typed = folded(found.typed)
  const seen = new Set<string>()
  const best: Offer[][] = [[], [], []]
  for (const offer of found.offers) {
    const how = fits(offer, typed)
    if (how === null) continue
    const key = offer.text.toLowerCase()
    if (seen.has(key) || (before && before !== 'end' && key.split(' ', 1)[0] === before)) continue
    seen.add(key)
    best[how]?.push(offer)
  }
  const offers = best.flat()
  const [first] = offers
  if (!asked && isWord && ![best[0], best[1]].flat().some((offer) => offer && offer.kind !== WORD && offer.kind !== FUNCTION)) return null
  if (!first || (!asked && offers.length === 1 && best[0]?.length && first.text.toLowerCase() === found.typed.toLowerCase())) return null
  return { ...found, offers }
}
