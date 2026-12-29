<script setup lang="ts">
// A secret, typed hidden: the field shows nothing of it, not even how long it is, and beside it
// stands that something is typed. It is in the page's memory until the call starts or the page is
// left, and nowhere else. One of more than one line (a key file's text) is pasted whole: the
// browser's own hidden field would drop its line ends.
import { computed } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import { useHidden } from '../../forms'

/** `field`: what the form calls it, so that it is not kept with the rest. `kept`: what is so while nothing is
 * typed, for `nothing typed`. */
const props = defineProps<{ id: string; field: string; value: string; label: string; describedBy: string; invalid: boolean; placeholder?: string; kept?: string }>()
const emit = defineEmits<{ set: [text: string] }>()
useHidden(props.field)
/** By `v-model`, which gives the field its text alone: a bound `value` is an attribute too, and
 * would be in the page's HTML, which a browser can save to a file. */
const text = computed({ get: () => props.value, set: (now) => emit('set', now) })
const lines = computed(() => props.value.split('\n').length)
const said = computed(() => (props.value ? 'typed, hidden' : props.kept ?? 'nothing typed'))
function pasted(event: ClipboardEvent): void {
  const text = event.clipboardData?.getData('text') ?? ''
  if (!/[\r\n]/.test(text.trimEnd())) return
  event.preventDefault()
  emit('set', text.replace(/\r\n?/g, '\n'))
}
</script>

<template>
  <span v-if="lines > 1" class="row tight">
    <span class="pill is-quiet">{{ lines }} lines pasted, hidden</span>
    <KeyButton alike small :label="`Clear ${label}`" @press="emit('set', '')">Clear</KeyButton>
  </span>
  <span v-else class="typed-hidden">
    <input
      :id="id" v-model="text" class="no-ink" type="password" autocomplete="new-password" spellcheck="false" :aria-label="label" :placeholder="placeholder"
      :aria-describedby="`${describedBy} ${id}-said`" :aria-invalid="invalid" @paste="pasted"
    >
    <span :id="`${id}-said`" class="small" :class="{ 'is-typed': value }">{{ said }}</span>
  </span>
</template>
