<script setup lang="ts">
// One tenant, or personal: its dates, what it holds, its promote word list, and what Global shows
// of it. The words show in its own level; in another one, and in Global, only how many there are.
import { computed, ref, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import { LEVELS } from '../../acts'
import EmptyState from '../../components/EmptyState.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import LevelSquare from '../../components/LevelSquare.vue'
import PageTitle from '../../components/PageTitle.vue'
import StatusPill from '../../components/StatusPill.vue'
import TimeOf from '../../components/TimeOf.vue'
import { followLost } from '../../focus'
import { pageIn } from '../../levels'
import { visible } from '../../text'
import { wholeMoment } from '../../time'
import { useTitle } from '../../title'
import { heldBy, useNumbers } from '../global/numbers'
import { holds, lastActive } from '../global/words'
import ArchiveBox from './ArchiveBox.vue'
import ColourPick from './ColourPick.vue'
import OwnWords from './OwnWords.vue'
import StartAgain from './StartAgain.vue'
import { calledOf, counted, isActive, useTenantChanges, useTenants } from './tenants'

const props = defineProps<{ level?: string; name: string }>()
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
  return active.value ? 'Open for work.' : 'Finished: everything in it can be read, nothing in it can be changed.'
})

const { archive, bringBack, paint, makingOf } = useTenantChanges(now)
/** The key that opens it. */
const its = computed(() => tenant.value && LEVELS[tenant.value.number - 1])
const asking = ref(false)
const archiveButton = useTemplateRef('archiveButton')
// what an archived tenant has no button for may have had it
followLost(tenants, () => archiveButton.value)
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
            <PageTitle>{{ visible(calledOf(tenant)) }}</PageTitle>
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
          <OwnWords v-if="own" :tenant="tenant" @changed="read" />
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
              <dt>Created</dt><dd><TimeOf :at="tenant.created_at" /></dd>
              <template v-if="!tenant.personal">
                <dt>Archived</dt><dd><TimeOf v-if="tenant.archived_at" :at="tenant.archived_at" /><template v-else>no</template></dd>
              </template>
              <dt>Last active</dt><dd :title="moment ? wholeMoment(moment) : undefined">{{ lastActive(numbers, name) }}</dd>
              <dt>Holds</dt><dd>{{ holds(numbers, name) }}</dd>
              <dt>Kept in</dt><dd><code>tenants/{{ shown }}</code></dd>
            </dl>
          </section>
          <StartAgain v-if="active && !tenant.personal" :name="name" :fixed="!level" :own="own" />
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
