<script setup lang="ts">
// One tenant, or personal: its dates, what it holds, its promote word list, and what Global shows
// of it. The words show in its own level; in another one, and in Global, only how many there are.
import { computed, ref, useTemplateRef } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { LEVELS } from '../../acts'
import EmptyState from '../../components/EmptyState.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import LevelSquare from '../../components/LevelSquare.vue'
import StatusPill from '../../components/StatusPill.vue'
import { followLost } from '../../focus'
import { pageIn } from '../../levels'
import { visible } from '../../text'
import { startedAt, wholeMoment } from '../../time'
import { useTitle } from '../../title'
import { heldBy, useNumbers } from '../global/numbers'
import { holds, lastActive } from '../global/words'
import ArchiveBox from './ArchiveBox.vue'
import ColourPick from './ColourPick.vue'
import OwnWords from './OwnWords.vue'
import { calledOf, counted, isActive, useTenantChanges, useTenants } from './tenants'

const props = defineProps<{ level?: string; name: string }>()
const route = useRoute()
const { tenants, now, read, failure } = useTenants()
const tenant = computed(() => tenants.value?.find((one) => one.name === props.name) ?? null)
const { numbers } = useNumbers(() => [props.name], { one: true })
const moment = computed(() => heldBy(numbers.value, props.name)?.last_active)
useTitle(() => tenant.value && calledOf(tenant.value))
const active = computed(() => !!tenant.value && isActive(tenant.value))
const own = computed(() => props.level === props.name)
const shown = computed(() => visible(props.name))
const said = computed(() => {
  if (tenant.value?.personal) return 'What you keep from job to job.'
  if (!active.value) return 'Finished: everything in it can be read, nothing in it can be changed.'
  return isNew.value ? 'Open for work, with nothing in it yet.' : 'Open for work.'
})
/** It was made just now, and has no words yet: say what to do first. */
const isNew = computed(() => 'new' in route.query && active.value && !tenant.value?.word_count)

const { archive, bringBack, paint, makingOf } = useTenantChanges(now)
/** The key that opens it. */
const its = computed(() => tenant.value && LEVELS[tenant.value.number - 1])
const asking = ref(false)
const archiveButton = useTemplateRef('archiveButton')
// what an archived tenant has no button for may have had it
followLost(tenants, () => archiveButton.value)
const words = useTemplateRef('words')
</script>

