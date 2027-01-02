<script setup lang="ts">
// Make a tenant: a name for good, and what to call it. What a name may be is the server's to say.
import { computed, ref, shallowRef, useId, useTemplateRef } from 'vue'
import { LEVELS } from '../../acts'
import { type Failure, failureOf, get, type Issue } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeptHere from '../../components/KeptHere.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import LevelSquare from '../../components/LevelSquare.vue'
import { copyText } from '../../copy'
import { useForm } from '../../forms'
import { visible } from '../../text'
import { toneOf } from '../../tones'
import type { Coming, NewNames, Tenant } from './shapes'
import { isActive, ofTenants } from './tenants'

/** `first`: there is no other, and Personal comes with it. `next`: what it gets, when that is known. `make` makes it, and says so; what it gives is why it was
 * not made. `opens` is told of one that its reader waited for, once this is gone. */
const props = defineProps<{ first?: boolean; tenants: Tenant[]; next: Coming | null; make: (given: NewNames) => Promise<Failure | true>; opens: (name: string) => unknown }>()
const emit = defineEmits<{ cancel: [] }>()
const form = useForm({ level: null, form: 'tenants.create', name: 'a new tenant', begins: () => ({ name: '', called: '' }), close: () => { emit('cancel') } })
const { now } = form
const mark = computed(() => props.next && { name: '', ...props.next })
const its = computed(() => props.next && LEVELS[props.next.number - 1])
const id = useId()
const given = (): NewNames => ({ name: now.name.trim(), display_name: now.called.trim() || null })

async function makeIt(): Promise<void> {
  const [wanted, { make, opens }] = [given(), props]
  if (await form.send(() => make(wanted), { what: visible(wanted.name ?? ''), done: 'made' })) opens(wanted.name ?? '')
}
const cannot = computed(() => (form.going ? 'It is being made' : now.name.trim() ? null : 'Give it a name first'))

/** What is wrong with the name, shown at it; anything else shows below the fields. */
const NAMED = ['INVALID_NAME', 'TENANT_NAME_RESERVED', 'TENANT_EXISTS']
const wrongName = computed<Issue | null>(() => {
  const failure = form.refused
  if (!failure || !NAMED.includes(failure.code)) return null
  const there = props.tenants.find((one) => one.name === now.name.trim())
  if (failure.code !== 'TENANT_EXISTS' || !there || isActive(there)) return failure
  // `...` leaves out an Error's own message
  return { ...failure, message: failure.message, hint: 'It is archived: bring it back from the list. Or pick another name.' }
})
/** The name that would do, where the refusal's hint has one: `Try acme-retail: toft tenant …`. */
const wouldDo = computed(() => /\bTry ([a-z0-9_-]+): /.exec(form.refused?.hint ?? '')?.[1])
const nameField = useTemplateRef('nameField')
function use(text: string): void {
  now.name = text
  form.refused = null
  nameField.value?.focus() // its button is gone
}

const copied = ref<string | null>(null)
const notCopied = shallowRef<Failure | null>(null)
async function copy(): Promise<void> {
  copied.value = notCopied.value = null
  try {
    const { command } = await get<{ command: string }>(ofTenants('command'), given())
    await copyText(command, 'the command', `Here it is, to select: ${command}`, null)
    copied.value = command
  } catch (error) {
    notCopied.value = failureOf(error)
  }
}
</script>

<template>
  <FormBox title="New tenant" @cancel="emit('cancel')">
    <KeptHere :form="form" />
    <p class="muted">A sealed level of its own for one employer: its work, data, logins, documents and tasks.</p>
    <p v-if="first" class="personal-note small">Your own level, Personal, is made with this first tenant.</p>
    <div class="param" :class="{ wrong: wrongName }">
      <div class="param-name"><label :for="id"><b>name</b></label><span class="muted small">required</span></div>
      <div class="param-value">
        <input
          :id="id" ref="nameField" v-model="now.name" type="text" maxlength="200" autocomplete="one-time-code" form="nowhere" autocapitalize="none" spellcheck="false" placeholder="for example dunmore"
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
          :id="`${id}-called`" v-model="now.called" type="text" maxlength="200" autocomplete="one-time-code" form="nowhere" spellcheck="false" placeholder="for example Dunmore Books"
          :aria-describedby="`${id}-called-help`"
        >
        <div :id="`${id}-called-help`" class="muted small">What the console calls it. The name itself when left out.</div>
      </div>
    </div>
    <div v-if="mark" class="stack coming" :class="toneOf(mark)">
      <span class="row tight">It gets <LevelSquare :of="mark" /> <b class="level-name">{{ visible(mark.colour) }}</b> <template v-if="its">and the key <KeyHint :act="its" said /></template><template v-else>and no key: they end at 9, and Ctrl+K finds it</template></span>
      <span class="muted small">toft gives the first free colour and the lowest free number. The number is for good; the colour can be changed later.</span>
    </div>
    <ErrorBox v-if="form.refused && !wrongName" :issue="form.refused" />
    <ErrorBox v-if="notCopied" :issue="notCopied" />
    <p v-if="copied" class="small" role="status">Copied, for bash or PowerShell: <code>{{ visible(copied) }}</code></p>
    <div class="row apart">
      <KeyButton act="copyCall" @press="copy">Copy as command</KeyButton>
      <div class="row">
        <KeyButton act="cancel" @press="emit('cancel')">Cancel</KeyButton>
        <KeyButton act="doIt" look="main" :unavailable="cannot" @press="makeIt">Make it</KeyButton>
      </div>
    </div>
  </FormBox>
</template>
