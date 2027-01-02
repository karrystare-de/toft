// A pin that is moved in the menu (`QuickLists.vue`), with the mouse, or with the keys: Space picks it up, the arrows
// move it, Space sets it down and Esc puts it back. Nothing changes until it is set down.
//
// The lists may become others meanwhile, by another tab or a script. It goes by what they are: a pin in the air is
// always one of them at a place that there is, and it is set down there, or back where it stands by now.
import { computed, onBeforeUnmount, shallowRef, watch } from 'vue'
import { awayFrom, hide, notice, type Notice, tell } from '../notices'
import type { Kept, Pin } from '../pages'
import { calledIn, keyOf } from '../quicks'

/** `to`: the place that it is moved to, from 0, or the last one where there are fewer by now. `by`: what it is moved
 * with; null once it is set down, until the lists that are known have it there. `key`: null once it went, so it is not
 * in the air again if it comes back; what it was moved with is still to be let go of. */
interface Carried { key: string | null; to: number; by: 'keys' | 'mouse' | null }
interface Pins {
  /** As the level has them. */
  all: () => readonly Pin[]
  /** The box that they stand in, one under the other, each as high as the next. */
  list: () => HTMLElement | null
  level: () => string | null
  /** Whether nothing can be moved now: it is said then. */
  cannot: () => boolean
  /** Have the level keep `one` at `place`, from 1. Over once the lists are known that have it there. */
  move: (one: Pin, place: number) => Promise<unknown>
}
const STEPS: Record<string, number> = { ArrowUp: -1, ArrowDown: 1, Home: -Infinity, End: Infinity }
const FAR = 5 // px, before a press of the mouse is a move

