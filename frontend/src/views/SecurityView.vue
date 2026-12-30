<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Cellphone, Connection, Lock, Message, Monitor, Refresh } from '@element-plus/icons-vue'
import { agentApi, type AgentConnection } from '@/api/agent'
import { authApi, type AccountSecurity, type WebDevice } from '@/api/auth'
import { ApiError } from '@/api/client'
import TwoFactorDialog from '@/components/TwoFactorDialog.vue'
import IconButton from '@/components/IconButton.vue'
import PageHeader from '@/components/PageHeader.vue'
import { useAuthStore } from '@/stores/auth'
import { errorMessage, showError } from '@/utils/errors'
import { formatTime } from '@/utils/format'
import AgentConnectDialog from './AgentConnectDialog.vue'
import SecurityEmailDialog from './SecurityEmailDialog.vue'

const auth = useAuthStore()
const router = useRouter()
const data = ref<AccountSecurity>()
const busy = ref(false)
const failure = ref('')
const edit = ref<'bind' | 'verify' | 'change'>()
const factor = ref<'setup' | 'regenerate' | 'disable'>()
const agents = ref<AgentConnection[]>() // undefined: not open to this account
const connecting = ref(false)
const devices = computed(() => [...(data.value?.devices ?? [])].sort((a, b) => Number(b.current) - Number(a.current)))
const masked = computed(() => data.value?.email.replace(/^(.).*@/, '$1***@'))
// Switched off since the menu was read: only this section goes, the rest of the page is needed.
const connections = () => agentApi.connections().catch((e) => {
  if (e instanceof ApiError && e.body.code === 'module_disabled') return undefined
  throw e
})

async function load() {
  const account = auth.user
  busy.value = true
  failure.value = ''
  try {
    const [result, clients] = await Promise.all([
      authApi.security(), auth.showModule('agent') ? connections() : undefined,
    ])
    if (!account || auth.user !== account) return
    data.value = result
    agents.value = clients
    account.email = result.email
    account.needs_email = result.mail_enabled && !result.verified
    account.two_factor_enabled = result.two_factor_enabled
  } catch (e) {
    failure.value = errorMessage(e)
  } finally {
    busy.value = false
  }
}

async function revoke(device?: WebDevice) {
  const name = device ? device.name : '其他所有设备'
  const title = '退出登录'
  const message = `将结束「${name}」的网页登录。当前浏览器保持登录。`
  if (!await ElMessageBox.confirm(message, title, {
    type: 'warning', confirmButtonText: title, cancelButtonText: '取消',
  }).then(() => true, () => false)) return
  busy.value = true
  try {
    await authApi.revoke(device?.id)
    ElMessage.success('已' + title)
  } catch (e) {
    showError(e)
  } finally {
    await load()
  }
}

async function disconnect(row: AgentConnection) {
  if (!await ElMessageBox.confirm(`${row.client} 将不能再以您的身份使用 Phase。`, '断开', {
    type: 'warning', confirmButtonText: '断开', cancelButtonText: '取消',
  }).then(() => true, () => false)) return
  busy.value = true
  try {
    await agentApi.disconnect(row.id)
    ElMessage.success('已断开')
  } catch (e) {
    showError(e)
  } finally {
    await load()
  }
}

onMounted(load)
</script>

