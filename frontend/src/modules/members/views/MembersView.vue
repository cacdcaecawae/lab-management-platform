<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { membersApi } from '@/modules/members/api'
import type { Identity, MemberListItem, MemberStatus } from '@/api/types'
import { useDirectory } from '@/composables/useOptions'
import { usePagedList } from '@/composables/usePagedList'
import { useLiveSearch } from '@/composables/useLiveSearch'
import { suggest } from '@/api/suggestions'
import { useAuthStore } from '@/stores/auth'
import { IDENTITY_LABELS, MEMBER_STATUS, ROLE_LABELS, identitiesOf, permissionsOf, renamedMessage } from '@/utils/format'
import { authApi } from '@/api/auth'
import TwoFactorDialog from '@/components/TwoFactorDialog.vue'
import { showError, useFieldErrors } from '@/utils/errors'
import { changed } from '@/utils/changed'
import StorageUsage from '@/components/StorageUsage.vue'
import MemberSignups from '@/modules/members/components/MemberSignups.vue'
import AccountLabel from '@/components/AccountLabel.vue'
import PageToolbar from '@/components/PageToolbar.vue'
import FormDialog from '@/components/FormDialog.vue'
import { ArrowDown, ChatDotRound, Download, EditPen, Key, Message, Phone, PieChart, Plus, School } from '@element-plus/icons-vue'
import IconButton from '@/components/IconButton.vue'

// Base role and the 管理员 / 终审人 tags decide what one may do; identity, year, status and 词条 only describe the
// person (the roles-and-identity note). Managers edit students; the 终审人 gives or takes back the 管理员 tag.
const auth = useAuthStore()
const storageOpen = ref(false)
const isManager = computed(() => auth.isManager)
const memberName = (name: string, id: number) => name.trim() || `成员 ${id}`

const filters = reactive({ search: '', role: '', identity: '', flag: '', tag: '', year: '' as number | '', status: 'active' })
const keyword = useLiveSearch(filters)
const { items, count, page, pageSize, loading, load, sort } = usePagedList(membersApi.list, filters)
const { list: everyone, reload: reloadDirectory } = useDirectory(() => membersApi.list({ page_size: 100 }))
function refreshMembers() {
  load()
  reloadDirectory() // a new year or tag may have appeared outside the visible page
}
const tagOptions = computed(() => [...new Set(everyone.value.flatMap((m) => m.tags))].sort())
const yearOptions = computed(() => [...new Set(everyone.value.map((m) => m.enrollment_year).filter((y) => y))].sort().reverse())
const filtered = computed(() => !!(filters.search || filters.role || filters.identity || filters.flag || filters.tag || filters.year))
// What the identity chip says: the base role for whoever has none. In the order of the card's head.
const KINDS: Record<string, string> = { advisor: ROLE_LABELS.advisor!, ...IDENTITY_LABELS, ...ROLE_LABELS }
const kind = (m: MemberListItem) => m.identity || m.role
// The directory used for the filters includes every page. Never describe a partial search as the whole group.
const composition = computed(() => {
  if (filtered.value || filters.status !== 'active') return []
  const active = everyone.value.filter(m => m.is_active)
  if (active.length !== count.value) return []
  const totals: Record<string, number> = {}
  for (const m of active) {
    const key = m.role === 'advisor' ? 'advisor' : kind(m)
    totals[key] = (totals[key] ?? 0) + 1
  }
  return Object.entries(KINDS)
    .filter(([key]) => totals[key]).map(([key, label]) => ({ key, label, total: totals[key] }))
})
// Plain accounts: those a manager may edit (with their own); others are managed in 系统管理.
const plain = (m: MemberListItem) => m.role !== 'advisor' && !m.is_manager && !m.is_approver

// ---- create / edit ----
const dialog = ref(false)
const editing = ref<MemberListItem | null>(null)
const blank = {
  username: '', name: '', identity: '' as Identity | '', enrollment_year: null as number | null, member_status: 'active' as MemberStatus,
  tags: [] as string[], email: '', phone: '', wechat: '', research_direction: '', password: '',
}
const form = reactive({ ...blank })
const formErrors = useFieldErrors(Object.keys(blank), 'username')
const saving = ref(false)
// The identities of the account's base role (a new member is a student): the form sets no role.
const identities = computed(() => identitiesOf(editing.value?.role ?? 'student'))

