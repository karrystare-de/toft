<script setup lang="ts">
// Asks before a run is cancelled, and says what becomes of what it did.
import ConfirmBox from '../../components/ConfirmBox.vue'
import { visible } from '../../text'

defineProps<{ of: string
  /** It runs in a worker of a runtime; else it waits for a program in main. */
  job?: boolean }>()
const emit = defineEmits<{ keep: []; act: [] }>()
</script>

<template>
  <ConfirmBox danger :title="`Cancel ${visible(of)}?`" keep="Keep running" :does="job ? 'Cancel job' : 'Cancel run'" @keep="emit('keep')" @act="emit('act')">
    <span v-if="job">Its worker is told to stop, and is ended after 5 s if it goes on. toft applies nothing that it made; what it changed itself, in a database say, stays changed.</span>
    <span v-else>The program it waits for is ended, with all that it started. What it wrote stays, but toft puts a project’s pyproject.toml, uv.lock and .python-version back as they were.</span>
  </ConfirmBox>
</template>
