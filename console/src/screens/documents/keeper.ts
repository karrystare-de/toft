// What keeps the text of a document while it is written. It outlives the page of the document: a
// text that is not kept yet is sent until it is, wherever the reader went.
//
// It has one request on its way at a time, and each says who writes (`writer`: new for every
// keeper, and only in this page's memory, so a copied tab is another one), in which order
// (`number`), and which text it was made from (`base`). So `docs` can tell a text that comes late
// from a newer one, and never puts one page's in place of another's (plugins/docs/README.md).
//
// A document that is open twice, on both sides or in its log and on its own, has one keeper and is one
// text: what is typed on one side is on the other with that letter, and is sent once.
//
// Nothing here puts a text in the editor in place of one that is not kept: when another was
// written meanwhile, this one becomes a version of its own, and the writer says which goes on.
// What toft changes itself is no other text: the title of what this one links to, or the lines
// carried over into a daily log. `docs` puts that in the text as it takes it, and the editor shows
// it once nothing was typed since.
import { shallowReactive } from 'vue'
import { Failure, failureOf, get, inLevel, type Issue, post } from '../../api'
import { awayFrom, tellFailure, whyIn } from '../../notices'
import type { Typed } from '../../editor/exact'
import type { Spot } from '../../editor/starts'
import { failing } from '../../poll'
import { atClose, bytesOf, type Closing, inTime, isNotRun, pauseAfter } from '../../sending'
import { type Piece, pieceOf } from './piece'
import type { Aside, Document, Drafted, Made, Saved, Unplaced } from './shapes'

const DRAFT_AFTER = 2000 // ms after the first letter that is not sent yet
const PACE = 10 // a draft that takes a second is sent every ten: at most a tenth of the time
const SLOWEST = 15_000

/** What the next try would be told again, with the same text. */
const SAME_AGAIN = new Set(['TEXT_TOO_LARGE', 'INVALID_PARAMS', 'INVALID_REQUEST', 'HOLDS_LINK'])
const NOT_KEPT: Issue = {
  code: 'TEXT_NOT_KEPT',
  message: 'the document did not take this text',
  hint: 'Copy it, and reload the page.',
}
const ELSEWHERE: Issue = {
  code: 'WRITTEN_ELSEWHERE',
  message: 'the document was changed elsewhere meanwhile',
  hint: 'Both texts are kept as versions: compare them, and choose which one goes on.',
}

/** A line became a task as somebody changed it so that nobody can tell which it is by now. */
const unplacedIs = (links: readonly string[]): Issue => ({
  code: 'LINE_NOT_KNOWN',
  message: `${links.length === 1 ? 'a line that became a task has no link to it' : 'lines that became tasks have no links to them'}: `
    + 'the text was changed meanwhile, and toft can’t tell which line it is by now',
  hint: `Type ${links.join(' and ')} behind ${links.length === 1 ? 'the line' : 'the lines'}.`,
})

