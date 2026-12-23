<script setup lang="ts">
// Make a tenant: a name for good, and what to call it. What a name may be is the server's to say.
import { computed, ref, shallowRef, useId, useTemplateRef } from 'vue'
import { type Failure, failureOf, get, type Issue } from '../../api'
import { useRefused } from '../../changes'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import { copyText } from '../../copy'
import { visible } from '../../text'
import type { NewNames, Tenant } from './shapes'
import { isActive, ofTenants } from './tenants'

/** `make` makes it, and says so; what it gives is why it was not made. */
const props = defineProps<{ tenants: Tenant[]; make: (given: NewNames) => Promise<Failure | null> }>()
const emit = defineEmits<{ cancel: [] }>()
const name = ref('')
const called = ref('')
const id = useId()
const given = (): NewNames => ({ name: name.value.trim(), display_name: called.value.trim() || null })

const making = ref(false)
const { refused, refuse } = useRefused()
async function makeIt(): Promise<void> {
  if (making.value) return
  making.value = true
  refused.value = null
  const wanted = given()
  const failure = await props.make(wanted)
  making.value = false
  if (failure) refuse(failure, `${visible(wanted.name ?? '')} was not made`)
}
const cannot = computed(() => (making.value ? 'It is being made' : name.value.trim() ? null : 'Give it a name first'))

/** What is wrong with the name, shown at it; anything else shows below the fields. */
const NAMED = ['INVALID_NAME', 'TENANT_NAME_RESERVED', 'TENANT_EXISTS']
const wrongName = computed<Issue | null>(() => {
  const failure = refused.value
  if (!failure || !NAMED.includes(failure.code)) return null
  const there = props.tenants.find((one) => one.name === name.value.trim())
  if (failure.code !== 'TENANT_EXISTS' || !there || isActive(there)) return failure
  // `...` leaves out an Error's own message
  return { ...failure, message: failure.message, hint: 'It is archived: bring it back from the list. Or pick another name.' }
})
/** A name that would do, made of what was typed: lower-case, without what a name can't hold. */
const wouldDo = computed(() => {
  if (refused.value?.code !== 'INVALID_NAME') return null
  const text = name.value.trim().normalize('NFD').toLowerCase().replace(/\s+/g, '-').replace(/[^a-z0-9_-]/g, '').replace(/^[_-]+/, '').slice(0, 100)
  return text && text !== name.value.trim() && !props.tenants.some((one) => one.name === text) ? text : null
})
const nameField = useTemplateRef('nameField')
function use(text: string): void {
  name.value = text
  refused.value = null
  nameField.value?.focus() // its button is gone
}

const copied = ref<string | null>(null)
const notCopied = shallowRef<Failure | null>(null)
async function copy(): Promise<void> {
  copied.value = notCopied.value = null
  try {
    const { command } = await get<{ command: string }>(ofTenants('command'), given())
    await copyText(command, 'the command', `Here it is, to select: ${command}`)
    copied.value = command
  } catch (error) {
    notCopied.value = failureOf(error)
  }
}
</script>

<template>
  <FormBox title="New tenant" @cancel="emit('cancel')">
    <p class="muted">A sealed level of its own for one employer: its work, data, logins, documents and tasks.</p>
    <div class="param" :class="{ wrong: wrongName }">
      <div class="param-name"><label :for="id"><b>name</b></label><span class="muted small">required</span></div>
      <div class="param-value">
        <input
          :id="id" ref="nameField" v-model="name" type="text" maxlength="200" autocomplete="one-time-code" autocapitalize="none" spellcheck="false" placeholder="for example dunmore"
          :aria-invalid="!!wrongName" :aria-describedby="wrongName ? `${id}-wrong ${id}-help` : `${id}-help`"
        >
        <div v-if="wrongName" :id="`${id}-wrong`" class="stack">
          <ErrorBox :issue="wrongName" />
          <span v-if="wouldDo" class="row tight">This would do: <KeyButton alike small @press="use(wouldDo)">Use {{ wouldDo }}</KeyButton></span>
        </div>
        <div :id="`${id}-help`" class="muted small">Short, and for good: a tenant can’t be renamed.</div>
      </div>
    </div>
    <div class="param">
      <div class="param-name"><label :for="`${id}-called`"><b>display_name</b></label><span class="muted small">optional</span></div>
      <div class="param-value">
        <input
          :id="`${id}-called`" v-model="called" type="text" maxlength="200" autocomplete="one-time-code" spellcheck="false" placeholder="for example Dunmore Books"
          :aria-describedby="`${id}-called-help`"
        >
        <div :id="`${id}-called-help`" class="muted small">What the console calls it. The name itself when left out.</div>
      </div>
    </div>
    <ErrorBox v-if="refused && !wrongName" :issue="refused" />
    <ErrorBox v-if="notCopied" :issue="notCopied" />
    <p v-if="copied" class="small" role="status">Copied, for bash or PowerShell: <code>{{ visible(copied) }}</code></p>
    <div class="row apart">
      <KeyButton keys="Alt+G" @press="copy">Copy as command</KeyButton>
      <div class="row">
        <KeyButton keys="Escape" @press="emit('cancel')">Cancel</KeyButton>
        <KeyButton keys="Ctrl+Enter" look="main" :unavailable="cannot" @press="makeIt">Make it</KeyButton>
      </div>
    </div>
  </FormBox>
</template>