/** `pins`: in the order that shows, with the one that is carried where it is now. */
export function useCarrying({ all, list, level, cannot, move }: Pins) {
  const carried = shallowRef<Carried | null>(null)
  const pins = computed<readonly Pin[]>(() => {
    const one = all().find((other) => keyOf(other) === carried.value?.key)
    if (!one || !carried.value) return all()
    const rest = all().filter((other) => other !== one)
    rest.splice(carried.value.to, 0, one)
    return rest
  })
  /** Where it is in them; -1 while none is carried. */
  const place = computed(() => pins.value.findIndex((one) => keyOf(one) === carried.value?.key))
  const isCarried = (one: Kept): boolean => !!carried.value?.by && carried.value.key === keyOf(one)
  /** What a screen reader hears at each step of the keys. */
  const said = computed(() => {
    const one = carried.value?.by === 'keys' && pins.value[place.value]
    return one ? `“${calledIn(one)}” is number ${place.value + 1} of ${pins.value.length}.` : ''
  })
  let told: Notice | null = null // that it is picked up, which holds for as long as it is
  function pickUp(one: Pin, by: 'keys' | 'mouse'): void {
    if (carried.value || cannot()) return
    carried.value = { key: keyOf(one), to: pins.value.indexOf(one), by }
    if (by === 'mouse') return
    tell(`“${calledIn(one)}” is picked up.`, { hint: 'Up and Down move it, Space sets it down, Esc puts it back.', on: awayFrom(level(), 'a pin is picked up.') })
    told = notice.value
  }
  function untell(): void {
    if (told && notice.value === told) hide()
    told = null
  }
  /** It is in the air no more: it is where `now` says, or back. */
  function land(now: Carried | null = null): void {
    carried.value = now
    untell()
  }
  const putBack = (): void => { if (carried.value?.by) land() }
  function carryTo(to: number): void {
    if (carried.value) carried.value = { ...carried.value, to: Math.min(Math.max(to, 0), pins.value.length - 1) }
  }
  async function setDown(): Promise<void> {
    const [one, to, its] = [carried.value, place.value, pins.value[place.value]]
    if (!one?.by) return
    if (!its || all()[to] === its) return putBack() // it stands there already
    const mine: Carried = { ...one, to, by: null }
    land(mine)
    await move(its, to + 1) // the lists are known by then
    if (carried.value === mine) carried.value = null
  }
  watch(all, (now) => {
    const one = carried.value
    if (!one) return
    const at = now.findIndex((other) => keyOf(other) === one.key)
    if (at === -1) { // it went: the key or the button that lets go of it is for no other one
      if (one.by) carried.value = { ...one, key: null }
      untell()
    } else if (!one.by && at === one.to) land()
  }, { flush: 'sync' })

  // -- the keys, while one is in the air
  const byKeys = computed(() => carried.value?.by === 'keys')
  /** `isPlain`: without Alt, Ctrl or Shift. False for a key that is none of these, or a step of one that went: no pin
   * is in the air then. */
  function steer({ key, repeat }: KeyboardEvent, isPlain: boolean): boolean {
    const step = STEPS[key]
    if (!isPlain || !(step ? place.value >= 0 : [' ', 'Enter', 'Escape'].includes(key))) {
      putBack() // Tab, say, which leaves none in the air
      return false
    }
    if (step) carryTo(place.value + step)
    else if (!repeat) void (key === 'Escape' ? putBack() : setDown())
    return true
  }

  // -- the mouse. The window hears of it from the press until the button is up: that goes up over the page beside the
  // menu too, and a browser takes back the capture of a pointer as the line that it pressed is moved.
  const byMouse = computed(() => carried.value?.by === 'mouse')
  let pressed: { one: Pin; y: number; pointer: number; isMove: boolean; hears: AbortController } | null = null
  function grab(event: PointerEvent): void {
    over()
    putBack() // one that the keys have, or whose button went up where nobody heard it
    const line = (event.target as Element).closest<HTMLElement>('.quick-line')
    const one = pins.value.find((other) => keyOf(other) === line?.dataset.quick)
    if (!one || event.button !== 0 || event.ctrlKey || event.shiftKey || event.metaKey || (event.target as Element).closest('button')) return
    pressed = { one, y: event.clientY, pointer: event.pointerId, isMove: false, hears: new AbortController() }
    const { signal } = pressed.hears
    for (const [kind, hear] of [['pointermove', drag], ['pointerup', drop], ['pointercancel', cancel]] as const) window.addEventListener(kind, hear, { signal })
  }
  function drag({ clientY, pointerId, buttons }: PointerEvent): void {
    if (!pressed || pointerId !== pressed.pointer) return
    if (!(buttons & 1)) return lose() // it went up where not even the window heard it
    if (!pressed.isMove) {
      if (Math.abs(clientY - pressed.y) < FAR) return
      pressed.isMove = true
      window.addEventListener('click', noClick, { signal: pressed.hears.signal, capture: true })
      pickUp(pressed.one, 'mouse')
    }
    if (!byMouse.value) return // it can't be moved, or Esc put it back
    const { top = 0, height = 0 } = list()?.getBoundingClientRect() ?? {}
    carryTo(Math.floor((clientY - top) / (height / pins.value.length)))
  }
  function drop({ pointerId }: PointerEvent): void {
    if (pointerId !== pressed?.pointer) return
    const { hears } = pressed
    pressed = null
    if (byMouse.value) void setDown()
    window.setTimeout(() => { hears.abort() }) // the click comes before that, or never
  }
  /** The click that a browser sends as the button goes up after a move is none, wherever that was: on the line, or
   * beside the drawer, which a click there closes. */
  function noClick(event: MouseEvent): void {
    event.preventDefault()
    event.stopPropagation()
  }
  function cancel({ pointerId }: PointerEvent): void {
    if (pointerId === pressed?.pointer) lose()
  }
  function lose(): void {
    if (byMouse.value) putBack()
    over()
  }
  function over(): void {
    pressed?.hears.abort()
    pressed = null
  }
  onBeforeUnmount(() => {
    putBack()
    over()
  })
  return { pins, isCarried, said, pickUp, putBack, byKeys, steer, byMouse, grab }
}