/** An editor, as far as its text goes. */
export interface Editing {
  text: () => string
  show: (text: string) => void
  /** Do the change that another one with the same text made. */
  echo?: (made: Typed) => void
  /** Where its cursor is. */
  spot?: () => Spot
}
export interface State {
  /** Of its document: another once `keepAsNew` made one. */
  id: string
  /** Whether all it had is kept, or let go, after the last page of it was left. */
  ended: boolean
  /** `typing`: some of it is not sent yet. `apart`: another text was written meanwhile. */
  phase: 'kept' | 'typing' | 'sending' | 'failing' | 'apart'
  /** Why it is not kept (while two are `apart`: what was typed since is not); or, of one that is,
   * why no version of it is. */
  failure: Failure | null
  /** Whether it is sent again only once it is another text: this one would be refused again. */
  stuck: boolean
  /** Whether something typed last is in the page alone: the editor broke before it had it. */
  untaken: boolean
  /** The versions that hold this text and the other one. */
  apart: Aside | null
  /** When the document last took a text from here. */
  keptAt: number | null
  /** Whether the text that shows was written somewhere else. */
  elsewhere: boolean
  /** How often a rename changed a name in the text while it was here. */
  renames: number
  /** How often lines were carried over into what was typed, in a daily log, or taken out of it;
   * and, for the last time, which edit of the document that text was made from. */
  carries: number
  carriesSince: number
  /** The document's latest version, and whether its text is not in one yet. */
  latest: number
  draft: boolean
}
export interface Keeper extends Closing {
  /** New for each: what tells its texts from another page's. */
  readonly writer: string
  readonly state: State
  readonly level: string
  readonly id: string
  /** The text, also while no page shows it. */
  text: () => string
  /** What the document was as it last said so to any page, but for its text: what another page of it goes by
   * until it has its own answer. */
  about: () => Document
  /** Where the cursor is in it, or was as its last editor closed. */
  spot: () => Spot | null
  /** How often the writer changed it, for who asks whether they did since. */
  changes: () => number
  /** Which change of the text it knows (`edit`), to ask for a later one only. */
  edit: () => number
  /** Whether its text here is the one that the document has at that edit, and nothing was typed since. */
  isAt: (edit: number) => boolean
  /** An editor shows the text, from now on what is typed in another one too. */
  attach: (editor: Editing) => void
  /** `page` is there, its editor in a moment: this goes on, and doesn't end. */
  stay: (page: object) => void
  /** The writer changed the text, in the editor `by`: the others do what was `made` there. */
  typed: (by?: Editing, made?: Typed) => void
  /** The editor `by` holds not all that was typed in it; or, after that, it does. */
  missed: (is: boolean, by: Editing | undefined) => void
  /** What the document is now: its text is shown if it is a newer one, and nothing here waits.
   * True when it took the place of the one in the editor, and it says more than another title
   * in its links (`State.renames`). */
  seen: (now: Document) => boolean
  /** Have all there is kept, in a version; it throws a `Failure` when that can't be. */
  flush: () => Promise<void>
  keepVersion: (name?: string) => Promise<Saved>
  /** Of two texts that were written at once, go on with this one, or the other. It gives the version
   * that the one left behind is, for the Undo: `takeVersion` goes on with that. */
  takeMine: () => Promise<number>
  takeTheirs: () => Promise<number>
  takeVersion: (version: number) => Promise<void>
  /** Go on as the text of a new document, and what is typed while that is made too; its id.
   * `besides`: what else it is given, as `docs.new` takes it. */
  keepAsNew: (title: string, kind: string, besides?: object) => Promise<string>
  /** The page or the editor `by` is gone. After the last one, or with none said: keep a version, and end
   * once all is kept. */
  leave: (by?: object) => void
  /** Let the text go. */
  drop: () => void
  ended: () => boolean
}

/** All there are: of a page that is open, or whose text is not kept yet. */
export const keepers = new Set<Keeper>()
/** The one of a document that is open already, or that a page left with a text that is not kept yet. */
export const findKeeper = (level: string, id: string): Keeper | undefined =>
  [...keepers].find((one) => one.level === level && one.id === id)
/** Have a document take what is typed of it here, before a change by one who has no keeper of it. */
export async function flushed(level: string, id: string): Promise<void> {
  await findKeeper(level, id)?.flush()
}

