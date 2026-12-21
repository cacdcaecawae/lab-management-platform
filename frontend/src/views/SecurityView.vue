<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Lock, Message, Monitor, Refresh } from '@element-plus/icons-vue'
import { authApi, type AccountSecurity, type WebDevice } from '@/api/auth'
import IconButton from '@/components/IconButton.vue'
import PageHeader from '@/components/PageHeader.vue'
import { useAuthStore } from '@/stores/auth'
import { errorMessage, showError } from '@/utils/errors'
import { formatTime } from '@/utils/format'
import SecurityEmailDialog from './SecurityEmailDialog.vue'

const auth = useAuthStore()
const router = useRouter()
const data = ref<AccountSecurity>()
const busy = ref(false)
const failure = ref('')
const edit = ref<'bind' | 'verify' | 'change'>()
const devices = computed(() => [...(data.value?.devices ?? [])].sort((a, b) => Number(b.current) - Number(a.current)))
const masked = computed(() => data.value?.email.replace(/^(.).*@/, '$1***@'))
function protection(enabled: boolean) {
  if (!enabled) return { type: 'info', label: '未启用' } as const
  if (!data.value?.verified) return { type: 'warning', label: '待验证邮箱' } as const
  if (!data.value.mail_enabled) return { type: 'warning', label: '邮件未开启' } as const
  return { type: 'success', label: '已启用' } as const
}
const protections = computed(() => data.value && {
  新浏览器验证: protection(data.value.device_verification),
  登录邮件提醒: protection(data.value.alerts),
})

async function load() {
  const account = auth.user
  busy.value = true
  failure.value = ''
  try {
    const result = await authApi.security()
    if (!account || auth.user !== account) return
    data.value = result
    account.email = result.email
  } catch (e) {
    failure.value = errorMessage(e)
  } finally {
    busy.value = false
  }
}

async function revoke(device?: WebDevice) {
  const name = device ? device.name : '其他所有设备'
  const title = device && (device.current || !device.active) ? '取消信任' : '退出登录'
  const message = device?.current ? '当前浏览器保持登录，下次登录时需要重新验证。'
    : device && !device.active ? `下次在「${name}」登录时需要重新验证。`
    : `将结束「${name}」的网页登录并取消信任。当前浏览器保持登录。`
  if (!await ElMessageBox.confirm(message, title, {
    type: 'warning', confirmButtonText: title, cancelButtonText: '取消',
  }).then(() => true, () => false)) return
  busy.value = true
  try {
    if (device?.current) await authApi.forgetBrowser()
    else await authApi.revoke(device?.id)
    ElMessage.success('已' + title)
  } catch (e) {
    showError(e)
  } finally {
    await load()
  }
}

onMounted(load)
</script>

