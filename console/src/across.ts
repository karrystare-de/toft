// Global asks every level by itself, and says a count of each: never which, and no list of them all.
import { onBeforeUnmount, ref, watch } from 'vue'
import { failureOf, get, inLevel, warningsOf } from './api'
import { start } from './levels'

/** What each level says to `ask`, asked anew when `asked` changes (null: not at all). All at once,
 * so a busy level holds up no other; a level that can't say it all says why. */
export function useAcross(ask: (level: string, signal: AbortSignal) => Promise<string>, asked: () => string | null, pause = 0) {
  const said = ref<Record<string, string>>({})
  let mine: AbortController[] = []
  let timer: number | undefined
  function stop(): void {
    clearTimeout(timer)
    for (const one of mine) one.abort()
    mine = []
  }
  onBeforeUnmount(stop)

  async function askOne(level: string): Promise<void> {
    const one = new AbortController()
    mine.push(one)
    let text: string
    try {
      text = [await ask(level, one.signal), ...warningsOf(one.signal).map(({ message }) => message)].join(' · ')
    } catch (error) {
      text = failureOf(error).message
    }
    if (!one.signal.aborted) said.value[level] = text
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
