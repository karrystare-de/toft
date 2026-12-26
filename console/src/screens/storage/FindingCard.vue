<script setup lang="ts">
// One finding of a doctor: its code, what it says, how to fix it, and each command that its fix
// names, to copy or to run in its form.
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import SaidWords from '../../components/SaidWords.vue'
import { notActive, pageIn, withQuery } from '../../levels'
import { visible } from '../../text'
import { BROKEN } from '../artifacts/ready'
import CommandLine from './CommandLine.vue'
import type { Finding, Fix } from './shapes'

const props = defineProps<{ level: string; doctor: string; finding: Finding; state?: string }>()
const emit = defineEmits<{ run: [fix: Fix] }>()

/** An archived level would refuse the others, however they are run: its page says so once. */
const fixes = computed(() => props.finding.fixes.filter(({ changes, level }) => !(changes && level && notActive(level))))
/** Why a command is not run from here. */
function cannot(fix: Fix): string | null {
  if (fix.checkout) return 'It is run in a terminal, in toft’s checkout'
  if (!fix.operation || !fix.values) return 'It is run in a terminal'
  if (fix.level !== props.level) return `It changes ${fix.level}: open that level to run it`
  return null
}
function where(fix: Fix): string {
  return [
    fix.checkout ? 'Run it in toft’s checkout.' : fix.folder ? 'Run it in the folder you started the console in.' : '',
    fix.fill.length ? `Put your own for ${fix.fill.map(visible).join(', ')}.` : '',
  ].filter(Boolean).join(' ')
}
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
    <template v-for="fix in fixes" :key="fix.command">
      <CommandLine :command="fix.command">
        <KeyButton v-if="!fix.only_answers" alike small :unavailable="cannot(fix)" @press="emit('run', fix)">Run…<span class="hidden"> {{ visible(fix.command) }}</span></KeyButton>
      </CommandLine>
      <p v-if="where(fix)" class="muted small">{{ where(fix) }}</p>
    </template>
    <RouterLink v-if="finding.code === 'ARTIFACT_LINKS_BROKEN'" :to="withQuery(pageIn(level, 'artifacts'), BROKEN)">See the artifacts with a broken link</RouterLink>
  </section>
</template>
