<script setup lang="ts">
// The name of a filtered list's pin. Without one it is called by its page and its filter, which a menu has little
// room for.
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import ErrorBox from '../components/ErrorBox.vue'
import FormBox from '../components/FormBox.vue'
import KeptHere from '../components/KeptHere.vue'
import KeyButton from '../components/KeyButton.vue'
import { orWhy, useForm } from '../forms'
import { labelOf } from '../levels'
import { usePages } from '../pages'
import { usePinning } from '../pinning'
import { visible } from '../text'

/** `page`: its address after the level, with its filter. */
const props = defineProps<{ level: string; page: string }>()
const emit = defineEmits<{ cancel: [] }>()
const LONGEST = 60 // characters, as `artifacts.views` has it
const { rename } = usePinning(() => props.level)
const { pages } = usePages(() => props.level) // which may not be the one that is open
const pin = computed(() => pages.value?.pins.find((one) => one.page === props.page))
const title = computed<string>((was) => (pin.value ? visible(pin.value.title) : was ?? '')) // it may be taken off meanwhile
const route = useRoute()
/** Another level may be open by the time that the notice of the pin is answered. */
const where = computed(() => (route.params.level === props.level ? '' : `In ${visible(labelOf(props.level))}: `))
const form = useForm({ level: props.level, form: 'pin.name', of: props.page, name: 'the name of a pin', begins: () => ({ name: pin.value?.own_name ?? '' }), typesOn: true, close: () => { emit('cancel') } })
const { now } = form
const save = () => {
  const name = now.name.trim()
  if (name === (pin.value?.own_name ?? '')) return emit('cancel')
  void form.send(orWhy((refused) => rename(props.page, name, refused)), { what: name ? `“${visible(name)}”` : 'The pin’s own name', done: 'kept' })
}
</script>

<template>
  <FormBox title="Name of this pin" @cancel="emit('cancel')">
    <KeptHere :form="form" />
    <p class="muted">{{ where }}{{ title }}</p>
    <input v-model="now.name" class="line" type="text" aria-label="Name of this pin" :placeholder="title" :maxlength="LONGEST" autocomplete="one-time-code" form="nowhere" :aria-invalid="!!form.refused">
    <p class="muted small">Left empty, it is called by its page and its filter.</p>
    <ErrorBox v-if="form.refused" :issue="form.refused" />
    <div class="row end">
      <KeyButton act="cancel" @press="emit('cancel')">Cancel</KeyButton>
      <KeyButton act="confirm" look="main" :unavailable="form.going ? 'It is on its way' : null" @press="save">Keep the name</KeyButton>
    </div>
  </FormBox>
</template>
