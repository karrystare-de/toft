<script setup lang="ts">
// JupyterLab's frames, over the page (`frames.ts` says why none is in it): each lies where the screen
// of its level keeps a place for it, and out of sight and reach while none does.
import { onBeforeUnmount, onMounted, useTemplateRef, watchEffect } from 'vue'
import ProvenFrame from '../../components/ProvenFrame.vue'
import { labelOf } from '../../levels'
import { visible } from '../../text'
import { askBeforeLosing } from '../../unsaved'
import { forget, frames, heard, labs, notSaved, places } from './frames'

const box = useTemplateRef('box')
const had = (level: string, frame: HTMLIFrameElement | null) => {
  if (frame) frames.set(level, frame)
  else frames.delete(level)
  lay()
}

const LOOK = 250 // ms
const px = (length: number) => `${Math.max(0, length)}px`
/** Lay each where its place is now. */
function lay(): void {
  const from = box.value?.getBoundingClientRect()
  if (!from) return
  for (const [level, frame] of frames) {
    const place = places.get(level)?.box
    frame.inert = !place
    frame.classList.toggle('is-shown', !!place)
    if (!place) continue
    const at = place.getBoundingClientRect()
    frame.style.left = `${at.left - from.left}px`
    frame.style.top = `${at.top - from.top}px`
    frame.style.width = px(at.width)
    frame.style.height = px(at.height)
    // the page beside scrolls by itself, under a bar of its own
    const side = place.closest('.beside-page')
    const above = side?.querySelector('.beside-bar')?.getBoundingClientRect().bottom ?? 0
    frame.style.clipPath = side ? `inset(${px(above - at.top)} 0 ${px(at.bottom - side.getBoundingClientRect().bottom)} 0)` : ''
  }
}
// A place moves with all that is above it, and nothing says so for every way it does: a page that
// scrolls or gets another size does, and for the rest it is looked for now and again.
const sized = new ResizeObserver(lay)
let looking: number | undefined
watchEffect(() => {
  void [...labs.values()].map(({ frame }) => frame)
  sized.disconnect()
  for (const { box: place } of places.values()) for (const one of [place, place.closest('.page')]) if (one) sized.observe(one)
  clearInterval(looking)
  if (places.size) looking = window.setInterval(lay, LOOK)
  lay()
}, { flush: 'post' })
const scrolled = () => { if (places.size) lay() }

askBeforeLosing(notSaved)
onMounted(() => {
  window.addEventListener('message', heard)
  window.addEventListener('scroll', scrolled, { capture: true, passive: true }) // of any part of the page
})
onBeforeUnmount(() => {
  window.removeEventListener('message', heard)
  window.removeEventListener('scroll', scrolled, { capture: true })
  sized.disconnect()
  clearInterval(looking)
  forget()
})
</script>

<template>
  <div ref="box" class="labs">
    <ProvenFrame
      v-for="[level, lab] in labs" :key="`${lab.frame}`" :held="(frame) => had(level, frame)" class="lab" tabindex="-1"
      :address="`/lab/${encodeURIComponent(level)}`" :title="`JupyterLab for ${visible(labelOf(level))}`"
    />
  </div>
</template>
