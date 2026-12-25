<script setup lang="ts">
// The steps of a pipeline as a diagram: a box for each, under what it takes its rows from. It is one
// stop of the Tab key: the arrows go from step to step in it, and Enter picks one. The lines are
// for the eye alone: each step's card says what it takes.
import { computed, nextTick, ref, useTemplateRef, watch } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import { usePartKeys } from '../../keys'
import { visible } from '../../text'
import { drawingOf } from './layout'
import type { Step } from './shapes'
import type { Shown } from './words'

const props = defineProps<{ steps: readonly Step[]; shown: Map<string, Shown>; picked: string | null }>()
const emit = defineEmits<{ pick: [id: string] }>()
const drawing = computed(() => drawingOf(props.steps))
const box = useTemplateRef('box')
const boxOf = (at: number) => box.value?.querySelectorAll<HTMLElement>('.diagram-step')[at]

/** The step that Tab comes to: the one that is picked, else the last that had the focus. */
const at = ref(0)
watch(() => [props.picked, props.steps] as const, async ([picked]) => {
  const place = props.steps.findIndex(({ id }) => id === picked)
  at.value = place >= 0 ? place : Math.min(at.value, Math.max(0, props.steps.length - 1))
  await nextTick()
  if (place >= 0) inSight(boxOf(place))
}, { immediate: true, flush: 'post' })
/** Scroll the diagram alone, so that `step` shows in it: the page stays where its reader is. */
function inSight(step: HTMLElement | undefined): void {
  const view = box.value
  if (!view || !step) return
  const [top, left] = [step.offsetTop - 12, step.offsetLeft - 12]
  if (top < view.scrollTop) view.scrollTop = top
  else if (top + step.offsetHeight + 24 > view.scrollTop + view.clientHeight) view.scrollTop = top + step.offsetHeight + 24 - view.clientHeight
  if (left < view.scrollLeft) view.scrollLeft = left
  else if (left + step.offsetWidth + 24 > view.scrollLeft + view.clientWidth) view.scrollLeft = left + step.offsetWidth + 24 - view.clientWidth
}
function moved(event: KeyboardEvent): void {
  if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return
  const to = nextOf(event.key)
  if (to === undefined) return
  event.preventDefault()
  at.value = to
  boxOf(to)?.focus()
}
/** The step that `key` goes to: up and down among the rows, left and right in one; undefined for another key. */
function nextOf(key: string): number | undefined {
  const { nodes } = drawing.value
  const from = nodes[at.value]
  if (!from) return undefined
  if (key === 'Home') return 0
  if (key === 'End') return nodes.length - 1
  const near = (row: number) => nodes.filter(({ depth }) => depth === row).sort((a, b) => Math.abs(a.lane - from.lane) - Math.abs(b.lane - from.lane))[0]?.at
  if (key === 'ArrowDown') return near(from.depth + 1) ?? from.at
  if (key === 'ArrowUp') return near(from.depth - 1) ?? from.at
  if (key !== 'ArrowLeft' && key !== 'ArrowRight') return undefined
  const row = nodes.filter(({ depth }) => depth === from.depth).sort((a, b) => a.lane - b.lane)
  return row[row.indexOf(from) + (key === 'ArrowLeft' ? -1 : 1)]?.at ?? from.at
}
usePartKeys({
  name: 'In the diagram', at: () => box.value, later: 'Tab goes to the steps. F1 there shows their keys.',
  lines: () => [['Walk the steps', 'ArrowUp | ArrowDown | ArrowLeft | ArrowRight'], ['First step, last step', 'Home | End'], ['Show what the step does', 'Enter']],
})
const said = ({ id, op }: Step) => {
  const { says, more } = props.shown.get(id) ?? { says: '', more: '' }
  return visible([id, op, says, more].filter(Boolean).join(', '))
}
</script>

<template>
  <div ref="box" class="steps-box" role="group" aria-label="Step diagram" @keydown="moved">
    <div class="step-diagram" :style="{ width: `${drawing.width}px`, height: `${drawing.height}px` }">
      <svg class="step-lines" aria-hidden="true" :width="drawing.width" :height="drawing.height">
        <g v-for="line in drawing.lines" :key="`${line.fromAt} ${line.toAt}`" :class="{ 'is-lit': picked !== null && [line.from, line.to].includes(picked) }">
          <path class="step-line" :d="line.path" />
          <path class="step-head" :d="`M${line.end.x - 4.5} ${line.end.y - 6}h9L${line.end.x} ${line.end.y}z`" />
        </g>
      </svg>
      <ol>
        <li v-for="(node, place) in drawing.nodes" :key="node.at" :style="{ left: `${node.x}px`, top: `${node.y}px`, width: `${drawing.node}px` }">
          <KeyButton
            alike look="bare" class="diagram-step" :class="`is-${shown.get(node.id)?.state}`" :current="node.id === picked" :tabindex="place === at ? 0 : -1" :aria-label="steps[place] && said(steps[place])"
            :title="visible(node.id)" @press="emit('pick', node.id)" @focus="at = place"
          >
            <span class="step-name"><span class="mono">{{ visible(node.id) }}</span><span class="step-op">{{ visible(steps[place]?.op ?? '') }}</span></span>
            <span class="step-says"><span>{{ visible(shown.get(node.id)?.says ?? '') }}</span><span>{{ shown.get(node.id)?.more }}</span></span>
          </KeyButton>
        </li>
      </ol>
    </div>
  </div>
</template>
