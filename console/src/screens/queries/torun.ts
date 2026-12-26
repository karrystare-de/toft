// What a run of a box of SQL sends: the words that are picked, the statement at the cursor, or all
// of the text when it is one statement. And where in the box the word is that it was refused for:
// the server counts the lines of what it was sent.
import { computed, type ComputedRef, onBeforeUnmount, ref, shallowRef, triggerRef } from 'vue'
import type { Issue } from '../../api'
import type { At, Chosen, Part } from '../../editor/box'

/** What `SqlEditor` gives of itself. */
interface Box {
  part: () => Part | null
  sends: (part: Part) => void
  wrong: (at: At) => number | null
}

/** What a run sent, for what is refused of it later. */
export interface Sent {
  /** Undefined for a text that is saved, and runs as the revision it is. */
  sql: string | undefined
  /** What it is called, when it is a part of the text. */
  called: string | null
  /** `issue`, about it, as the box has it: its line is the box's, and its word is marked. */
  placed: (issue: Issue) => Issue
}

/** `issue` with its line moved by the `lines` that stand before what was sent, in its place and in
 * what it says first of all (`line 2: regin: ...`). */
export function movedBy(issue: Issue, lines: number): Issue {
  const { code, message, hint, at } = issue
  if (!at || !lines) return issue
  // the line it says may be another one than its place's: that of the end of a text of several lines
  const said = message.replace(/^line (\d+)(?=[:,])/, (_, line: string) => `line ${Number(line) + lines}`)
  return { code, message: said, hint, at: { ...at, line: at.line + lines } }
}

/** `text` is what `box` holds, and `whole` what runs when that is one statement and the box is not
 * there to say it: undefined for a text that is saved, and runs as the revision it is. */
export function useToRun(box: () => Box | null | undefined, text: () => string, whole: () => string | undefined) {
  const chosen = shallowRef<Chosen | null>(null)
  /** Whether what shows is what runs. In a very long text the box does not say at each step what it
   * is at: it is asked once the cursor stands still, and until then the page names no statement. */
  const sure = ref(true)
  let pause: number | undefined
  onBeforeUnmount(() => clearTimeout(pause))
  /** Take what the box says it is (`@chooses`): it is asked again each time, also when it says
   * nothing. */
  function hears(now: Chosen | null | undefined): void {
    clearTimeout(pause)
    sure.value = now !== undefined
    if (now === undefined) pause = window.setTimeout(() => hears(null), 300)
    else {
      chosen.value = now
      triggerRef(chosen)
    }
  }
  const partNow = (): Part | null => {
    const now = box()?.part()
    return now && !now.whole ? now : null
  }
  /** What would run, when it is a part of the text. */
  const part: ComputedRef<Part | null> = computed(() => {
    void [chosen.value, text()] // the box is asked again when either is another
    return partNow()
  })
  const sql: ComputedRef<string | undefined> = computed(() => {
    void [chosen.value, text()]
    return sqlNow()
  })
  /** The same at this moment: of a very long text the box does not say when it is another. */
  function sqlNow(): string | undefined {
    const [now, all] = [box()?.part(), whole()]
    return now && (!now.whole || all !== undefined) ? now.sql : all
  }

  /** Why nothing can run now: one statement does at a time. */
  function refusal(): Issue | null {
    const many = partNow()?.many ?? 1
    return many < 2 ? null : {
      code: 'ONE_STATEMENT', message: `the picked text holds ${many} statements, and one runs at a time`,
      hint: 'Pick one of them, or pick nothing: then the statement at the cursor runs.',
    }
  }
  /** What that is called, when it is a part of the text. */
  function calledNow(): string | null {
    const now = partNow()
    return now && (now.picked ? 'the picked text' : `statement ${now.no}`)
  }
  let last = 0
  /** Take what is sent now. An answer belongs to what it was asked with: once another run went out,
   * what comes back for this one has the line it had then, and marks no word. */
  function take(): Sent {
    const mine = ++last
    const all = sqlNow()
    const now = box()?.part()
    if (now) box()?.sends(now)
    const before = now && !now.whole ? now.lines[0] - 1 : 0 // lines of the text over it
    return {
      sql: all, called: calledNow(),
      placed(issue) {
        if (!issue.at) return issue
        const line = mine === last ? box()?.wrong(issue.at) : null
        return movedBy(issue, line ? line - issue.at.line : before)
      },
    }
  }
  return { hears, part, sql, sqlNow, refusal, calledNow, sure, take }
}