<template>
  <section class="page">
    <div class="crumbs">
      <RouterLink :to="pageIn(level ?? null, 'tenants')">Tenants and settings</RouterLink><span>›</span><span>{{ shown }}</span>
    </div>
    <EmptyState v-if="!tenant" :title="tenants ? `There is no tenant ${shown}` : failure ? 'The tenants can’t be shown now' : 'Asking for the tenant…'">
      <RouterLink v-if="tenants" :to="pageIn(level ?? null, 'tenants')">See the tenants there are</RouterLink>
    </EmptyState>
    <template v-else>
      <div class="row" data-del>
        <div class="grow">
          <div class="row">
            <LevelSquare :of="tenant" />
            <h1>{{ visible(calledOf(tenant)) }}</h1>
            <span class="tag mono">{{ shown }}</span>
            <StatusPill :status="tenant.status" />
          </div>
          <div class="muted">{{ said }}</div>
        </div>
        <!-- one button for both, so the focus stays on it -->
        <KeyButton v-if="level && !tenant.personal" ref="archiveButton" :act="active ? 'remove' : 'restore'" :look="active ? 'danger' : 'plain'" :unavailable="makingOf(tenant.name)" @press="active ? (asking = true) : bringBack(tenant)">
          {{ active ? 'Archive' : 'Bring back' }}
        </KeyButton>
      </div>
      <ArchiveBox v-if="asking" :tenant="tenant" @keep="asking = false" @act="asking = false; archive(tenant)" />
      <section v-if="isNew" class="card" aria-label="What to do first">
        <span><b>{{ visible(calledOf(tenant)) }} is made, and empty.</b> Three things to do first:</span>
        <ol class="steps">
          <li><div class="row">
            <span class="grow"><b>Add a profile</b> <span class="muted">Where its first system is, and who logs in.</span></span>
            <RouterLink class="button small" :to="pageIn(name, 'vault')">Open the vault</RouterLink>
          </div></li>
          <li><div class="row">
            <span class="grow"><b>Give it a word list</b> <span class="muted">So that promote knows what is theirs, from the first day.</span></span>
            <KeyButton v-if="own" alike small @press="words?.edit()">Add the words</KeyButton>
            <RouterLink v-else class="button small wraps" :to="pageIn(name, 'tenants', name)">Add the words in {{ shown }}</RouterLink>
          </div></li>
          <li><div class="row">
            <span class="grow"><b>Start a notebook</b> <span class="muted">The first call makes what it needs.</span></span>
            <RouterLink class="button small" :to="pageIn(name, 'notebooks')">Open Notebooks</RouterLink>
          </div></li>
        </ol>
      </section>
      <div class="cards">
        <section v-if="tenant.personal" class="card double" aria-label="Your own level">
          <h2>Your own level</h2>
          <p>
            Every tenant can read what Personal keeps, and only a session in Personal changes it. It was
            made with your first tenant and can’t be archived. It has no word list: nothing is promoted
            out of it.
          </p>
        </section>
        <section v-else class="card double" aria-label="Promote word list">
          <OwnWords v-if="own" ref="words" :tenant="tenant" @changed="read" />
          <template v-else>
            <div class="row"><h2>Promote word list</h2><span class="muted small">{{ counted(tenant.word_count, 'word') }}</span></div>
            <p v-if="tenant.word_count">The words themselves show only in {{ shown }}: no other level may read them.</p>
            <p v-else-if="active">It has no words yet. They are added in {{ shown }}, and show nowhere else.</p>
            <p v-else>It has no words. It is archived: bring it back to add some.</p>
            <div><RouterLink class="button wraps" :to="pageIn(name, 'tenants', name)">Open in {{ shown }}</RouterLink></div>
          </template>
          <p class="muted small">
            Looked for whatever the list says: {{ shown }}<template v-if="tenant.display_name"> and {{ visible(calledOf(tenant)) }}</template>,
            credentials, email addresses, IP addresses and hostnames.
          </p>
        </section>
        <div class="stack grow">
          <section class="card" aria-label="Facts">
            <h2>Facts</h2>
            <dl>
              <dt>Number</dt><dd>{{ tenant.number }}, for good: <template v-if="its"><KeyHint class="level-key" :act="its" said /> opens it</template><template v-else>no key, and Ctrl+K opens it</template></dd>
              <dt>Colour</dt>
              <dd v-if="tenant.personal">always this one</dd>
              <dd v-else-if="level"><ColourPick :tenant="tenant" :tenants="tenants ?? []" :unavailable="makingOf(tenant.name)" @pick="paint(tenant, $event)" /></dd>
              <dd v-else>{{ visible(tenant.colour ?? '') }}</dd>
              <dt>Created</dt><dd :title="wholeMoment(tenant.created_at)">{{ startedAt(tenant.created_at) }}</dd>
              <template v-if="!tenant.personal">
                <dt>Archived</dt><dd :title="tenant.archived_at ? wholeMoment(tenant.archived_at) : undefined">{{ tenant.archived_at ? startedAt(tenant.archived_at) : 'no' }}</dd>
              </template>
              <dt>Last active</dt><dd :title="moment ? wholeMoment(moment) : undefined">{{ lastActive(numbers, name) }}</dd>
              <dt>Holds</dt><dd>{{ holds(numbers, name) }}</dd>
              <dt>Kept in</dt><dd><code>tenants/{{ shown }}</code></dd>
            </dl>
          </section>
          <section class="card" aria-label="The global schedule">
            <h2>In the global schedule</h2>
            <p v-if="tenant.personal">Personal’s entries show there in full: it is your own level.</p>
            <p v-else>
              <b>Always busy-only:</b> when {{ shown }}’s entries are and how long they last, never what they
              are. There is no setting that changes this.
            </p>
          </section>
        </div>
      </div>
    </template>
  </section>
</template>
