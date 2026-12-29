<script setup lang="ts">
// What a form (`forms.ts`) says of what is typed in it: that it is there from before, what was changed under
// it since, and what was sent from it and refused while the next one was typed.
import { visible } from '../text'
import type { Failure } from '../api'
import { butFor, type Lost } from '../keptforms'
import KeyButton from './KeyButton.vue'
import SaidWords from './SaidWords.vue'

interface Aside { now: object; was: object; why: Failure | null }
defineProps<{
  form: {
    isTyped?: boolean; isBack?: boolean; lacks?: Lost
    newer?: readonly { field: string; there: unknown }[]
    asides: readonly Aside[]
    settle?: (field: string, takes: boolean) => void
    startOver?: () => void
    takeUp: (one: never) => void
    throwAway: (one: never) => void
  }
  /** What each field is called in a sentence: `title`. None: as it is called in the form. */
  names?: Record<string, string>
  /** What it is of is a draft on the server, which has a line of its own (`DraftLine.vue`). */
  drafted?: boolean
  /** What it says of them in place of that they are filled in, where nothing of it is to be seen yet. */
  told?: string | null
  /** The form says itself what was changed under it. */
  knows?: boolean
}>()
const LONGEST = 80 // characters of it that show
/** What a field says, in words: what was picked by its name, and of several that are one field each that says something. */
function textOf(what: unknown): string {
  if (typeof what !== 'object' || !what) return String(what ?? '')
  return 'name' in what ? String(what.name) : Object.values(what).filter(Boolean).map(textOf).join(', ')
}
const said = (what: unknown): string => visible(textOf(what).slice(0, LONGEST))
/** What was typed in one that waits, in a line. */
function words({ now, was }: Aside): string {
  const before = was as Record<string, unknown>
  return Object.entries(now).filter(([name, value]) => value && JSON.stringify(value) !== JSON.stringify(before[name])).map(([, value]) => said(value)).join(', ')
}
</script>

<template>
  <span v-if="form.isBack && form.isTyped" class="row tight small kept-here">
    <span v-if="told">{{ told }}</span>
    <span v-else>Filled in as you left it{{ butFor(form.lacks?.what) }}{{ form.lacks ? ': type that again' : '' }}.</span>
    <KeyButton v-if="!drafted" alike small @press="form.startOver?.()">Start over</KeyButton>
  </span>
  <span v-for="{ field, there } in knows ? [] : form.newer ?? []" :key="field" class="row tight small changed-since" role="alert">
    <span><b>The {{ names?.[field] ?? field.replace('settings.', '') }} was changed since you began.</b> {{ said(there) ? `It says now: ${said(there)}` : 'It is empty now.' }}</span>
    <KeyButton alike small @press="form.settle?.(field, true)">Take that</KeyButton>
    <KeyButton alike small @press="form.settle?.(field, false)">Go on with mine</KeyButton>
  </span>
  <span v-for="(one, at) in form.asides" :key="at" class="row tight small kept-here">
    <span><b>Not done, and still here:</b> “{{ words(one) }}”.<template v-if="one.why"><span class="hidden"> </span> <SaidWords :text="one.why.message" />.</template></span>
    <KeyButton alike small @press="form.takeUp(one as never)">Put it in the form</KeyButton>
    <KeyButton alike small @press="form.throwAway(one as never)">Discard</KeyButton>
  </span>
</template>
