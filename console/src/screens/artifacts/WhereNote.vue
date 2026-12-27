<script setup lang="ts">
// The thing that an artifact stands for is in the trash, or gone: until when it is kept, and the way to
// where it is restored, as making the artifact active would bring nothing back.
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import TimeOf from '../../components/TimeOf.vue'
import { pageIn } from '../../levels'
import { lookingFor } from '../../looking'
import { visible } from '../../text'
import { openIn } from './address'
import type { Artifact, Whereabouts } from './shapes'

const props = defineProps<{ level: string; artifact: Artifact; at: Whereabouts }>()
/** A document and a library file are restored on their own page, all else in the trash of storage. */
const own = computed(() => props.artifact.module === 'docs')
const place = computed(() => (own.value
  ? openIn(props.level, props.artifact)
  : lookingFor(pageIn(props.level, 'storage', 'trash'), props.artifact.name)))
const isPast = computed(() => !!props.at.until && Date.parse(props.at.until) < Date.now())
</script>

<template>
  <div class="warnings row">
    <template v-if="at.state === 'trash'">
      <span class="grow"><b>In the trash.</b>
        <template v-if="!at.restore"> It can’t be restored any more.</template>
        <template v-else-if="isPast"> Its days there are over: it goes for good when the trash is emptied.</template>
        <template v-else> It is kept until <TimeOf :at="at.until" />.</template>
      </span>
      <RouterLink v-if="at.restore" class="button main" :to="place">{{ own ? 'Restore it on its page' : 'Restore it from the trash' }}</RouterLink>
    </template>
    <span v-else-if="at.state === 'gone'" class="grow"><b>Gone for good.</b> Nothing brings it back. This page stays, for what links to it and for its runs.</span>
    <span v-else-if="artifact.id.startsWith('personal:')" class="grow"><b>Not there any more.</b> Whether it can be restored, its page in Personal says.</span>
    <span v-else class="grow"><b>Not there any more.</b> Once it is back, the {{ visible(artifact.module) }} module makes this active again.</span>
  </div>
</template>
