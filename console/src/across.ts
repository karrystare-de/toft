// Global asks every level by itself, and says a count of each: never which, and no list of them all.
import { onBeforeUnmount, ref, watch } from 'vue'
import { failureOf, get, inLevel, warningsOf } from './api'
import { start } from './levels'
import { failingHere } from './poll'

/** What to ask of a level, for a line about it. It may `say` what it knows while the rest comes. */
export type CountLevel = (level: string, signal: AbortSignal, say: (text: string) => void) => Promise<string>

/** What each level says to `ask`, asked anew when `asked` changes (null: not at all). All at once,
 * so a busy level holds up no other. Why a level can't say it, or not all of it, is in the server's words, which may
 * name what it holds (a lake, say): here it says that its page has them, or that it is busy, and the shell's **Try
 * again** asks it once more. */
export function useAcross(ask: CountLevel, asked: () => string | null, pause = 0) {
  const said = ref<Record<string, string>>({})
  let mine: AbortController[] = []
  let failed: object[] = []
  let timer: number | undefined
  function stop(): void {
    clearTimeout(timer)
    for (const one of mine) one.abort()
    for (const one of failed) failingHere.delete(one)
    mine = []
    failed = []
  }
  onBeforeUnmount(stop)

  async function askOne(level: string): Promise<void> {
    const one = new AbortController()
    mine.push(one)
    let text: string
    const say = (now: string) => { if (!one.signal.aborted) said.value[level] = now }
    try {
      text = await ask(level, one.signal, say)
      if (warningsOf(one.signal).length) text += ' · maybe not all: its page says why'
    } catch (error) {
      const failure = failureOf(error)
      // by the time its page is open it may not be busy any more
      text = failure.code === 'LEVEL_BUSY' ? 'busy now' : failure.level === null ? failure.message : 'can’t say now: its page says why'
      if (failure.passing && !one.signal.aborted) {
        failed.push(one)
        failingHere.set(one, { failure, now: () => { failingHere.delete(one); say('…'); return askOne(level) } })
      }
    }
    say(text)
  }
  watch(asked, (now) => {
    stop()
    said.value = {}
    if (now === null) return
    const all = () => { for (const { name } of start.value?.levels ?? []) void askOne(name) }
    if (pause) timer = window.setTimeout(all, pause)
    else all()
  }, { immediate: true })
  return said
}

/** How many artifacts of `level` match `text`: its own only, so that personal's count once. */
export async function countMatches(level: string, text: string, signal: AbortSignal): Promise<string> {
  const { artifacts, more } = await get<{ artifacts: number; more: boolean }>(
    inLevel(level, 'search', 'matches'), { text, part: true, level: level === 'personal' ? 'personal' : 'tenant' }, signal,
  )
  return `${artifacts}${more ? ' or more' : ''} match${artifacts === 1 ? '' : 'es'}`
}