interface Keeping {
  level: string
  document: Document
  /** Seconds without a change after which a version is kept. */
  versionAfter: () => number
}
export function keepText({ level, document: first, versionAfter }: Keeping): Keeper {
  const writer = crypto.randomUUID()
  const state = shallowReactive<State>({
    id: first.id, ended: false, elsewhere: false,
    phase: 'kept', failure: null, stuck: false, untaken: false, apart: null, keptAt: null, renames: 0, carries: 0, carriesSince: 0, latest: first.latest, draft: first.draft,
  })
  let about: Document = { ...first, text: null }
  let spot: Spot | null = null // where the cursor was in the last editor that closed
  const open = new Map<object, Editing | null>() // the pages and the editors of it
  let editor: Editing | null = null // the one that was typed in last
  const untaken = new Set<Editing>() // the ones that hold not all that was typed in them
  const behind = new Set<Editing>() // and those that broke as they were to show what this holds
  let last = first.text ?? '' // the text, while no editor has it, or the one that had it is behind
  let known = { text: last, edit: first.edit } // what the document held when it last said so
  // The edit of the document that the text here was made from. It has all that toft changed in the
  // text until then, and nothing it changed later: that came as more was typed (`baseOf`).
  let from = first.edit
  let maybe: string | null = null // what was sent since, with no word on whether it came
  let aside: string | null = null // the text that is a version of its own already
  let number = 0
  // Each change of the text here has a number. Only an answer that says a text is kept, in the
  // document or beside it, makes its number the last one kept.
  let typedNo = 0
  let sentNo = 0
  let keptNo = 0
  let toldNo = -1 // of the text the closing page sent, until this sends again
  let changedAt = 0 // when the first letter came that is not sent yet
  let typedAt = 0
  let owed = false // whether what was typed here is in no version yet
  let left = false
  let tries = 0
  let pace = DRAFT_AFTER
  let turns = 0 // that are being done, or wait for one that is
  let queue: Promise<unknown> = Promise.resolve()
  let timer: number | undefined

  const text = () => (editor && !behind.has(editor) ? editor.text() : last)
  const isChanged = () => typedNo !== keptNo
  /** The text to send now, and its number. */
  const taken = (): [its: string, no: number] => {
    toldNo = -1
    return [text(), (sentNo = typedNo)]
  }
  const at = (...path: string[]) => inLevel(level, 'documents', state.id, ...path)

  /** Ask the server: to do `what`, or with no `body` to say what the document is. */
  const asked = <T>(what: string, body?: object, path = at(what)): Promise<T> => inTime(
    (signal) => (body ? post<T>(path, body, { signal }) : get<T>(at(), {}, signal)),
    (failure) => { Object.assign(state, { phase: 'failing', failure }) },
  )
  /** The edit a text was made from: `docs` puts in it what toft changed since, and refuses it
   * when someone else wrote since. Whatever is sent says this one, and no other. */
  const baseOf = (its: string) => (its === known.text ? known.edit : from)
  /** The text here is the document's as it is now, or made from it. */
  function follows(now: { edit: number; latest: number; draft?: boolean }, its: string) {
    knows(now, its)
    from = now.edit
  }
  function knows(now: { edit: number; latest: number; draft?: boolean }, its: string) {
    known = { text: its, edit: now.edit }
    maybe = null
    Object.assign(state, { latest: now.latest, draft: now.draft ?? false })
  }
  /** `its`, the text of the change `no`, was taken as made from `base`; what the document has of
   * it, which differs when toft changed something in it. The editor shows that, but not when more
   * was typed since: what is typed there is still made from the edit before it. */
  function takes(said: { edit: number; latest: number; draft?: boolean; text?: string; renamed?: boolean } & Unplaced, its: string, no: number, base: number): string {
    const now = said.text ?? its
    if (said.unplaced?.length) tellFailure(unplacedIs(said.unplaced), undefined, awayFrom(level, 'a line that became a task has no link to it.', whyIn(level)))
    if (said.text === undefined ? base === from : typedNo === no) from = said.edit
    knows(said, now)
    if (said.text !== undefined && typedNo === no) {
      state.carriesSince = base
      shows(now, said.renamed ? 'renames' : 'carries')
    }
    return now
  }
  function show(its: string) {
    last = its
    for (const one of open.values()) if (one) goesTo(one, () => its)
  }
  /** `one` does what was `made` in another editor, so its cursor and its undo stay with their words; or, with
   * nothing said, or when that breaks it, it is given the whole text. A fault of that editor is its own: nobody
   * else hears less for it, and what can't be shown there is said. */
  function goesTo(one: Editing, its: () => string, made?: Typed) {
    if (made && one.echo && !behind.has(one)) {
      try {
        return one.echo(made)
      } catch (error) {
        console.error(error)
      }
    }
    try {
      one.show(its())
      behind.delete(one)
    } catch (error) {
      console.error(error)
      behind.add(one)
    }
    tellsUntaken()
  }
  function tellsUntaken() { state.untaken = [...untaken, ...behind].some((one) => open.has(one)) }
  /** The editor has the text the document has after a change that toft made in it. */
  function shows(its: string, why: 'renames' | 'carries') {
    show(its)
    state[why] += 1
  }

  /** Have the document take `its`, by the operation `what`; its answer, and the edit it was sent as
   * made from. */
  async function take<T extends { kept: boolean; edit: number }>(what: string, its: string, more: object = {}): Promise<[T, base: number]> {
    for (let i = 0; i < 3; i += 1) {
      number += 1
      if (its !== known.text) maybe = its
      const base = baseOf(its)
      try {
        const said = await asked<T>(what, { ...more, text: its, base, writer, number })
        if (said.kept) {
          state.keptAt = Date.now()
          return [said, base]
        }
      } catch (error) {
        if ((error as Failure).code !== 'DRAFT_STALE') throw error
      }
      await catchUp(its)
    }
    throw new Failure(NOT_KEPT)
  }
  /** Another text came before `its`. When it is only the one this was made from, written again,
   * or this one itself, this goes on from it. Else both are kept, and the writer chooses. */
  async function catchUp(its: string) {
    const now = await asked<Document>('')
    const theirs = now.text ?? ''
    // the text it knows may hold what toft changed, which the one here was not made from
    if (![from === known.edit ? known.text : null, maybe, its].includes(theirs)) {
      await setAside(its)
      throw new Failure(ELSEWHERE)
    }
    follows(now, theirs)
  }
  async function setAside(its: string) {
    const apart = await asked<Aside>('aside', { text: its })
    Object.assign(state, { apart, latest: Math.max(apart.mine, apart.theirs), draft: false })
    aside = its
  }

  /** Do `work` after what is being done, so no older text can come after a newer one. */
  function inTurn<T>(work: () => Promise<T>): Promise<T> {
    clearTimeout(timer)
    turns += 1
    const turn = queue.then(work).finally(() => {
      turns -= 1
      if (!turns) rest()
    })
    queue = turn.catch(() => {})
    return turn
  }

  /** Send the text there is now, and keep a version of it: when one is `owed`, or when `asked` for.
   * While two are apart it is kept beside the other one. */
  function send(version: 'none' | 'owed' | 'asked', name?: string): Promise<Saved | undefined> {
    return inTurn(async () => {
      const [its, no] = taken()
      if (state.apart) {
        await beside(its, no)
        if (left || version === 'none') return undefined
        throw new Failure(ELSEWHERE) // no version can be the document's until one is chosen
      }
      if (state.phase !== 'failing') state.phase = 'sending'
      try {
        const saved = await sent(its, no, version, name)
        Object.assign(state, { phase: 'kept', failure: null, stuck: false })
        tries = 0
        return saved
      } catch (error) {
        const failure = failureOf(error)
        if (failure.code === ELSEWHERE.code) { // it is kept beside the other one
          keptNo = no
          Object.assign(state, { failure: null, stuck: false })
          tries = 0
        } else if (keptNo !== no || isNotRun(failure)) {
          Object.assign(state, { phase: 'failing', failure, stuck: SAME_AGAIN.has(failure.code) })
          tries += 1
        } else {
          state.phase = 'kept'
          if (version === 'owed') { // each try would be a failed run
            owed = false
            state.failure = failure
            if (left) tellFailure({ ...named(failure, 'has no version of what was typed last, only a draft'), code: failure.code }, undefined, awayFrom(level, 'what was typed last has no version, only a draft.', whyIn(level)))
          }
        }
        throw failure
      }
    })
  }
  async function sent(its: string, no: number, version: 'none' | 'owed' | 'asked', name?: string): Promise<Saved | undefined> {
    if (its === known.text) from = known.edit
    if (its !== known.text || maybe !== null) {
      const began = performance.now()
      const [said, base] = await take<Drafted>('draft', its)
      its = takes(said, its, no, base)
      pace = Math.min(Math.max(DRAFT_AFTER, PACE * (performance.now() - began)), SLOWEST)
      owed = said.draft
    }
    keptNo = no
    if (version === 'none' || (version === 'owed' && !owed)) return undefined
    const [saved, base] = await take<Saved>('save', its, name ? { name } : {})
    takes({ ...saved, latest: saved.version }, its, no, base)
    owed = false
    return saved
  }
  /** Keep what was typed on, while the writer has yet to choose, beside the other one as well. */
  async function beside(its: string, no: number) {
    try {
      if (its !== aside) await setAside(its)
    } catch (error) {
      const failure = failureOf(error)
      // any other failure is a run, and the next try would be one more
      Object.assign(state, { failure, stuck: !isNotRun(failure) })
      tries += 1
      throw failure
    }
    keptNo = no
    Object.assign(state, { failure: null, stuck: false })
    tries = 0
  }

  /** Nothing is on its way: say how things stand, and when the next thing is due. */
  function rest() {
    clearTimeout(timer)
    if (state.ended) return
    const after = (ms: number, version: 'none' | 'owed') => {
      timer = window.setTimeout(() => void send(version).catch(() => {}), Math.max(ms, 0))
    }
    failing.delete(me)
    const isUnkept = state.apart ? isChanged() && text() !== aside : state.phase === 'failing'
    if (left && isUnkept && state.failure) {
      const on = awayFrom(level, 'a document does not have what was typed last.', whyIn(level))
      failing.set(me, { failure: new Failure(named(state.failure, 'does not have what was typed last')), on, now: me.again })
    }
    if (state.apart) {
      state.phase = 'apart'
      if (!isUnkept) {
        state.failure = null
        if (left) leaveApart(state.apart)
      } else if (!state.stuck) after(state.failure ? pauseAfter(tries) : left ? 0 : changedAt + SLOWEST - Date.now(), 'none')
    } else if (state.phase === 'failing') {
      if (!state.stuck) after(pauseAfter(tries), left || !isChanged() ? 'owed' : 'none')
    } else if (isChanged()) {
      state.phase = 'typing'
      after(left ? 0 : changedAt + pace - Date.now(), left ? 'owed' : 'none')
    } else {
      state.phase = 'kept'
      if (owed) after(left ? 0 : typedAt + 1000 * versionAfter() - Date.now(), 'owed')
      else if (left) me.drop()
    }
  }
  /** Nobody is there to choose: the document keeps the other text, and this one its version. */
  function leaveApart({ mine, theirs }: Aside) {
    tellFailure({
      code: ELSEWHERE.code,
      message: `“${about.title}” was changed elsewhere meanwhile: your text is its version ${mine}, and it goes on with the other one, version ${theirs}`,
      hint: 'Open it to compare the two, or to bring yours back.',
    }, undefined, awayFrom(level, 'a document was changed elsewhere meanwhile, and goes on with that text. Yours is kept as a version of it.'))
    me.drop()
  }
  /** The document has another text now, which the editor shows. */
  function goesWith(now: Document) {
    follows(now, now.text ?? '')
    show(known.text)
  }
  /** The document has the text of the change `no`, and its page goes on from there. */
  function goesOn(no: number) {
    keptNo = no
    owed = false
    aside = null
    tries = 0
    Object.assign(state, { phase: 'kept', failure: null, stuck: false, apart: null })
  }
  const named = (failure: Failure | null, what: string): Issue =>
    ({ code: failure?.code ?? '', message: `“${about.title}” ${what}: ${failure?.message}`, hint: failure?.hint, level })

  const me: Keeper = {
    writer, state, level, text,
    about: () => about,
    spot: () => editor?.spot?.() ?? spot,
    get id() { return state.id },
    ended: () => state.ended,
    changes: () => typedNo,
    edit: () => known.edit,
    isAt: (edit) => known.edit === edit && known.text === text(),
    leftAt: () => at('left'),
    attach(given) {
      open.set(given, given)
      left = false
      if (given.text() !== text()) goesTo(given, text) // it was typed on as this one opened
      editor ??= given
      if (!turns) rest()
    },
    stay(page) {
      open.set(page, null)
      left = false
      if (!turns) rest()
    },
    typed(by, made) {
      // its text is an older one: kept, it would take away what the other sides have. It gets the text again, and
      // takes letters once it has that; until then it is said that it doesn't
      if (by && behind.has(by)) return goesTo(by, text)
      if (by) editor = by
      // it counts before the other sides hear of it: one of them may break, and it is to be kept all the same
      typedAt = Date.now()
      if (typedNo === sentNo) changedAt = typedAt
      const isWaiting = isChanged() && !state.stuck
      typedNo += 1
      if (!isWaiting) { // else it is on its way already
        state.stuck = false
        if (!turns) rest()
      }
      if (by) for (const one of open.values()) if (one && one !== by) goesTo(one, () => by.text(), made)
    },
    missed(is, by) {
      if (!by) return
      if (is) untaken.add(by)
      else untaken.delete(by)
      tellsUntaken()
    },
    seen(now) {
      if (now.id !== state.id) return false // it goes on as a new one
      about = { ...now, text: null }
      if (now.text === null || now.edit <= known.edit || turns || isChanged() || maybe !== null || state.apart) return false
      const isOther = now.text !== known.text
      follows(now, now.text)
      if (!isOther) return false
      owed = false
      if (now.renamed) {
        shows(now.text, 'renames')
        return false
      }
      show(now.text)
      return true
    },
    async flush() { await send('owed') },
    keepVersion: async (name) => (await send('asked', name)) as Saved,
    async again() {
      state.stuck = false
      await send(left ? 'owed' : 'none')
    },
    takeMine: () => inTurn(async () => {
      const [its, no] = taken()
      const saved = await asked<Saved>('save', { text: its })
      const behind = state.apart?.theirs ?? 0
      follows({ edit: saved.edit, latest: saved.version }, its)
      goesOn(no)
      state.keptAt = Date.now()
      return behind
    }),
    takeTheirs: () => inTurn(async () => {
      for (;;) {
        const [its, no] = taken()
        if (its !== aside) await setAside(its)
        keptNo = no
        const now = await asked<Document>('')
        if (typedNo !== no) continue // more was typed meanwhile
        const behind = state.apart?.mine ?? 0
        goesWith(now)
        goesOn(no)
        return behind
      }
    }),
    async takeVersion(version) {
      await me.flush()
      await inTurn(async () => {
        const [, no] = taken()
        await asked<Saved>('save', { from_version: version })
        goesWith(await asked<Document>(''))
        goesOn(no)
      })
    },
    keepAsNew: (called, kind, besides) => inTurn(async () => {
      const [its, no] = taken()
      const made = await asked<Made>('new', { title: called, kind, text: its, ...besides }, inLevel(level, 'documents', 'new'))
      state.id = made.id
      // a document of this level that can be written: whatever the one before it was
      about = {
        ...about, tags: [], fields: {}, description: null, place: null, ...besides, id: made.id, title: made.title, kind,
        level: level === 'personal' ? 'personal' : 'tenant', read_only: false, status: 'active', restore_by: null,
      }
      follows({ edit: made.edit, latest: made.version }, its)
      goesOn(no)
      state.keptAt = Date.now()
      return made.id
    }),
    leave(by) {
      if (left) return
      last = text()
      if (by) spot = open.get(by)?.spot?.() ?? spot
      if (by) open.delete(by)
      else open.clear()
      if (!by || by === editor) editor = [...open.values()].find((one) => one) ?? null
      tellsUntaken()
      if (open.size) return
      left = true
      if (!turns) rest()
    },
    drop() {
      state.ended = true
      clearTimeout(timer)
      failing.delete(me)
      keepers.delete(me)
      atClose(me, false)
    },
    hurry() {
      if (isChanged() && !turns && state.phase === 'typing') void send('none').catch(() => {})
    },
    goOn() {
      if (state.failure && isNotRun(state.failure) && !state.stuck && !turns) void me.again().catch(() => {})
    },
    closing(room) {
      const its = text()
      const isKept = state.apart ? its === aside : its === known.text && maybe === null
      if (isKept) return { body: owed && !state.apart ? {} : null, safe: true }
      const writing = { writer, number: number + 1 }
      const fits = (body: object) => bytesOf(body) <= room
      const safe = state.phase !== 'failing' && !tries // the last that was sent came through
      const whole = { ...writing, base: baseOf(its), text: its }
      if (its.length <= room && fits(whole)) return { body: whole, safe }
      if (state.apart) return { body: null, safe: false }
      const pieces: Piece[] = [...new Set([known.text, maybe ?? known.text])].map((old) => pieceOf(old, its))
      // made from the text they name, but for what toft changed in that and not in the one here
      const parts = { ...writing, ...(from === known.edit ? {} : { base: from }), pieces }
      return fits(parts) ? { body: parts, safe } : { body: null, safe: false }
    },
    closed() {
      number += 1
      toldNo = typedNo
      if (text() !== known.text) maybe = text() // it may have come, or not
    },
    told: () => toldNo === typedNo,
    waits: isChanged,
    fails: () => state.phase === 'failing' || state.untaken,
  }
  keepers.add(me)
  atClose(me, true)
  return me
}
