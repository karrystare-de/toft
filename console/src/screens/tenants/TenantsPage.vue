<script setup lang="ts">
// Every tenant, active and archived, and personal: make one, archive one that is finished, and
// bring it back. Global shows the same, and changes nothing.
import { onBeforeUnmount, ref, shallowRef, useTemplateRef } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { type Failure, failureOf, post } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import { followLost } from '../../focus'
import { pageIn, withQuery } from '../../levels'
import { changed } from '../../notices'
import { takenBack, type Told } from '../../undos'
import ArchiveBox from './ArchiveBox.vue'
import NewTenant from './NewTenant.vue'
import type { Changed, NewNames, Tenant } from './shapes'
import { ofTenants, openRun, opensIt, useGroups, useTenantChanges, useTenants } from './tenants'
import TenantTable from './TenantTable.vue'

const props = defineProps<{ level?: string }>()
const router = useRouter()
const { tenants, next, now, failure } = useTenants()
const { active, archived, mine, line } = useGroups(() => tenants.value)
const { archive, bringBack, paint, making } = useTenantChanges(now)

const asking = shallowRef<Tenant | null>(null)
const box = useTemplateRef('box')
// the row of a tenant that was archived or brought back, here or elsewhere, is in another table
followLost(tenants, (had) => {
  const name = had.closest<HTMLElement>('[data-tenant]')?.dataset.tenant
  const row = [...box.value?.querySelectorAll<HTMLElement>('[data-tenant]') ?? []].find((one) => one.dataset.tenant === name)
  return row?.querySelector('a')
})
function archiveIt(tenant: Tenant): void {
  asking.value = null
  void archive(tenant)
}

const adding = ref(0) // which form is open, by its number: 0 is none
let forms = 0
const add = () => { adding.value = forms += 1 }
let left = false
onBeforeUnmount(() => { left = true })
/** Make a tenant and say so, wherever the reader is by then. Its own page opens for one who
 * waited for it at the form. Gives why it was not made. */
async function make(given: NewNames): Promise<Failure | null> {
  const form = adding.value
  let made: Changed & Told
  try {
    made = await post<Changed & Told>(ofTenants(), given)
  } catch (error) {
    return failureOf(error)
  }
  const waited = adding.value === form
  if (waited) adding.value = 0
  changed(`Made ${made.name}: ${made.colour}, number ${made.number}`, takenBack(made), { hint: opensIt(made.number), act: openRun(router, made.name, made.run_id) })
  await now()
  if (waited && !adding.value && !left) await router.push(withQuery(pageIn(props.level ?? null, 'tenants', made.name), { new: 'yes' }))
  return null
}
</script>

<template>
  <section ref="box" class="page">
    <div class="row">
      <div class="grow">
        <h1>Tenants and settings</h1>
        <div class="muted">{{ tenants ? line : failure ? 'The tenants can’t be shown now.' : 'Asking for the tenants…' }}</div>
      </div>
      <KeyButton v-if="level" act="add" look="main" @press="add">New tenant</KeyButton>
    </div>
    <div v-if="!level" class="form-row">
      <span class="grow"><b>Global is read-only.</b> Make, archive or bring back a tenant from Personal.</span>
      <RouterLink class="button" :to="pageIn('personal', 'tenants')">Open in Personal</RouterLink>
    </div>
    <NewTenant v-if="adding" :key="adding" :tenants="tenants ?? []" :next="next" :make="make" @cancel="adding = 0" />
    <ArchiveBox v-if="asking" :tenant="asking" @keep="asking = null" @act="archiveIt(asking)" />
    <template v-if="tenants">
      <section class="group" aria-label="Active">
        <div class="row tight"><h2>Active</h2><span class="muted small">Open for work</span></div>
        <TenantTable v-if="active.length" :level="level" of="Tenant" :tenants="active" :all="tenants" :making="making" @archive="asking = $event" @paint="paint" />
        <p v-else class="none">No active tenant. Make one, or bring back one that is archived.</p>
      </section>
      <section class="group" aria-label="Archived">
        <div class="row tight"><h2>Archived</h2><span class="muted small">Finished: everything can be read, nothing can be changed</span></div>
        <TenantTable v-if="archived.length" :level="level" of="Tenant" :tenants="archived" :all="tenants" :making="making" @back="bringBack" @paint="paint" />
        <p v-else class="none">Nothing archived. When the work for a tenant is done, archive it: it stays readable, and can be brought back.</p>
      </section>
      <section v-if="mine.length" class="group" aria-label="Your own level">
        <div class="row tight"><h2>Your own level</h2><span class="muted small">Never archived</span></div>
        <TenantTable :level="level" of="Level" :tenants="mine" :all="tenants" :making="making" />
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
