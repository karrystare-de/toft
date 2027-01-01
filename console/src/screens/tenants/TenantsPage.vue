<script setup lang="ts">
// Every tenant, active and archived, and personal: make one, archive one that is finished, and
// bring it back. Global shows the same, and changes nothing.
import { shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import PageTitle from '../../components/PageTitle.vue'
import { pageIn } from '../../levels'
import { useNumbers } from '../global/numbers'
import ArchiveBox from './ArchiveBox.vue'
import NewTenant from './NewTenant.vue'
import type { Tenant } from './shapes'
import { useGroups, useNewTenant, useTenantChanges, useTenants } from './tenants'
import TenantTable from './TenantTable.vue'

defineProps<{ level?: string }>()
const { tenants, next, now, failure } = useTenants()
const { numbers } = useNumbers(() => null)
const { active, archived, mine, line } = useGroups(() => tenants.value)
const { archive, bringBack, paint, makingOf } = useTenantChanges(now)

const asking = shallowRef<Tenant | null>(null)
function archiveIt(tenant: Tenant | null): void {
  if (!tenant) return // a second press on a box that has its answer
  asking.value = null
  void archive(tenant)
}

const { adding, add, make, opens } = useNewTenant(now)
</script>

<template>
  <section class="page">
    <div class="row">
      <div class="grow">
        <PageTitle>Tenants and settings</PageTitle>
        <div class="muted">{{ tenants ? line : failure ? 'The tenants can’t be shown now.' : 'Asking for the tenants…' }}</div>
      </div>
      <KeyButton v-if="level" act="add" look="main" @press="add">New tenant</KeyButton>
    </div>
    <div v-if="!level" class="form-row">
      <span class="grow"><b>Global is read-only.</b> Make, archive or bring back a tenant from Personal.</span>
      <RouterLink class="button" :to="pageIn('personal', 'tenants')">Open in Personal</RouterLink>
    </div>
    <NewTenant v-if="adding" :key="adding" :tenants="tenants ?? []" :next="next" :make="make" :opens="opens" @cancel="adding = 0" />
    <ArchiveBox v-if="asking" :tenant="asking" @keep="asking = null" @act="archiveIt(asking)" />
    <template v-if="tenants">
      <section class="group" aria-label="Active">
        <div class="row tight"><h2>Active</h2><span class="muted small">Open for work</span></div>
        <TenantTable v-if="active.length" :level="level" of="Tenant" :tenants="active" :all="tenants" :numbers="numbers" :making-of="makingOf" @archive="asking = $event" @paint="paint" />
        <p v-else class="none">No active tenant. Make one, or bring back one that is archived.</p>
      </section>
      <section class="group" aria-label="Archived">
        <div class="row tight"><h2>Archived</h2><span class="muted small">Finished: everything can be read, nothing can be changed</span></div>
        <TenantTable v-if="archived.length" archived :level="level" of="Tenant" :tenants="archived" :all="tenants" :numbers="numbers" :making-of="makingOf" @back="bringBack" @paint="paint" />
        <p v-else class="none">Nothing archived. When the work for a tenant is done, archive it: it stays readable, and can be brought back.</p>
      </section>
      <section v-if="mine.length" class="group" aria-label="Your own level">
        <div class="row tight"><h2>Your own level</h2><span class="muted small">Never archived</span></div>
        <TenantTable :level="level" of="Level" :tenants="mine" :all="tenants" :numbers="numbers" :making-of="makingOf" />
      </section>
      <section class="card" aria-label="The global schedule">
        <div class="row">
          <span class="grow">
            <b>In the global schedule a tenant is always busy-only.</b> Global shows when a tenant’s entry is
            and how long it lasts, never what it is. Personal’s entries show in full. There is no
            setting that changes this.
          </span>
          <RouterLink class="button small" :to="pageIn(null)">See the global schedule</RouterLink>
        </div>
      </section>
      <p class="muted small">A tenant keeps its number for good, archived too. Reading this page records no run.</p>
    </template>
  </section>
</template>
