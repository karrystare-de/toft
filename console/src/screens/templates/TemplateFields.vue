<script setup lang="ts">
// The fields that a new document of the kind has: the built-in ones, which toft reads itself, and the
// level's own, added and changed here. Nothing of it is the template before Save.
import { computed, ref } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import { changed } from '../../notices'
import { visible } from '../../text'
import { changedSince } from '../../undos'
import FieldForm from './FieldForm.vue'
import { isSameField, type Own, type Working } from './working'

const props = defineProps<{ level: string; working: Working }>()
const builtin = computed(() => props.working.page?.fields.filter(({ own }) => !own) ?? [])
const own = computed(() => props.working.now.own)
const isDesign = computed(() => props.working.kind === 'design')
const names = computed(() => [...builtin.value, ...own.value].map(({ name }) => name))
const form = ref<{ was?: Own } | null>(null)

const called = (all: readonly Own[], name: string) => all.find((one) => one.name === name)
const isStill = (one?: Own, other?: Own) => (one && other ? isSameField(one, other) : one === other)
/** Have `next`, which differs in the field `name` alone. Its Undo is of that one, and leaves the others as they are. */
function have(next: Own[], name: string, said: string): void {
  const { working } = props
  const [was, left, at] = [called(own.value, name), called(next, name), own.value.findIndex((one) => one.name === name)]
  working.type({ ...working.now, own: next })
  changed(`${said} Save to keep it.`, working.undoing(() => {
    const there = working.now.own
    if (!isStill(called(there, name), left)) throw changedSince(`the field ${name} was changed since`)
    const others = there.filter((one) => one.name !== name)
    working.type({ ...working.now, own: was ? [...others.slice(0, at), was, ...others.slice(at)] : others })
    return undefined
  }))
}
function kept(field: Own): void {
  const { was } = form.value ?? {}
  form.value = null
  if (!was) have([...own.value, field], field.name, `Added the field ${field.name}.`)
  else if (!isSameField(was, field)) have(own.value.map((one) => (one.name === was.name ? field : one)), field.name, `Changed the field ${field.name}.`)
}
const takeOut = (field: Own) => have(own.value.filter(({ name }) => name !== field.name), field.name, `Took out the field ${field.name}.`)
</script>

<template>
  <section class="card" aria-label="Fields">
    <div class="row">
      <div class="grow"><h2>Fields</h2><span class="muted small">A {{ visible(working.kind) }} document has</span></div>
      <KeyButton v-if="!isDesign && !working.isTheirs" act="addField" small :unavailable="working.fixed" @press="form = {}">Add a field…</KeyButton>
    </div>
    <div v-if="names.length" class="scroll">
      <table class="template-fields" aria-label="Fields">
        <thead><tr><th v-for="head in ['Field', 'One of', 'Starts as', '']" :key="head" scope="col"><span :class="{ hidden: !head }">{{ head || 'Change it' }}</span></th></tr></thead>
        <tbody>
          <tr v-for="field in builtin" :key="field.name">
            <td><b>{{ visible(field.name) }}</b><div class="muted small">{{ visible(field.help) }}</div></td><td>{{ visible(field.choices.join(', ')) }}</td><td>{{ visible(field.default) }}</td>
            <td><span class="muted small" title="toft reads this one itself, so it stays">built in</span></td>
          </tr>
          <tr v-for="field in own" :key="field.name">
            <td><b>{{ visible(field.name) }}</b><div v-if="field.help" class="muted small">{{ visible(field.help) }}</div></td><td>{{ visible(field.choices.join(', ')) }}</td><td>{{ visible(field.default) }}</td>
            <td><span v-if="!working.isTheirs" class="row tight"><KeyButton alike small :unavailable="working.fixed" @press="form = { was: field }">Edit…<span class="hidden">: {{ visible(field.name) }}</span></KeyButton><KeyButton alike small look="icon" :label="`Take out the field ${visible(field.name)}`" :unavailable="working.fixed" @press="takeOut(field)">×</KeyButton></span></td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-if="isDesign" class="muted small">The five templates of a design share its one field, and take no other: tags say the rest.</p>
    <p v-else-if="!own.length" class="muted small">None of its own. Add one when you keep looking for documents by it, such as how a decision ended.</p>
    <FieldForm v-if="form" :level="level" :kind="working.kind" :was="form.was" :taken="names" @cancel="form = null" @kept="kept" />
  </section>
</template>