<template>
  <el-card class="form-page security" shadow="never">
    <template #header>
      <PageHeader :back="{ name: auth.home }" title="账号与安全">
        <IconButton :icon="Refresh" label="刷新安全信息" :disabled="busy" @click="load" />
      </PageHeader>
    </template>
    <el-result v-if="failure" icon="error" :title="failure">
      <template #extra><el-button @click="load">重试</el-button></template>
    </el-result>
    <div v-else v-loading="busy" class="content">
      <template v-if="data">
        <section>
          <div class="item">
            <el-icon class="symbol"><Lock /></el-icon>
            <div class="copy">
              <strong>登录密码</strong>
              <small>{{ auth.user?.username }}</small>
            </div>
            <el-button @click="router.push({ name: 'password', query: { next: '/security' } })">修改密码</el-button>
          </div>
          <div class="item">
            <el-icon class="symbol email"><Message /></el-icon>
            <div class="copy">
              <strong>安全邮箱</strong>
              <el-tag class="status-tag" :type="data.verified ? 'success' : 'warning'">
                {{ data.verified ? '已验证' : data.email ? '待验证' : '未绑定' }}
              </el-tag>
              <small v-if="data.email">{{ masked }}</small>
            </div>
            <div v-if="data.mail_enabled" class="actions">
              <el-button v-if="data.email" @click="edit = 'change'">更换邮箱</el-button>
              <el-button v-if="!data.verified" type="primary" @click="edit = data.email ? 'verify' : 'bind'">
                {{ data.email ? '验证邮箱' : '绑定邮箱' }}
              </el-button>
            </div>
            <span v-else class="muted">邮件服务未开启</span>
          </div>
          <div class="protection">
            <span v-for="(status, name) in protections" :key="name">
              {{ name }} <el-tag class="status-tag" :type="status.type">{{ status.label }}</el-tag>
            </span>
          </div>
          <p v-if="data.device_verification && data.verified && !data.mail_enabled" role="alert">
            邮件服务未开启，新浏览器暂时无法登录。请保持当前登录并联系运维。
          </p>
        </section>

        <section>
          <div class="heading">
            <h2>登录设备</h2>
            <el-button v-if="devices.some(d => !d.current)" @click="revoke()">退出其他所有设备</el-button>
          </div>
          <div v-for="device in devices" :key="device.id" class="item">
            <el-icon class="symbol browser"><Monitor /></el-icon>
            <div class="copy">
              <strong>{{ device.name }}</strong>
              <el-tag v-if="device.current" class="status-tag" type="success">当前设备</el-tag>
              <el-tag v-else-if="!device.active" class="status-tag" type="info">已退出</el-tag>
              <small v-if="device.signed_in_at">{{ formatTime(device.signed_in_at) }} 登录</small>
              <small v-if="device.trusted_until">信任至 {{ formatTime(device.trusted_until) }}</small>
            </div>
            <el-button v-if="!device.current || device.trusted_until" @click="revoke(device)">
              {{ device.active && !device.current ? '退出登录' : '取消信任' }}
            </el-button>
          </div>
          <el-empty v-if="!devices.length" description="暂无登录设备" :image-size="64" />
        </section>

        <section>
          <div class="heading"><h2>登录记录</h2><small v-if="data.audit_enabled">近 180 天，最近 20 条</small></div>
          <p v-if="!data.audit_enabled" class="muted">本站未开启登录记录</p>
          <el-empty v-else-if="!data.history.length" description="暂无登录记录" :image-size="64" />
          <template v-else>
            <div v-for="(row, i) in data.history" :key="i" class="item event">
              <span>{{ formatTime(row.at) }}</span><span>{{ row.ip || '—' }}</span>
              <el-tag class="status-tag" :type="row.outcome === 'success' ? 'success' : 'danger'">
                {{ row.outcome === 'success' ? '登录成功' : '登录失败' }}
              </el-tag>
            </div>
          </template>
        </section>
      </template>
    </div>
  </el-card>
  <SecurityEmailDialog v-if="edit && data" :mode="edit" :current="data.email" @close="edit = undefined" @saved="load" />
</template>

<style scoped>
.content { min-height: 220px; container-type: inline-size; }
section + section { margin-top: 28px; }
.item, .heading, .actions, .protection { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; }
.item { padding: 16px 0; }
.item + .item { border-top: 1px solid var(--lab-border); }
.heading { justify-content: space-between; margin-bottom: 4px; }
h2 { margin: 0; font-size: var(--lab-heading); }
.copy { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.copy strong { margin-right: 8px; }
.symbol { width: 36px; height: 36px; border-radius: 12px; background: var(--lab-selected-bg); color: var(--lab-selected-fg); font-size: var(--lab-heading); }
.email { background: var(--el-color-success-light-9); color: var(--el-color-success); }
.browser { background: var(--lab-bg-subtle); color: var(--lab-text-2); }
small, .protection { color: var(--lab-text-3); font-size: var(--lab-caption); }
.copy small { display: block; margin-top: 5px; }
.protection { gap: 8px 24px; padding: 12px 16px; background: var(--lab-bg-subtle); border-radius: var(--lab-radius); color: var(--lab-text-2); }
.protection > span { display: flex; gap: 8px; align-items: center; }
[role="alert"] { color: var(--el-color-danger); }
.actions .el-button + .el-button { margin: 0; }
.event { font-variant-numeric: tabular-nums; }
.event span:nth-child(2) { flex: 1; overflow-wrap: anywhere; }
@container (max-width: 480px) {
  .actions:has(.el-button + .el-button) { flex-basis: 100%; justify-content: flex-end; }
  .protection > span { width: 100%; justify-content: space-between; }
  .symbol.browser { display: none; }
  .event { display: grid; grid-template-columns: minmax(0,1fr) auto; gap: 6px; }
  .event .status-tag { grid-area: 1 / 2 / 3 / 3; }
}
@container (max-width: 300px) {
  .actions { flex-basis: 100%; justify-content: flex-end; }
}
</style>
