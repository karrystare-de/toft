<script setup lang="ts">
// A note that was typed for a table which is gone, or which has another name by now: it is found by the
// name of then, to be copied.
import { computed, ref } from 'vue'
import { get, inLevel } from '../../api'
import DraftLine from '../../components/DraftLine.vue'
import KeyButton from '../../components/KeyButton.vue'
import { copyText } from '../../copy'
import { type NowTyped, plain, useDraft } from '../../drafts'
import { attempt, awayFrom, tell } from '../../notices'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { noteOf } from './notes'

const props = defineProps<{ level: string; name: string; /** The id of the table that has the name now. */ id?: string }>()
const found = ref<string | null>(null)
const isRead = computed(() => props.level !== 'personal' && props.name.startsWith('personal:'))
usePoll<{ typed: NowTyped } | null>({
  ask: async (signal) => isRead.value ? null : get(inLevel(props.level, 'drafts', `dataset.annotate:${props.name}`, 'typed'), {}, signal),
  got: (answer) => { found.value = answer?.typed.texts ? answer.typed.of : null },
  every: () => (isRead.value ? null : 10_000),
  key: () => `${props.level} ${props.name}`,
  own: 'failure',
})
const draft = useDraft(() => (found.value && found.value !== props.id ? noteOf(props.level, { table: props.name, delta_id: found.value }) : null))
async function copy(): Promise<void> {
  const { text } = draft
  if (text && await attempt(() => copyText(plain(text), 'the note'))) tell(`Copied what you typed for the note of ${visible(props.name)}.`, { on: awayFrom(props.level, 'what was typed was copied.') })
}
</script>

<template>
  <DraftLine :draft="draft">
    {{ id ? 'It is of another table, which had this name then.' : 'No table has this name now.' }}
    <template #does><KeyButton alike small @press="copy">Copy it</KeyButton></template>
  </DraftLine>
</template>
