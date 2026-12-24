// Where a pipeline's step diagram puts its steps, and how its lines go between them.
import { expect, it } from 'vitest'
import { drawingOf, HIGH, type Linked } from '../src/screens/pipelines/layout'

const steps = (...lines: string[]): Linked[] => lines.map((line) => {
  const [id = '', inputs = ''] = line.split('<')
  return { id, inputs: inputs ? inputs.split(',') : [], makes: null }
})
const chain = (many: number) => Array.from({ length: many }, (_, at) => ({ id: `s${at}`, inputs: at ? [`s${at - 1}`] : [], makes: null }))
const places = (of: Linked[]) => Object.fromEntries(drawingOf(of).nodes.map(({ id, depth, lane }) => [id, [depth, lane]]))

/** The straight parts of a line's path: `M x y V y H x V y`. */
function partsOf(path: string): { x1: number; y1: number; x2: number; y2: number }[] {
  const [, x, y, rest] = /^M([\d.]+) ([\d.]+)(.*)$/.exec(path) ?? []
  let at = { x: Number(x), y: Number(y) }
  return [...(rest ?? '').matchAll(/([HV])([-\d.]+)/g)].map(([, way, to]) => {
    const next = way === 'H' ? { ...at, x: Number(to) } : { ...at, y: Number(to) }
    const part = { x1: Math.min(at.x, next.x), x2: Math.max(at.x, next.x), y1: Math.min(at.y, next.y), y2: Math.max(at.y, next.y) }
    at = next
    return part
  })
}
/** What is wrong with a drawing: two steps in one place, a line through a step, one that does not go
 * from its step to the other. */
function wrongWith(of: Linked[]): string[] {
  const { nodes, lines, node, width, height } = drawingOf(of)
  const wrong: string[] = []
  const at = new Map(nodes.map((one) => [one.id, one]))
  if (new Set(nodes.map(({ x, y }) => `${x} ${y}`)).size < nodes.length) wrong.push('two steps in one place')
  for (const one of nodes) if (one.x < 0 || one.x + node > width || one.y + HIGH > height) wrong.push(`${one.id} is outside`)
  const all = lines.flatMap(({ from, to, path }) => partsOf(path).map((part) => ({ from, to, ...part })))
  for (const { from, to, path } of lines) {
    const [a, b, parts] = [at.get(from), at.get(to), partsOf(path)]
    const [first, last] = [parts[0], parts.at(-1)]
    if (!a || !b || !first || !last) return [`no line from ${from} to ${to}`]
    if (first.y1 !== a.y + HIGH || first.x1 <= a.x || first.x1 >= a.x + node) wrong.push(`the line from ${from} starts elsewhere`)
    if (last.y2 !== b.y || last.x2 <= b.x || last.x2 >= b.x + node) wrong.push(`the line to ${to} ends elsewhere`)
  }
  for (const part of all) {
    if (part.x2 > width || part.x1 < 0) wrong.push(`the line from ${part.from} to ${part.to} is outside`)
    for (const one of nodes) {
      if (part.x2 > one.x && part.x1 < one.x + node && part.y2 > one.y && part.y1 < one.y + HIGH) wrong.push(`the line from ${part.from} to ${part.to} goes through ${one.id}`)
    }
  }
  return wrong
}

it('steps that follow each other stand under each other, with a straight line between them', () => {
  const { nodes, lines, width } = drawingOf(chain(3))
  expect(nodes.map(({ depth, lane }) => [depth, lane])).toEqual([[0, 0], [1, 0], [2, 0]])
  expect(lines.map(({ from, to }) => [from, to])).toEqual([['s0', 's1'], ['s1', 's2']])
  for (const { path } of lines) expect(partsOf(path)).toHaveLength(1)
  expect(width).toBe(208)
})
it('a branch has a lane of its own, and a join stands under its first input', () => {
  expect(places(steps('a', 'b', 'j<a,b', 'x<j', 'y<j'))).toEqual({ a: [0, 0], b: [0, 1], j: [1, 0], x: [2, 0], y: [2, 1] })
})
it('the lines into a step come from the left to the right as its inputs stand, however it names them', () => {
  const at = Object.fromEntries(drawingOf(steps('a', 'b', 'c', 'j<c,a,b')).lines.map(({ from, end }) => [from, end.x]))
  expect(Object.keys(at).sort((one, other) => (at[one] ?? 0) - (at[other] ?? 0))).toEqual(['a', 'b', 'c'])
})
it('a step stands under the last of its inputs, and its line goes round what is between', () => {
  const of = steps('a', 'b<a', 'c<b', 'd<c', 'late<a,d')
  expect(places(of)).toEqual({ a: [0, 0], b: [1, 0], c: [2, 0], d: [3, 0], late: [4, 0] })
  expect(wrongWith(of)).toEqual([])
})
it('no line goes through a step, whatever a pipeline is made of', () => {
  let seed = 7
  const pick = (below: number) => { seed = (seed * 48_271) % 2_147_483_647; return seed % below }
  for (let round = 0; round < 300; round += 1) {
    const of = Array.from({ length: 1 + pick(60) }, (_, at): Linked => {
      const inputs = new Set(at && pick(5) ? Array.from({ length: 1 + pick(3) }, () => `s${pick(2) ? at - 1 : pick(at)}`) : [])
      return { id: `s${at}`, inputs: [...inputs], makes: null }
    })
    expect(wrongWith(of), JSON.stringify(of)).toEqual([])
    expect(drawingOf(of).lines).toHaveLength(of.flatMap(({ inputs }) => inputs).length)
  }
})
it('a document with a step that is not there, or that comes later, is drawn without that line', () => {
  const { nodes, lines } = drawingOf(steps('a<gone,b', 'b<a,a', 'b<b'))
  expect(nodes.map(({ id }) => id)).toEqual(['a', 'b', 'b'])
  expect(lines.map(({ from, to }) => `${from} ${to}`)).toEqual(['a b', 'b b'])
})
it('no steps are no drawing', () => {
  expect(drawingOf([])).toMatchObject({ nodes: [], lines: [], width: 0, height: 0 })
})
it('a step that takes a temporary table stands under the slice that makes it, and has its line', () => {
  const of = steps('orders', 'cut<orders', 'j<orders,big')
  const made = of.map((step) => (step.id === 'cut' ? { ...step, makes: 'big' } : step))
  expect(places(made)).toEqual({ orders: [0, 0], cut: [1, 0], j: [2, 0] })
  expect(drawingOf(made).lines.map(({ from, to }) => `${from} ${to}`)).toEqual(['orders cut', 'orders j', 'cut j'])
  expect(wrongWith(made)).toEqual([])
  // a variable is no input: nothing is drawn for it
  expect(drawingOf(of.map((step) => (step.id === 'cut' ? { ...step, makes: ':big' } : step))).lines).toHaveLength(2)
})