function openForm(m: MemberListItem | null) {
  editing.value = m
  const { name, enrollment_year, member_status, tags, research_direction, username = '', email = '', phone = '', wechat = '' } = m ?? blank
  const identity = m && m.identity in identities.value ? m.identity : '' // an old account's, if its role cannot have it
  Object.assign(form, blank, { name, identity, enrollment_year, member_status, tags: [...tags], research_direction, username, email, phone, wechat })
  formErrors.clear()
  dialog.value = true
}

async function save() {
  saving.value = true
  try {
    const { username, password, email, member_status, enrollment_year, ...common } = form
    const before = editing.value
    const year = enrollment_year ?? null
    if (before) {
      // one's own status stays 在籍 (the server refuses otherwise)
      const fields = { ...common, enrollment_year: year, username, ...(before.id === auth.user?.id ? {} : { member_status }) }
      await membersApi.update(before.id, changed(fields, { ...blank, ...before }))
    } else await membersApi.create({ ...common, enrollment_year: year, username, password, email })
    ElMessage.success(renamedMessage(before?.username, username))
    if (before?.id === auth.user?.id) auth.user = await authApi.me() // own account: the sidebar shows the new name
    dialog.value = false
    refreshMembers()
  } catch (e) {
    formErrors.handle(e)
  } finally {
    saving.value = false
  }
}

async function toggleActive(m: MemberListItem) {
  if (m.is_active) {
    try {
      await ElMessageBox.confirm(`停用后 ${m.name} 将不能登录，确定停用？`, '停用成员', { type: 'warning' })
    } catch {
      return
    }
  }
  try {
    await membersApi.update(m.id, { member_status: m.is_active ? 'disabled' : 'active' })
    ElMessage.success(m.is_active ? '已停用' : '已启用')
    refreshMembers()
  } catch (e) {
    showError(e)
  }
}

// ---- the 管理员 tag (终审人) ----
async function toggleManager(m: MemberListItem) {
  const on = !m.is_manager
  try {
    await ElMessageBox.confirm(
      on
        ? `${m.name} 将能维护设备、试件、耗材、经费来源和组会，审核注册、做采购初审。${m.role !== 'advisor' ? '看不到别的同学的实验记录和周报。' : ''}`
        : `${m.name} 将不再是管理员。`,
      on ? '设为管理员' : '取消管理员',
      { confirmButtonText: on ? '设为管理员' : '取消管理员', type: on ? 'info' : 'warning' },
    )
  } catch {
    return
  }
  try {
    await membersApi.setManager(m.id, on)
    ElMessage.success(on ? `${m.name} 已是管理员` : `${m.name} 已不是管理员`)
    if (m.id === auth.user?.id) auth.user = await authApi.me() // the menu follows one's own tag
    load()
  } catch (e) {
    showError(e)
  }
}

const disableTarget = ref<MemberListItem>()

// ---- reset password ----
const resetVisible = ref(false)
const resetTarget = ref<MemberListItem | null>(null)
const newPassword = ref('')
const resetErrors = useFieldErrors(['password'])

function openReset(m: MemberListItem) {
  resetTarget.value = m
  newPassword.value = ''
  resetErrors.clear()
  resetVisible.value = true
}

const resetting = ref(false)
async function doReset() {
  resetting.value = true
  try {
    await membersApi.resetPassword(resetTarget.value!.id, newPassword.value)
    ElMessage.success('密码已重置，该成员下次登录时需修改密码')
    resetVisible.value = false
  } catch (e) {
    resetErrors.handle(e)
  } finally {
    resetting.value = false
  }
}
</script>