<template>
  <div class="form-page security">
    <el-card class="card" shadow="never">
      <template #header>
        <PageHeader :back="{ name: auth.home }" title="账号与安全">
          <IconButton :icon="Refresh" label="刷新安全信息" :loading="busy" @click="load" />
        </PageHeader>
      </template>
      <el-result v-if="failure" icon="error" :title="failure">
        <template #extra><el-button @click="load">重试</el-button></template>
      </el-result>
      <div v-else v-loading="busy" class="account">
        <template v-if="data">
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
              <strong><el-badge is-dot :hidden="!auth.user?.needs_email">安全邮箱</el-badge></strong>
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
          <div class="item">
            <el-icon class="symbol app"><Cellphone /></el-icon>
            <div class="copy">
              <strong>二次验证</strong>
              <el-tag class="status-tag" :type="data.two_factor_enabled ? 'success' : 'info'">
                {{ data.two_factor_enabled ? '已开启' : '未开启' }}
              </el-tag>
              <small v-if="data.two_factor_enabled">剩余 {{ data.recovery_codes_remaining }} 个恢复码</small>
            </div>
            <div class="actions">
              <template v-if="data.two_factor_enabled">
                <el-button @click="factor = 'regenerate'">重新生成恢复码</el-button>
                <el-button @click="factor = 'disable'">关闭二次验证</el-button>
              </template>
              <el-button v-else @click="factor = 'setup'">开启二次验证</el-button>
            </div>
          </div>
        </template>
      </div>
    </el-card>
    <template v-if="data && !failure">
      <el-card v-if="agents" class="card" shadow="never">
        <template #header>
          <div class="heading">
            <h2>MCP 服务</h2>
            <div class="actions">
              <el-button @click="router.push({ name: 'skills' })">组内 skill</el-button>
              <el-button @click="connecting = true">接入</el-button>
            </div>
          </div>
        </template>
        <div v-loading="busy">
          <div v-for="row in agents" :key="row.id" class="item">
            <el-icon class="symbol agent"><Connection /></el-icon>
            <div class="copy">
              <strong>{{ row.client }}</strong>
              <small><template v-if="row.system">{{ row.system }} · </template><span class="whole">最近使用 {{ formatTime(row.seen_at) }}</span></small>
            </div>
            <el-button @click="disconnect(row)">断开</el-button>
          </div>
          <el-empty v-if="!agents.length" description="暂无已接入的客户端" :image-size="64" />
        </div>
      </el-card>
      <el-card class="card" shadow="never">
        <template #header>
          <div class="heading">
            <h2>登录设备</h2>
            <el-button v-if="devices.some(d => !d.current)" @click="revoke()">退出其他所有设备</el-button>
          </div>
        </template>
        <div v-loading="busy">
          <div v-for="device in devices" :key="device.id" class="item">
            <el-icon class="symbol browser"><Monitor /></el-icon>
            <div class="copy">
              <strong>{{ device.name }}</strong>
              <el-tag v-if="device.current" class="status-tag" type="success">当前设备</el-tag>
              <small v-if="device.signed_in_at">{{ formatTime(device.signed_in_at) }} 登录</small>
            </div>
            <el-button v-if="!device.current" @click="revoke(device)">退出登录</el-button>
          </div>
          <el-empty v-if="!devices.length" description="暂无登录设备" :image-size="64" />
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
        </div>
      </el-card>
    </template>
  </div>
  <SecurityEmailDialog v-if="edit && data" :mode="edit" :current="data.email" :two-factor="data.two_factor_enabled"
    @close="edit = undefined" @saved="load" />
  <AgentConnectDialog v-if="connecting && agents" :connected="agents" @close="connecting = false" @saved="load" />
  <TwoFactorDialog v-if="factor" :mode="factor" @close="factor = undefined" @saved="load" />
</template>

<style scoped>
.account { min-height: 170px; }
.security :deep(.el-card__body) { container-type: inline-size; }
section { margin-top: 16px; padding-top: 20px; border-top: 1px solid var(--lab-border); }
.item, .heading, .actions { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; }
.item + .item { margin-top: 16px; padding-top: 16px; border-top: 1px solid var(--lab-border); }
.heading { justify-content: space-between; }
section > .heading { margin-bottom: 16px; }
section > p { margin: 0; }
h2 { margin: 0; font-size: var(--lab-heading); }
.copy { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.copy strong { margin-right: 8px; }
.symbol { width: 36px; height: 36px; border-radius: var(--lab-radius); background: var(--lab-selected-bg); color: var(--lab-selected-fg); font-size: var(--lab-heading); }
.email { background: var(--el-color-success-light-9); color: var(--el-color-success); }
.app { background: var(--el-color-warning-light-9); color: var(--el-color-warning); }
.browser { background: var(--lab-bg-subtle); color: var(--lab-text-2); }
small { color: var(--lab-text-3); font-size: var(--lab-caption); }
.copy small { display: block; margin-top: 5px; }
.whole { white-space: nowrap; }
.actions .el-button + .el-button { margin: 0; }
.event { font-variant-numeric: tabular-nums; }
.event span:nth-child(2) { flex: 1; overflow-wrap: anywhere; }
@container (max-width: 480px) {
  .actions:has(.el-button + .el-button) { flex-basis: 100%; justify-content: flex-end; }
  .symbol:is(.browser, .agent) { display: none; }
  .event { display: grid; grid-template-columns: minmax(0,1fr) auto; gap: 6px; }
  .event .status-tag { grid-area: 1 / 2 / 3 / 3; }
}
@container (max-width: 300px) {
  .actions { flex-basis: 100%; justify-content: flex-end; }
}
</style>
