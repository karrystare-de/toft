// For what the browser asks the console's address for by itself, as soon as it has the address: a
// picture, a frame. The browser sends the cookie with it, asks nobody for a proof, and shows what
// comes; a frame's page even runs beside this one, at the same address. So the address is given only
// once the console has proved itself, and it has to do so once more when the thing is there. Between
// the two nobody else was at the address. One without that second proof goes as soon as the console is
// lost, and is asked for anew when it is back; so does a frame that loads again while it is away.
import { onScopeDispose, shallowRef, watch } from 'vue'
import { isThere, onceSure, sure } from './recognise'

/** `address`: null when there is nothing to show. `at`: that address, once it is safe to. `came`: call it when what is there has loaded, or
 * failed to; it says whether that came from the console. */
export function useProven(address: () => string | null) {
  const at = shallowRef<string>()
  let isOurs = false
  let asked = 0
  async function give(): Promise<void> {
    const mine = (asked += 1)
    isOurs = false
    at.value = undefined
    const to = address()
    if (to === null) return
    await onceSure()
    if (mine === asked) at.value = to
  }
  watch(address, give, { immediate: true })
  watch(isThere, (is) => { if (!is && at.value !== undefined && !isOurs) void give() }, { flush: 'sync' })
  onScopeDispose(() => { asked += 1 })
  async function came(): Promise<boolean> {
    const mine = asked
    const isProven = await Promise.resolve(sure(true)).then(() => true, () => false)
    if (mine !== asked) return false
    if (isProven) isOurs = true
    else void give()
    return isProven
  }
  return { at, came }
}
