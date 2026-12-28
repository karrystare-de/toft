<script setup lang="ts">
// One finding of a doctor: its code, what it says, how to fix it, and each command that its fix
// names, to copy or to run in its form.
import { RouterLink } from 'vue-router'
import SaidWords from '../../components/SaidWords.vue'
import { pageIn, withQuery } from '../../levels'
import { visible } from '../../text'
import { BROKEN } from '../artifacts/ready'
import FixLines from './FixLines.vue'
import type { Finding, Fix } from './shapes'

defineProps<{ level: string; doctor: string; finding: Finding; state?: string }>()
const emit = defineEmits<{ run: [fix: Fix] }>()

</script>

<template>
  <section class="card finding" tabindex="-1" :aria-label="`${finding.code} of ${doctor}`">
    <div class="row">
      <span class="code" :class="{ warned: finding.kind !== 'error' }">{{ visible(finding.code) }}</span>
      <span class="muted mono">{{ doctor }}</span>
      <span v-if="state" class="pill is-running">{{ state }}</span>
    </div>
    <p class="described"><SaidWords :text="finding.message" /></p>
    <div v-if="finding.hint" class="fix described"><b>How to fix:</b> <SaidWords :text="finding.hint" /></div>
    <FixLines :level="level" :fixes="finding.fixes" @run="emit('run', $event)" />
    <RouterLink v-if="finding.code === 'ARTIFACT_LINKS_BROKEN'" :to="withQuery(pageIn(level, 'artifacts'), BROKEN)">See the artifacts with a broken link</RouterLink>
  </section>
</template>
