<script setup lang="ts">
// An artifact's links, both ways, with their types; add one, and remove one that was not written
// by a module.
import { computed, nextTick, ref, shallowRef, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import { pageIn } from '../../levels'
import { visible } from '../../text'
import LinkForm from './LinkForm.vue'
import type { Artifact, Link } from './shapes'
import type { useChanges } from './changes'

const props = defineProps<{
  level: string; artifact: Artifact; links: Link[]; types: string[]; fixed: string | null
  change: ReturnType<typeof useChanges>
}>()
const out = computed(() => props.links.filter((link) => link.direction === '->'))
const into = computed(() => props.links.filter((link) => link.direction === '<-'))
const sides = computed(() => [
  { name: 'From this', links: out.value, none: 'No links from it yet. Add one: what explains it, what it depends on.' },
  { name: 'To this', links: into.value, none: 'Nothing links to it yet.' },
])
const nameOf = (link: Link) => link.name || link.id
/** Where the other end opens: a run on screen 28, an artifact on its page. */
const addressOf = (link: Link) =>
  link.id.startsWith('run:') ? pageIn(props.level, 'runs', link.id.slice(4)) : pageIn(props.level, 'artifacts', link.id)
const personal = computed(() => props.artifact.id.startsWith('personal:'))
/** Whether the owner may remove it here: a link is of its source's level, so a tenant's own link
 * to one of personal's is, and personal's own is not. */
function mine(link: Link): boolean {
  if (link.written_by !== 'owner' || (props.fixed && !personal.value)) return false
  return link.direction === '->' ? !personal.value : !link.id.startsWith('personal:')
}

const adding = ref(false)
const addButton = useTemplateRef('addButton')
const gone = shallowRef(false)
async function close(): Promise<void> {
  adding.value = false
  await nextTick()
  addButton.value?.focus()
}
async function add(type: string, target: { id: string; name: string }): Promise<void> {
  if (await props.change(['artifacts', props.artifact.id, 'link'], { type, target: target.id }, `Linked ${props.artifact.name} ${type} ${target.name} (artifacts.link).`)) await close()
}
async function remove(link: Link): Promise<void> {
  gone.value = true
  await props.change(['links', link.link_id, 'unlink'], {}, `Removed the link ${link.type} ${nameOf(link)} (artifacts.unlink).`)
  gone.value = false
  addButton.value?.focus()
}
</script>

<template>
  <section class="card" aria-label="Links">
    <div class="row">
      <h2 class="grow">Links</h2>
      <span class="muted small">types come from one fixed list</span>
      <KeyButton v-if="!adding" ref="addButton" keys="Alt+L" small :unavailable="fixed" @press="adding = true">Add link</KeyButton>
    </div>
    <LinkForm v-if="adding" :level="level" :artifact="artifact" :types="types" @add="add" @cancel="close" />
    <div class="cards">
      <div v-for="side in sides" :key="side.name" class="stack grow links">
        <div class="choices-name bare">{{ side.name }} · {{ side.links.length }}</div>
        <div v-for="link in side.links" :key="link.link_id" class="link">
          <span class="link-type">{{ visible(link.type) }}</span>
          <span class="grow">
            <RouterLink v-if="link.status !== 'missing'" :to="addressOf(link)">{{ visible(nameOf(link)) }}</RouterLink>
            <template v-else>{{ visible(link.id) }}</template>
            <template v-if="link.end_type !== '-'">{{ ' ' }}<span class="muted small">{{ visible(link.end_type) }}</span></template>{{ ' ' }}
            <span v-if="link.status === 'missing'" class="broken">Broken: what it points to is gone.{{ mine(link) ? ' Remove it, or add one to what took its place.' : '' }}</span>
            <span v-else-if="link.status === 'unread'" class="muted small">its level could not be read</span>
          </span>
          <span class="muted small">by {{ link.written_by === 'owner' ? 'you' : visible(link.written_by) }}</span>
          <KeyButton v-if="mine(link)" alike small :unavailable="gone ? 'It is being removed' : null" @press="remove(link)">
            Remove<span class="hidden"> {{ visible(link.type) }} {{ visible(nameOf(link)) }}</span>
          </KeyButton>
        </div>
        <span v-if="!side.links.length" class="muted">{{ side.none }}</span>
      </div>
    </div>
  </section>
</template>
