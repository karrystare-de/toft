<script setup lang="ts">
// Each command that a finding's fix or a note names, to copy or to run in its form.
import { computed } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import { notActive } from '../../levels'
import { visible } from '../../text'
import CommandLine from './CommandLine.vue'
import type { Fix } from './shapes'

const props = defineProps<{ level: string; fixes: Fix[] }>()
const emit = defineEmits<{ run: [fix: Fix] }>()

/** An archived level would refuse the others, however they are run: its page says so once. */
const typed = computed(() => props.fixes.filter(({ changes, level }) => !(changes && level && notActive(level))))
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
  <template v-for="fix in typed" :key="fix.command">
    <CommandLine :command="fix.command">
      <KeyButton v-if="!fix.only_answers" alike small :unavailable="cannot(fix)" @press="emit('run', fix)">Run… <span class="hidden">{{ visible(fix.command) }}</span></KeyButton>
    </CommandLine>
    <p v-if="where(fix)" class="muted small">{{ where(fix) }}</p>
  </template>
</template>
