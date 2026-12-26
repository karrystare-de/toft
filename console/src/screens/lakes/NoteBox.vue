<script setup lang="ts">
// The note of a table, to read and to edit.
import { computed, ref, useTemplateRef } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import TextForm from '../../components/TextForm.vue'
import { focusIfLost } from '../../focus'
import { visible } from '../../text'
import { noteOf } from './notes'
import type { Table } from './shapes'

const props = defineProps<{
  level: string; table: Pick<Table, 'table' | 'delta_id' | 'note'>
  /** Why it can't be changed here. */
  fixed: string | null
  /** Shows what there is now, by the answer of what changed it. */
  then: (saved?: Record<string, unknown>) => unknown
}>()
const editing = ref(false)
const button = useTemplateRef('button')
const place = computed(() => noteOf(props.level, props.table))
const opens = computed(() => (props.table.note ? 'Edit the note' : 'Write a note'))
const said = ({ note }: Record<string, unknown>) => `${note ? 'Kept' : 'Cleared'} the note of ${visible(props.table.table)} (dataset.annotate).`
</script>

<template>
  <p v-if="!editing">
    <span v-if="table.note" class="described">{{ visible(table.note) }}</span>
    <span v-else class="muted">No note yet{{ fixed ? '' : ': say what the table is and what to know before using it' }}.</span>
    <KeyButton ref="button" class="after" act="edit" small :unavailable="fixed" @press="editing = true">{{ opens }}</KeyButton>
  </p>
  <TextForm
    v-model:open="editing" class="note-edit" :place="place" param="note" :now="table.note ?? ''" :at="['lakes', 'table', table.table, 'note']" :said="said" :then="then" label="Note" :opens="opens" :maxlength="4000" :fixed="fixed"
    @closed="focusIfLost(button)"
  >What the table is, and what to know before using it. An empty note clears it.</TextForm>
</template>
