<script setup lang="ts">
// A file that is not where toft keeps it, and how it comes back: the page's form, or a command.
import KeyButton from '../../components/KeyButton.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { attempt } from '../../notices'
import { visible } from '../../text'
import { copyCommand } from '../runs/again'
import { whole } from './command'
import { bareOf, briefly, type LibraryFile } from './shapes'

const props = defineProps<{ level: string; file: LibraryFile; fixed: string | null }>()
const emit = defineEmits<{ mend: [] }>()
const command = `--tenant ${props.level} docs library-put-back ${bareOf(props.file.id)} FILE`
const copy = () => void attempt(() => copyCommand(props.level, { ...whole(command), lacks: ['FILE'] }))
</script>

<template>
  <section class="card missing" role="alert">
    <span class="code">LIBRARY_FILE_MISSING</span>
    <b>The file of {{ visible(briefly(file.title)) }} is not where toft keeps it</b>
    <span>Looked for <span class="mono">{{ visible(file.path ?? file.name) }}</span>. Something outside toft moved or deleted it. Its title, source, tags and links are all here.</span>
    <div v-if="fixed" class="fix"><b>How to fix:</b> {{ fixed }}</div>
    <div v-else class="fix stack">
      <span><b>How to fix:</b> give toft the same file again, {{ file.size }}. It looks into the file, and takes it only if nothing in it has changed.</span>
      <div class="row"><KeyButton act="giveFile" look="main" @press="emit('mend')">Give the file again…</KeyButton></div>
      <div class="command">
        <span class="grow"><TypedCommand :command="command" /></span>
        <KeyButton alike small @press="copy">Copy the command</KeyButton>
      </div>
    </div>
  </section>
</template>
