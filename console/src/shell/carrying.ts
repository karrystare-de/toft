// A pin that is moved in the menu (`QuickLists.vue`), with the mouse, or with the keys: Space picks it up, the arrows
// move it, Space sets it down and Esc puts it back. Nothing changes until it is set down.
import { computed, onBeforeUnmount, shallowRef, watch } from 'vue'
import { tell } from '../notices'
import type { Kept, Pin } from '../pages'
import { calledIn, keyOf } from '../quicks'

/** `from`, `to`: its place, from 0. `by`: what it is moved with; null once it is set down, until the lists that are
 * known have it there. */
interface Carried { key: string; from: number; to: number; by: 'keys' | 'mouse' | null }
interface Pins {
  /** As the level has them. */
  all: () => readonly Pin[]
  /** The box that they stand in, one under the other, each as high as the next. */
  list: () => HTMLElement | null
  /** Whether nothing can be moved now: it is said then. */
  cannot: () => boolean
  /** Have the level keep `one` at `place`, from 1. Over once the lists are known that have it there. */
  move: (one: Pin, place: number) => Promise<unknown>
}
const STEPS: Record<string, number> = { ArrowUp: -1, ArrowDown: 1, Home: -Infinity, End: Infinity }
const FAR = 5 // px, before a press of the mouse is a move

/** `pins`: in the order that shows, with the one that is carried where it is now. */
export function useCarrying({ all, list, cannot, move }: Pins) {
  const carried = shallowRef<Carried | null>(null)
  const pins = computed<readonly Pin[]>(() => {
    const one = all().find((other) => keyOf(other) === carried.value?.key)
    if (!one || !carried.value) return all()
    const rest = all().filter((other) => other !== one)
    rest.splice(carried.value.to, 0, one)
    return rest
  })
  const isCarried = (one: Kept): boolean => !!carried.value?.by && carried.value.key === keyOf(one)
  /** What a screen reader hears at each step of the keys. */
  const said = computed(() => {
    const { key, to, by } = carried.value ?? {}
    const one = by === 'keys' && pins.value.find((other) => keyOf(other) === key)
    return one ? `“${calledIn(one)}” is number ${(to ?? 0) + 1} of ${pins.value.length}.` : ''
  })
  function pickUp(one: Pin, by: 'keys' | 'mouse'): boolean {
    if (carried.value || cannot()) return false
    const at = pins.value.indexOf(one)
    carried.value = { key: keyOf(one), from: at, to: at, by }
    if (by === 'keys') tell(`“${calledIn(one)}” is picked up.`, { hint: 'Up and Down move it, Space sets it down, Esc puts it back.' })
    return true
  }
  const putBack = (): void => { if (carried.value?.by) carried.value = null }
  function carryTo(to: number): void {
    if (carried.value) carried.value = { ...carried.value, to: Math.min(Math.max(to, 0), pins.value.length - 1) }
  }
  async function setDown(): Promise<void> {
    const [one, its] = [carried.value, pins.value[carried.value?.to ?? -1]]
    if (!one?.by || !its) return
    if (one.to === one.from) return putBack()
    const mine = (carried.value = { ...one, by: null })
    await move(its, one.to + 1) // the lists are known by then
    if (carried.value === mine) carried.value = null
  }
  watch(all, (now) => {
    const one = carried.value
    const there = one && !one.by && now[one.to]
    if (there && keyOf(there) === one.key) carried.value = null
  }, { flush: 'sync' })

  // -- the keys, while one is in the air
  const byKeys = computed(() => carried.value?.by === 'keys')
  /** `isPlain`: without Alt, Ctrl or Shift. False for a key that is none of these: the pin is back then. */
  function steer({ key, repeat }: KeyboardEvent, isPlain: boolean): boolean {
    const step = STEPS[key]
    if (!isPlain || !(step || [' ', 'Enter', 'Escape'].includes(key))) {
      putBack() // Tab, say, which leaves none in the air
      return false
    }
    if (step) carryTo((carried.value?.to ?? 0) + step)
    else if (!repeat) void (key === 'Escape' ? putBack() : setDown())
    return true
  }

  // -- the mouse. The window hears of it from the press until the button is up: that goes up over the page beside the
  // menu too, and a browser takes back the capture of a pointer as the line that it pressed is moved.
  const byMouse = computed(() => carried.value?.by === 'mouse')
  let pressed: { one: Pin; y: number; pointer: number; hears: AbortController } | null = null
  let isMove = false // the press became one: the click that comes as the button goes up is none
  function grab(event: PointerEvent): void {
    over()
    const line = (event.target as Element).closest<HTMLElement>('.quick-line')
    const one = pins.value.find((other) => keyOf(other) === line?.dataset.quick)
    if (!one || event.button !== 0 || event.ctrlKey || event.shiftKey || event.metaKey || (event.target as Element).closest('button')) return
    pressed = { one, y: event.clientY, pointer: event.pointerId, hears: new AbortController() }
    const { signal } = pressed.hears
    for (const [kind, hear] of [['pointermove', drag], ['pointerup', drop], ['pointercancel', lose]] as const) window.addEventListener(kind, hear, { signal })
  }
  function drag({ clientY, pointerId, buttons }: PointerEvent): void {
    if (!pressed || pointerId !== pressed.pointer) return
    if (!(buttons & 1)) return lose() // it went up where not even the window heard it
    if (!isMove) {
      if (Math.abs(clientY - pressed.y) < FAR) return
      isMove = true
      pickUp(pressed.one, 'mouse')
    }
    if (!byMouse.value) return // it can't be moved, or Esc put it back
    const { top = 0, height = 0 } = list()?.getBoundingClientRect() ?? {}
    carryTo(Math.floor((clientY - top) / (height / pins.value.length)))
  }
  function drop({ pointerId }: PointerEvent): void {
    if (pointerId !== pressed?.pointer) return
    pressed.hears.abort()
    pressed = null
    if (byMouse.value) void setDown()
    window.setTimeout(() => { if (!pressed) isMove = false }) // the click comes before that, or never
  }
  function clicked(event: MouseEvent): void {
    if (!isMove) return
    event.preventDefault()
    event.stopPropagation()
  }
  function lose(): void {
    if (byMouse.value) putBack()
    over()
  }
  function over(): void {
    pressed?.hears.abort()
    pressed = null
    isMove = false
  }
  onBeforeUnmount(over)
  return { pins, isCarried, said, pickUp, putBack, byKeys, steer, byMouse, grab, clicked }
}
