<script setup lang="ts">
// The artifact that takes the place of this one: another of its type and level.
import { computed } from 'vue'
import KeptHere from '../../components/KeptHere.vue'
import KeyButton from '../../components/KeyButton.vue'
import { type Came, useForm } from '../../forms'
import { useOwnKeys } from '../../keys'
import { visible } from '../../text'
import ArtifactPicker from './ArtifactPicker.vue'
import { type Picked, useNameNow } from './picked'
import type { Artifact } from './shapes'

const props = defineProps<{ level: string; artifact: Artifact; pick: (by: { id: string; name: string }) => Promise<Came> }>()
const emit = defineEmits<{ cancel: [] }>()
useOwnKeys()
const form = useForm({
  level: props.level, form: 'artifacts.supersede', of: props.artifact.id, name: `what supersedes ${visible(props.artifact.name)}`,
  begins: () => ({ typed: '', by: null as Picked | null }), close: () => { emit('cancel') },
})
const { now } = form
const looking = useNameNow(props.level, () => form.turn, () => now.by)
const cannot = computed(() => (form.going ? 'It is on its way' : looking.value ? 'toft looks up its name' : now.by ? null : 'Pick what supersedes it'))
/** It was done after a question that the page asked first. */
defineExpose({ done: () => { form.forget(); emit('cancel') } })
const pick = () => {
  const { by } = now
  if (by) void form.send(() => props.pick({ id: by.id, name: by.name }), { what: visible(props.artifact.name), done: 'superseded' })
}
</script>

<template>
  <div class="form-row">
    <span>{{ visible(artifact.name) }} is superseded by another {{ visible(artifact.type) }}:</span>
    <ArtifactPicker :key="form.turn" v-model="now.by" :level="level" label="What supersedes it" :type="artifact.type" own :except="artifact.id" :begin="now.typed" @typed="now.typed = $event" />
    <KeyButton act="confirm" look="main" :unavailable="cannot" @press="pick">Supersede</KeyButton>
    <KeyButton act="cancel" @press="emit('cancel')">Cancel</KeyButton>
    <KeptHere :form="form" knows />
  </div>
</template>