<template>
  <MemberSignups v-if="isManager" @approved="refreshMembers" />
  <el-card class="card">
    <template #header>
      <div class="group-heading">
        <el-icon class="group-icon" aria-hidden="true"><School /></el-icon>
        <h2>{{ auth.user?.group?.name || '课题组成员' }}</h2>
        <span class="group-count" role="status">{{ filtered ? '找到' : MEMBER_STATUS[filters.status]?.label || '共' }} {{ count }} 人</span>
        <div v-if="composition.length" class="group-composition">
          <span v-for="part in composition" :key="part.key" :data-identity="part.key">{{ part.label }} <b>{{ part.total }}</b></span>
        </div>
      </div>
    </template>
    <PageToolbar class="member-filters">
      <el-input v-model="keyword" :placeholder="auth.isSupervisor ? '搜索姓名、学号、研究方向' : '搜索姓名、研究方向'" clearable @change="filters.search = keyword" />
      <el-select v-model="filters.status" aria-label="状态" placeholder="全部状态" clearable>
        <el-option v-for="(s, value) in MEMBER_STATUS" :key="value" :label="s.label" :value="value" />
      </el-select>
      <el-select v-model="filters.role" aria-label="角色" placeholder="全部角色" clearable>
        <el-option v-for="(label, value) in ROLE_LABELS" :key="value" :label="label" :value="value" />
      </el-select>
      <el-select v-model="filters.identity" aria-label="身份" placeholder="全部身份" clearable>
        <el-option v-for="(label, value) in IDENTITY_LABELS" :key="value" :label="label" :value="value" />
      </el-select>
      <el-select v-model="filters.flag" aria-label="权限" placeholder="全部权限" clearable>
        <el-option label="管理员" value="manager" />
        <el-option label="终审人" value="approver" />
      </el-select>
      <el-select v-model="filters.year" aria-label="年级" placeholder="全部年级" clearable>
        <el-option v-for="y in yearOptions" :key="y!" :label="`${y}级`" :value="y!" />
      </el-select>
      <el-select v-if="tagOptions.length || filters.tag" v-model="filters.tag" aria-label="词条" placeholder="全部词条" clearable filterable>
        <el-option v-for="t in tagOptions" :key="t" :label="t" :value="t" />
      </el-select>
      <template #actions>
        <IconButton v-if="auth.isSupervisor" :icon="Download" label="导出花名册" tag="a" :href="membersApi.exportUrl(filters)" />
        <IconButton v-if="auth.isSupervisor && auth.showModule('experiments')" :icon="PieChart" label="本组存储用量" @click="storageOpen = true" />
        <el-button v-if="isManager" type="primary" :icon="Plus" @click="openForm(null)">新建成员</el-button>
      </template>
    </PageToolbar>
    <el-table class="directory" :class="{ people: !auth.isSupervisor }" row-key="id" @sort-change="sort"
      :empty-text="filters.status || filtered ? '没有符合条件的成员' : '暂无成员'" v-loading="loading" :data="items">
      <el-table-column prop="name" label="姓名" sortable="custom" :width="auth.isSupervisor ? 110 : 224" fixed="left" class-name="member-column">
        <template #default="{ row }">
          <div class="member">
            <el-avatar :size="34" aria-hidden="true" :style="{ '--avatar-tone': `var(--lab-chart-${1 + row.id % 6})` }"
              :src="(row.id === auth.user?.id && auth.user?.avatar_url) || row.avatar_url || undefined">
              {{ Array.from(memberName(row.name, row.id))[0] }}
            </el-avatar>
            <div class="member-name">
              <AccountLabel :name="memberName(row.name, row.id)" />
              <template v-if="!auth.isSupervisor">
                <el-tag v-if="row.role === 'advisor' && row.identity" disable-transitions>{{ ROLE_LABELS.advisor }}</el-tag>
                <el-tag v-for="label in permissionsOf(row)" :key="label" type="info" disable-transitions>{{ label }}</el-tag>
              </template>
            </div>
          </div>
        </template>
      </el-table-column>
      <el-table-column v-if="auth.isSupervisor" prop="username" label="学号 / 工号" min-width="100" />
      <el-table-column v-if="auth.isSupervisor" label="角色" min-width="42" align="center">
        <template #default="{ row }">{{ ROLE_LABELS[row.role] }}</template>
      </el-table-column>
      <el-table-column label="身份" :min-width="auth.isSupervisor ? 78 : 96" :align="auth.isSupervisor ? 'center' : 'left'">
        <template #default="{ row }">
          <span class="identity" :data-identity="kind(row as MemberListItem)">{{ KINDS[kind(row as MemberListItem)] }}</span>
        </template>
      </el-table-column>
      <el-table-column v-if="auth.isSupervisor" label="权限" min-width="68" align="center">
        <template #default="{ row }">
          <div v-if="row.is_manager || row.is_approver" class="actions member-tags">
            <el-tag v-for="label in permissionsOf(row)" :key="label" type="info" disable-transitions>{{ label }}</el-tag>
          </div>
        </template>
      </el-table-column>
      <el-table-column label="年级" prop="enrollment_year" sortable="custom" min-width="66" :align="auth.isSupervisor ? 'center' : 'left'">
        <template #default="{ row }">{{ row.enrollment_year ? `${row.enrollment_year}级` : '' }}</template>
      </el-table-column>
      <el-table-column :label="tagOptions.length ? '研究方向 / 词条' : '研究方向'" :min-width="auth.isSupervisor ? 106 : 140" class-name="research-column">
        <template #default="{ row }">
          <span v-if="row.research_direction">{{ row.research_direction }}</span>
          <div v-if="row.tags.length" class="actions member-tags">
            <el-tag v-for="t in row.tags" :key="t" type="info" disable-transitions>{{ t }}</el-tag>
          </div>
        </template>
      </el-table-column>
      <el-table-column v-if="auth.isSupervisor" label="联系方式" min-width="176" class-name="contact-column">
        <template #default="{ row }">
          <div v-if="row.email || row.phone || row.wechat" class="contact">
            <template v-if="row.email"><el-icon role="img" aria-label="邮箱" title="邮箱"><Message /></el-icon>{{ row.email }}</template>
            <template v-if="row.phone"><el-icon role="img" aria-label="电话" title="电话"><Phone /></el-icon>{{ row.phone }}</template>
            <template v-if="row.wechat"><el-icon role="img" aria-label="微信号" title="微信号"><ChatDotRound /></el-icon>{{ row.wechat }}</template>
          </div>
        </template>
      </el-table-column>
      <el-table-column label="状态" min-width="80" align="center">
        <template #default="{ row }">
          <el-tag class="status-tag" :type="MEMBER_STATUS[row.member_status].type" disable-transitions>{{ MEMBER_STATUS[row.member_status].label }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column v-if="isManager || auth.isApprover" label="操作" width="124" fixed="right" align="center">
        <template #default="{ row }">
          <template v-if="isManager">
            <!-- Managers handle plain accounts and their own profile; the rest are managed by ops in 系统管理. -->
            <IconButton v-if="plain(row as MemberListItem) || row.id === auth.user?.id" label="编辑" :icon="EditPen" @click="openForm(row as MemberListItem)" />
            <template v-if="plain(row as MemberListItem)">
              <IconButton label="重置密码" :icon="Key" @click="openReset(row as MemberListItem)" />
              <el-dropdown v-if="auth.isApprover || row.two_factor_enabled" trigger="click">
                <el-button link type="primary">更多<el-icon><ArrowDown /></el-icon></el-button>
                <template #dropdown>
                  <el-dropdown-menu>
                    <el-dropdown-item v-if="auth.isApprover" @click="toggleManager(row as MemberListItem)">设为管理员</el-dropdown-item>
                    <el-dropdown-item v-if="row.two_factor_enabled" @click="disableTarget = row as MemberListItem">关闭二次验证</el-dropdown-item>
                    <el-dropdown-item @click="toggleActive(row as MemberListItem)">{{ row.is_active ? '停用' : '启用' }}</el-dropdown-item>
                  </el-dropdown-menu>
                </template>
              </el-dropdown>
              <el-button v-else link :type="row.is_active ? 'danger' : 'primary'" @click="toggleActive(row as MemberListItem)">
                {{ row.is_active ? '停用' : '启用' }}
              </el-button>
            </template>
          </template>
          <el-button v-if="auth.isApprover && !(isManager && plain(row as MemberListItem))" link type="primary" @click="toggleManager(row as MemberListItem)">
            {{ row.is_manager ? '取消管理员' : '设为管理员' }}
          </el-button>
          <el-text v-else-if="isManager && !plain(row as MemberListItem) && row.id !== auth.user?.id" type="info" size="small">由运维管理</el-text>
        </template>
      </el-table-column>
    </el-table>
    <el-pagination
      v-model:current-page="page"
      class="pager"
      layout="total, prev, pager, next"
      :total="count"
      :page-size="pageSize"
      hide-on-single-page
    />
  </el-card>

  <FormDialog v-model="dialog" :title="editing ? '编辑成员' : '新建成员'" :loading="saving" @submit="save">
    <div class="form-grid">
      <el-form-item label="学号 / 工号（登录名）" :error="formErrors.fe('username')" required>
        <el-input v-model="form.username" />
      </el-form-item>
      <el-form-item label="姓名" :error="formErrors.fe('name')" required>
        <el-input v-model="form.name" />
      </el-form-item>
      <el-form-item label="角色">
        <span>{{ ROLE_LABELS[editing?.role ?? 'student'] }}</span>
      </el-form-item>
      <el-form-item v-if="editing && (editing.is_manager || editing.is_approver)" label="权限">
        <span>{{ permissionsOf(editing).join('、') }}</span>
      </el-form-item>
      <el-form-item v-if="editing?.role !== 'other'" label="身份" :error="formErrors.fe('identity')">
        <el-select v-model="form.identity" placeholder="未填" clearable value-on-clear="">
          <el-option v-for="(label, value) in identities" :key="value" :label="label" :value="value" />
        </el-select>
      </el-form-item>
      <el-form-item label="入学年份" :error="formErrors.fe('enrollment_year')">
        <el-input-number v-model="form.enrollment_year" :min="1950" :max="2100" :controls="false" placeholder="如 2024" />
      </el-form-item>
      <el-form-item v-if="editing && editing.id !== auth.user?.id" label="状态" :error="formErrors.fe('member_status')">
        <el-select v-model="form.member_status">
          <el-option v-for="(s, value) in MEMBER_STATUS" :key="value" :label="s.label" :value="value" />
        </el-select>
      </el-form-item>
    </div>
    <el-form-item label="词条" :error="formErrors.fe('tags')">
      <el-select v-model="form.tags" multiple filterable allow-create default-first-option :reserve-keyword="false" placeholder="如 博导、安全员，可自己填">
        <el-option v-for="t in tagOptions" :key="t" :label="t" :value="t" />
      </el-select>
    </el-form-item>
    <div class="form-grid">
      <el-form-item class="span-2" label="研究方向" :error="formErrors.fe('research_direction')">
        <el-autocomplete v-model="form.research_direction" :fetch-suggestions="suggest('member.research_direction')" />
      </el-form-item>
      <el-form-item label="邮箱" :error="formErrors.fe('email')">
        <template v-if="editing">{{ editing.email || '未绑定' }}</template>
        <el-input v-else v-model="form.email" type="email" />
      </el-form-item>
      <el-form-item label="电话" :error="formErrors.fe('phone')">
        <el-input v-model="form.phone" />
      </el-form-item>
      <el-form-item label="微信号" :error="formErrors.fe('wechat')">
        <el-input v-model="form.wechat" />
      </el-form-item>
    </div>
    <el-form-item v-if="!editing" label="初始密码" :error="formErrors.fe('password')" required>
      <el-input v-model="form.password" type="password" show-password autocomplete="new-password" />
    </el-form-item>
    <el-alert v-for="msg in formErrors.others.value" :key="msg" :title="msg" type="error" :closable="false" />
  </FormDialog>

  <TwoFactorDialog v-if="disableTarget" mode="disable" :managed="{ account: disableTarget, disable: membersApi.disableTwoFactor }"
    @close="disableTarget = undefined" @saved="load" />
  <FormDialog v-model="resetVisible" title="重置密码" size="sm" confirm-text="重置" :loading="resetting" @submit="doReset">
    <template #before>
      <p>为 {{ resetTarget?.name }} 设置新的初始密码，对方下次登录时需修改。</p>
    </template>
    <el-form-item label="新密码" :error="resetErrors.fe('password')">
      <el-input v-model="newPassword" type="password" show-password autocomplete="new-password" />
    </el-form-item>
    <el-alert v-for="msg in resetErrors.others.value" :key="msg" :title="msg" type="error" :closable="false" />
  </FormDialog>
  <el-dialog v-model="storageOpen" title="本组存储用量" width="min(720px, 95vw)" destroy-on-close>
    <StorageUsage v-if="storageOpen && auth.showModule('experiments')" />
  </el-dialog>
</template>

<style scoped>
.group-heading, .group-composition, .group-composition span, .member, .member-name {
  display: flex;
  align-items: center;
  gap: 8px;
}
.group-heading, .group-composition, .member-name {
  flex-wrap: wrap;
}
.group-icon {
  width: 32px;
  height: 32px;
  border-radius: var(--lab-radius);
  font-size: var(--lab-heading);
  color: var(--lab-selected-fg);
  background: var(--lab-selected-bg);
}
.group-heading h2 {
  margin: 0;
  font-size: var(--lab-heading);
  overflow-wrap: anywhere;
}
.group-count, .group-composition {
  color: var(--lab-text-3);
  font-weight: 400;
  font-size: var(--lab-caption);
}
.group-composition {
  margin-left: auto;
  column-gap: 20px;
}
.group-composition b {
  color: var(--lab-text-2);
}
.group-composition span::before {
  content: '';
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--tone);
}
[data-identity="advisor"], [data-identity="teacher"] { --tone: var(--lab-chart-4); }
[data-identity="phd"] { --tone: var(--lab-chart-3); }
[data-identity="master"] { --tone: var(--lab-chart-1); }
[data-identity="undergraduate"] { --tone: var(--lab-chart-2); }
[data-identity="postdoc"] { --tone: var(--lab-chart-5); }
[data-identity="assistant"] { --tone: var(--lab-chart-6); }
[data-identity="student"], [data-identity="other"] { --tone: var(--lab-chart-8); }
.identity {
  display: inline-block;
  padding: 1px 7px;
  border-radius: var(--lab-radius-sm);
  font-size: var(--lab-caption);
  color: color-mix(in srgb, var(--tone) 70%, var(--lab-text));
  background: color-mix(in srgb, var(--tone) 16%, var(--lab-bg-card));
}
.member-name {
  min-width: 0;
  gap: 4px 8px;
}
.member .el-avatar {
  flex: none;
  background: color-mix(in srgb, var(--avatar-tone) 14%, var(--lab-bg-card));
  color: color-mix(in srgb, var(--avatar-tone) 70%, var(--lab-text));
}
.member-tags {
  gap: 4px;
  justify-content: center;
}
.member-tags .el-tag {
  height: auto;
  min-height: 24px;
  padding-block: 3px;
  white-space: normal;
  overflow-wrap: anywhere;
}
.member-tags :deep(.el-tag__content) {
  line-height: 1.4;
}
.contact {
  display: inline-grid;
  grid-template-columns: auto minmax(0, 1fr);
  column-gap: 6px;
  font-size: var(--lab-caption);
  line-height: 1.6;
  max-width: 100%;
  text-align: left;
  overflow-wrap: anywhere;
}
.contact .el-icon {
  margin-top: 0.3em;
  color: var(--lab-text-3);
}
@media (min-width: 1101px) {
  .member-filters :deep(.page-toolbar-filters > .el-input) {
    width: clamp(214px, 16vw, 240px);
  }
  .member-filters :deep(.page-toolbar-filters > .el-select) {
    width: clamp(90px, 7vw, 132px);
  }
}
@media (min-width: 1101px) and (max-width: 1399px) {
  .member-filters :deep(.page-toolbar-filters) {
    column-gap: 5px;
  }
  .member-filters :deep(.el-select__wrapper) {
    padding-inline: 6px;
    gap: 4px;
  }
}
@media (min-width: 769px) {
  .directory :deep(.cell) {
    padding-inline: 4px;
    overflow-wrap: anywhere;
  }
  .directory :deep(.caret-wrapper) {
    position: absolute;
    top: 50%;
    transform: translateY(-50%);
  }
  .directory :deep(td.el-table-fixed-column--right .cell) {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 2px;
  }
  .directory :deep(th.member-column .cell) {
    padding-left: 46px;
  }
  .directory :deep(td.research-column .cell) {
    text-wrap: balance;
  }
  .directory :deep(.research-column .member-tags) { justify-content: start; }
}
@media (max-width: 768px) {
  .group-composition {
    width: 100%;
    column-gap: 12px;
  }
  .group-count {
    margin-left: auto;
  }
  .member-filters:not(.filters-open):has(.filter-summary) :deep(.page-toolbar-filters) {
    flex-basis: 190px;
  }
  .member-filters :deep(.el-input__inner::placeholder) {
    font-size: var(--lab-caption);
  }
  .people :deep(.el-table__body tr.el-table__row) {
    padding-left: 44px;
  }
  .people .member .el-avatar {
    position: absolute;
    top: 12px;
    left: 0;
  }
  /* A short role beside the name would sit under the status tag. */
  .people :deep(.el-table__body td.el-table__cell.member-column) {
    flex-basis: 100%;
  }
  .people :deep(.el-table__body td.el-table__cell:is([data-label='身份'], [data-label='年级'])::before) {
    display: none;
  }
  .directory :deep(td.member-column .cell) {
    width: 100%;
  }
  .directory :deep(td .cell) {
    min-width: 0;
    overflow-wrap: anywhere;
    text-align: left;
  }
  .member-tags {
    justify-content: start;
  }
  .directory :deep(td[data-label='学号 / 工号']),
  .directory :deep(td.research-column),
  .directory :deep(td.contact-column) {
    flex-basis: 100%;
    min-width: 0;
  }
  :deep(.el-table__body td.contact-column::before) {
    display: none;
  }
}
@media (max-width: 360px) {
  .member-filters :deep(.filters-toggle.filter-summary),
  .member-filters :deep(.page-toolbar-filters > .el-input .el-input__wrapper) {
    padding-inline: 6px;
  }
  .group-composition:has(:nth-child(4)) {
    display: grid;
    grid-template-columns: 1fr 1fr;
  }
}
</style>
