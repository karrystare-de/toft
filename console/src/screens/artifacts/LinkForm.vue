<script setup lang="ts">
// A new link from an artifact: its type, and where it goes.
import { computed } from 'vue'
import KeptHere from '../../components/KeptHere.vue'
import KeyButton from '../../components/KeyButton.vue'
import { type Came, useForm } from '../../forms'
import { useOwnKeys } from '../../keys'
import { visible } from '../../text'
import ArtifactPicker from './ArtifactPicker.vue'
import type { Artifact } from './shapes'

const props = defineProps<{ level: string; artifact: Pick<Artifact, 'id' | 'name'>; types: string[]; add: (type: string, target: { id: string; name: string }) => Promise<Came> }>()
const emit = defineEmits<{ cancel: [] }>()
useOwnKeys()
interface One { id: string; name: string; type: string; read_only: boolean }
const form = useForm({
  level: props.level, form: 'artifacts.link', of: props.artifact.id, name: `a link of ${visible(props.artifact.name)}`,
  begins: () => ({ type: 'related_to', typed: '', target: null as One | null }), close: () => { emit('cancel') },
})
const { now } = form
const cannot = computed(() => (form.going ? 'It is on its way' : now.target ? null : 'Pick what it links to'))
const add = () => {
  const { type, target } = now
  if (target) void form.send(() => props.add(type, { id: target.id, name: target.name }), { what: `The link to ${visible(target.name)}`, done: 'added' })
}
</script>

<template>
  <div class="form-row">
    <span class="mono">{{ visible(artifact.name) }}</span>
    <select v-model="now.type" aria-label="Link type"><option v-for="one in props.types" :key="one">{{ one }}</option></select>
    <span aria-hidden="true">→</span>
    <ArtifactPicker :key="form.turn" v-model="now.target" :level="level" label="Link target" :except="artifact.id" :begin="now.typed" @typed="now.typed = $event" />
    <KeyButton act="confirm" look="main" :unavailable="cannot" @press="add">Add link</KeyButton>
    <KeyButton act="cancel" @press="emit('cancel')">Cancel</KeyButton>
    <KeptHere :form="form" knows />
  </div>
</template>
