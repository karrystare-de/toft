// Where each step of a pipeline stands in its diagram, and how the lines go between them. A step
// stands one row under the lowest of its inputs, in the lane of the first one when that is free. A
// line goes down between two rows, along between the rows, and never through a step: past the steps
// that are in its way it goes beside its lane.

/** `makes`: the temporary table it makes, which another may have among its inputs. */
export interface Linked { id: string; inputs: readonly string[]; makes: string | null }
/** Whether `step` gives the rows that an input of another names. */
export const gives = ({ id, makes }: Linked, input: string): boolean => id === input || makes === input
/** A step in its place; `at`: which of the pipeline's steps it is, from 0. */
export interface Placed { id: string; at: number; depth: number; lane: number; x: number; y: number }
/** The way from one step to another that takes its rows, as an SVG path has it. `far`: how far to the
 * right it goes, when that is beside a lane. */
export interface Way { from: string; to: string; fromAt: number; toAt: number; path: string; end: { x: number; y: number }; far: number }
export interface Drawing { nodes: Placed[]; lines: Way[]; node: number; width: number; height: number }

export const HIGH = 50 // px: a step
const [NARROW, WIDE] = [176, 208] // a step where there are lanes, and where there is one
const GAP = 20 // between two lanes
const ROW = 78 // from one row to the next
const TRACKS = [7, 11, 15, 19] // px under a row: where a line goes along, so that two are not one
const ASIDE = [4, 8, 12, 16] // px beside a lane

export function drawingOf(steps: readonly Linked[]): Drawing {
  const placed = placesOf(steps)
  const lanes = Math.max(0, ...placed.map(({ lane }) => lane + 1))
  const node = lanes > 1 ? NARROW : WIDE
  const nodes = placed.map((one) => ({ ...one, x: one.lane * (node + GAP), y: one.depth * ROW }))
  const lines = waysOf(steps, nodes, node)
  const [right, low] = [Math.max(0, ...nodes.map(({ x }) => x + node)), Math.max(0, ...nodes.map(({ y }) => y + HIGH))]
  return { nodes, lines, node, width: Math.max(right, ...lines.map(({ far }) => far)), height: low }
}

const cell = (depth: number, lane: number) => `${depth} ${lane}`
/** The inputs of the step at `at`, each once, by their places: those there are before it. */
function inputsOf(steps: readonly Linked[], at: number): number[] {
  const before = steps.slice(0, at)
  const found = (steps[at]?.inputs ?? []).map((input) => before.findLastIndex((step) => gives(step, input)))
  return [...new Set(found)].filter((one) => one >= 0)
}

function placesOf(steps: readonly Linked[]): Omit<Placed, 'x' | 'y'>[] {
  const placed: Omit<Placed, 'x' | 'y'>[] = []
  const taken = new Set<string>()
  steps.forEach(({ id }, at) => {
    const inputs = inputsOf(steps, at).flatMap((input) => placed[input] ?? [])
    const depth = inputs.length ? Math.max(...inputs.map((input) => input.depth)) + 1 : 0
    const [first] = inputs
    let lane = 0
    if (first) { // its own lane, or the nearest that is free, to the right before the left
      const lanes = [first.lane, ...Array.from({ length: placed.length }, (_, far) => [first.lane + far + 1, first.lane - far - 1]).flat()]
      lane = lanes.find((one) => one >= 0 && !taken.has(cell(depth, one))) ?? 0
    } else {
      while (taken.has(cell(depth, lane))) lane += 1
    }
    taken.add(cell(depth, lane))
    placed.push({ id, at, depth, lane })
  })
  return placed
}

function waysOf(steps: readonly Linked[], nodes: readonly Placed[], node: number): Way[] {
  const steps_in = new Set(nodes.map(({ depth, lane }) => cell(depth, lane)))
  const passed = new Map<string, number>() // the step whose line goes down through a place with no step
  const aside = new Map<number, Map<number, number>>() // beside each lane: which steps' lines go there
  const middle = (lane: number) => lane * (node + GAP) + node / 2
  return steps.flatMap((_, at) => {
    const to = nodes[at]
    if (!to) return []
    const inputs = inputsOf(steps, at).flatMap((input) => nodes[input] ?? [])
    // from the left to the right as the inputs stand, so that their lines do not cross at its top
    const order = [...inputs].sort((a, b) => a.lane - b.lane || a.depth - b.depth)
    const apart = Math.min(28, (node - 40) / Math.max(1, inputs.length - 1))
    return inputs.map((from): Way => {
      const end = { x: middle(to.lane) + (order.indexOf(from) - (inputs.length - 1) / 2) * apart, y: to.y }
      const start = { x: middle(from.lane), y: from.y + HIGH }
      const track = TRACKS[from.at % TRACKS.length] ?? 0
      const [under, over] = [start.y + track, end.y - (ROW - HIGH) + track]
      const said = (path: string, far = 0): Way => ({ from: from.id, to: to.id, fromAt: from.at, toAt: at, path: `M${start.x} ${start.y}${path}V${end.y}`, end, far })
      const down = (lane: number) => {
        const between = Array.from({ length: to.depth - from.depth - 1 }, (__, far) => cell(from.depth + far + 1, lane))
        const free = between.every((one) => !steps_in.has(one) && (passed.get(one) ?? from.at) === from.at)
        if (free) for (const one of between) passed.set(one, from.at)
        return free
      }
      if (down(from.lane)) return said(end.x === start.x ? '' : `V${over}H${end.x}`)
      if (down(to.lane)) return said(`V${under}H${end.x}`)
      const beside = aside.get(from.lane) ?? new Map<number, number>()
      aside.set(from.lane, beside)
      if (!beside.has(from.at)) beside.set(from.at, beside.size)
      const x = from.lane * (node + GAP) + node + (ASIDE[(beside.get(from.at) ?? 0) % ASIDE.length] ?? 0)
      return said(`V${under}H${x}V${over}H${end.x}`, x + GAP / 2)
    })
  })
}
