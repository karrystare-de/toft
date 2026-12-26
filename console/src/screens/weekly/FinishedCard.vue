<script setup lang="ts">
// That the week was finished, and what became of the document that its review is. It stays finished
// whatever that is, so nothing here opens it again but Undo, within the hour.
import { computed, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import DraftLine from '../../components/DraftLine.vue'
import { useDraft } from '../../drafts'
import { visible } from '../../text'
import { startedAt, wholeMoment } from '../../time'
import { openIn } from '../artifacts/address'
import type { Finished } from './shapes'
import { notesOf, numberOf } from './week'

const props = defineProps<{
  level: string; week: string; finished: Finished
  /** The week has days to come. */
  goesOn: boolean
  fixed: string | null
}>()
const draft = useDraft(() => notesOf(props.level, props.week))
const title = computed(() => `Week ${numberOf(props.week)} is finished`)
const box = useTemplateRef('box')
defineExpose({ box: () => box.value })
</script>

<template>
  <section ref="box" class="card week-card" tabindex="-1" :aria-label="title">
    <h2>{{ title }}</h2>
    <p>
      It was finished <span :title="wholeMoment(finished.at)">{{ startedAt(finished.at) }}</span>.
      <template v-if="finished.state === 'gone'">The document of its review was deleted for good, and the week stays finished.</template>
      <template v-else>
        Its review is <RouterLink :to="openIn(level, { id: finished.id, type: 'document', kind: null })">{{ visible(finished.document ?? 'a document') }}</RouterLink><template v-if="finished.state === 'trash'">, which is in the trash{{ finished.until ? ` until ${wholeMoment(finished.until).slice(0, 10)}` : '' }}: its page has Restore. The week stays finished</template>.
      </template>
    </p>
    <p v-if="goesOn" class="muted small">What is done after that shows below, and is not in the document.</p>
    <DraftLine :draft="draft" :fixed="fixed" @gone="box?.focus()"> Its review is kept without that.</DraftLine>
  </section>
</template>
