<script setup lang="ts">
// A new document as it would be made of the template now, saved or not: what is filled in, the kind
// and its fields. Nothing is made here.
import { computed, ref, useId } from 'vue'
import { shortDay } from '../../days'
import { visible } from '../../text'
import { midnight } from '../../time'
import { saidOf, useTaking } from '../designs/initiatives'
import { nameOf } from '../initiatives/initiatives'
import { filled, NO_INITIATIVE, shownLines, usedIn } from './rules'
import type { Own } from './working'

const props = defineProps<{ level: string; kind: string; text: string; fields: readonly Own[] }>()
const LINES = 200 // that show: the rest is the text beside it
const [titleId, initiativeId] = [useId(), useId()]
const title = ref('')
const initiative = ref('')
const offered = useTaking(() => props.level)
const takes = computed(() => usedIn(props.text))
const called = computed(() => title.value.trim() || 'Its title')
const into = computed(() => offered.value.find(({ id }) => id === initiative.value))
const lines = computed(() => shownLines(filled(props.text, { date: shortDay(midnight(), ''), title: called.value, initiative: into.value ? nameOf(into.value) : NO_INITIATIVE })))
</script>

<template>
  <section class="card" aria-label="A new one, made now">
    <h2>A new one, made now</h2>
    <div class="row">
      <label class="template-try" :for="titleId">Try it with a title<input :id="titleId" v-model="title" type="text" class="line" maxlength="200" autocomplete="one-time-code" form="nowhere"></label>
      <label v-if="takes.includes('initiative') && offered.length" class="template-try" :for="initiativeId">and an initiative
        <select :id="initiativeId" v-model="initiative" aria-label="and an initiative">
          <option value="">none</option>
          <option v-for="one in offered" :key="one.id" :value="one.id">{{ saidOf(one, false) }}</option>
        </select>
      </label>
    </div>
    <div class="template-new" role="group" aria-label="What it starts with" tabindex="0">
      <div class="row tight"><b class="grow">{{ visible(called) }}</b><span class="pill is-quiet">{{ visible(kind) }}</span><span v-for="field in fields" :key="field.name" class="pill is-quiet">{{ visible(field.name) }}: {{ visible(field.default) }}</span></div>
      <p v-for="(line, at) in lines.slice(0, LINES)" :key="at" :class="`is-${line.is}`">{{ visible(line.text) || ' ' }}</p>
      <p v-if="lines.length > LINES" class="muted small">And {{ lines.length - LINES }} more lines.</p>
    </div>
    <p class="muted small">Nothing is made here. A document that is there never changes with its template.</p>
  </section>
</template>
