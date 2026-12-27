<script setup lang="ts" generic="N extends string, Is">
// A part of the day, or of a week, in its card. It says that it is asked for until it answered, and why
// it can't be said when it failed: only an answer is drawn, by the slot, so no card is empty by mistake. A
// list has a name of its rows (`rows`), as every list has.
import { computed, inject, useTemplateRef } from 'vue'
import ErrorBox from '../../components/ErrorBox.vue'
import TimeOf from '../../components/TimeOf.vue'
import TimedWords from '../../components/TimedWords.vue'
import WarningList from '../../components/WarningList.vue'
import { DAY, type PartOf } from './parts'

const props = defineProps<{
  part: PartOf<N, Is>; title: string; count?: string; rows?: string
  /** Its rows say themselves what of them can't be read. */
  says?: boolean
}>()
const day = inject(DAY)
const box = useTemplateRef('box')
defineExpose({ box })
/** The part whose card says the same failure already. */
const same = computed(() => (props.part.failure ? day?.saidBy(props.part.name) ?? null : null))
/** Whether what shows is from before now: it can't be asked, or it is of another day. */
const old = computed(() => !!props.part.is && (!!props.part.failure || props.part.old || (!!day?.today.value && props.part.day !== day.today.value)))
</script>

<template>
  <section ref="box" class="card day-card" :tabindex="rows ? -1 : undefined" :aria-label="title" :data-rows="rows">
    <div class="row tight">
      <h2 class="grow">{{ title }}</h2>
      <span v-if="count && part.is" class="muted small"><TimedWords :text="count" /></span>
      <slot name="head" />
    </div>
    <p v-if="same" class="muted small">{{ part.is ? 'Not asked again' : 'Not known' }}, for the same reason as the {{ day?.words[same] }}.</p>
    <ErrorBox v-else-if="part.failure" :issue="part.failure" />
    <WarningList :warnings="day?.warningsOf(part.name) ?? part.warnings" />
    <p v-if="old" class="day-old small">As it was <TimeOf :at="part.at" />.</p>
    <p v-if="part.is && !part.whole && !says" class="day-old small">Not all of it could be read: there may be more.</p>
    <slot v-if="part.is" />
    <p v-else-if="part.notHere" class="muted small">This toft has nothing that knows of it.</p>
    <p v-else-if="!part.failure" class="muted small">Asking for the {{ day?.words[part.name] }}…</p>
  </section>
</template>
