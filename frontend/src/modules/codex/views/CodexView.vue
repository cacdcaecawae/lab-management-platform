<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowRight, CopyDocument, DataAnalysis, Delete, Download, Key, Monitor, MoreFilled, Refresh } from '@element-plus/icons-vue'
import QuotaMeter from '@/components/QuotaMeter.vue'
import { formatTime, formatUSD } from '@/utils/format'
import FormDialog from '@/components/FormDialog.vue'
import IconButton from '@/components/IconButton.vue'
import { ApiError } from '@/api/client'
import { useUnsavedGuard } from '@/composables/useUnsavedGuard'
import { useAuthStore } from '@/stores/auth'
import { showActionError, showError } from '@/utils/errors'
import { codex, type Overview } from '../api'
import MyDevices from '../MyDevices.vue'

const auth = useAuthStore()
const overview = ref<Overview>()
const own = computed(() => overview.value?.members.find(row => row.id === auth.user?.id))
const pending = ref(false)
const busy = ref(false)
const secret = ref('')
const reveal = ref(false)
const copied = ref(false)
const replaced = ref(false)
type Platform = 'windows' | 'mac'
const platform = ref<Platform>(/Macintosh/.test(navigator.userAgent) ? 'mac' : 'windows')
// Remote-only members don't need a model key. Only offer platforms they can download.
const choosePlatform = computed(() => own.value?.enabled || (overview.value?.windows && overview.value.mac))
const selected = computed<Platform>(() => choosePlatform.value ? platform.value : overview.value?.mac ? 'mac' : 'windows')
const isWindows = computed(() => selected.value === 'windows')
const hasAssistant = computed(() => !!overview.value?.[selected.value])
const showSetup = computed(() => own.value?.enabled || hasAssistant.value)
const assistantName = computed(() => isWindows.value ? 'Windows 配置助手' : 'Mac 配置助手')
// Handoff can be disabled without leaving this page. Never transfer a draft to a new pairing.
const heldDraft = ref('')
useUnsavedGuard({}, () => true, () => !!heldDraft.value)
async function discardDraft() {
  if (await ElMessageBox.confirm('清除后无法恢复这条补充要求。', '清除草稿', {
    confirmButtonText: '清除', cancelButtonText: '取消',
  }).then(() => true, () => false)) heldDraft.value = ''
}
const base = window.location.origin + '/codex/v1'
const downloading = ref(false)
const downloaded = ref<Platform>()
// ZIP extraction loses the download filename. Only offer the public HTTPS origin to the installed app.
const openMac = location.protocol === 'https:' ? 'phasecodex://setup?site=' + encodeURIComponent(location.origin) : ''
const variable = 'PHASE_CODEX_KEY'
// The script asks for the key itself. Never include its value in a copied command.
const macSetup = `curl -fsSL ${window.location.origin}/codex-mac.sh | bash -s ${window.location.origin}`
const canIssue = computed(() => overview.value?.available && !own.value?.missing &&
  (own.value?.first_use === 'retry' || (!own.value?.sync_pending && !own.value?.operator_required)))
let active = true
function forget() {
  secret.value = ''
  reveal.value = false
  copied.value = false
}
// The full key is never shown again, so an uncopied one is not dropped by a stray Esc.
async function leaveKey(done: () => void) {
  if (copied.value || await ElMessageBox.confirm('密钥还没有复制，关闭后无法再次查看。', '关闭', {
    type: 'warning', confirmButtonText: '仍要关闭', cancelButtonText: '返回',
  }).then(() => true, () => false)) done()
}
// One line is enough: the assistant and the manual steps lead through saving and restarting.
const hint = computed(() => '只显示一次，复制后' + (hasAssistant.value
  ? replaced.value ? '到助手里点铅笔换上。' : '回到助手粘贴。'
  : `按「${isWindows.value ? '手动配置 Windows' : '查看 Mac 配置步骤'}」填入。`))
onBeforeUnmount(() => { active = false; forget() })
watch(() => auth.user?.id, forget)

async function load() {
  pending.value = true
  try {
    const next = await codex.overview()
    if (!Array.isArray(next?.members)) throw new Error('用量数据不完整')
    overview.value = next
  } catch (e) {
    if (!active) return
    // A transient refresh failure must not unmount the paired phone. After a change the old grant is unsafe.
    if (own.value && !busy.value && !(e instanceof ApiError && e.status < 500)) {
      ElMessage.warning('刷新失败，仍显示上次的用量。请稍后重试。')
    } else {
      overview.value = undefined
      showError(e)
    }
  } finally {
    pending.value = false
  }
}
onMounted(load)
watch(() => auth.showModule('handoff'), enabled => { if (enabled && !pending.value) void load() })

async function copy(value: string) {
  try {
    await navigator.clipboard.writeText(value)
    ElMessage.success({ message: '已复制', grouping: true })
    return true
  } catch {
    ElMessage.warning({ message: '请选中文字手动复制', grouping: true })
    return false
  }
}
function syncMessage(synced: boolean) {
  if (!synced) ElMessage.warning('本站已阻止访问。网关暂时无法同步，请联系运维核对。')
}

async function copyKey() {
  if (await copy(secret.value)) copied.value = true
}

async function downloadAssistant() {
  if (downloading.value || !hasAssistant.value) return
  const target = selected.value
  downloading.value = true
  try {
    await codex.assistant(target)
    downloaded.value = target
  } catch (err) {
    if (active) showActionError(err)
  } finally {
    downloading.value = false
  }
}

async function changeKey(action: 'issue' | 'revoke') {
  if (busy.value || pending.value || !own.value?.enabled || (action === 'issue' && !canIssue.value)) return
  const member = own.value.id
  const replace = own.value.issued
  const revoke = action === 'revoke'
  if (replace) {
    const label = revoke ? '撤销密钥' : '换新密钥'
    const warning = revoke ? '所有设备上的这把密钥都会立即失效。'
      : '旧密钥会立即失效，每台电脑都要换上新的。'
    if (!await ElMessageBox.confirm(warning, label, {
      type: 'warning', confirmButtonText: label, cancelButtonText: '取消',
    }).then(() => true, () => false)) return
  }
  if (!active || member !== auth.user?.id || busy.value || own.value?.issued !== replace) return
  busy.value = true
  forget()
  try {
    if (revoke) {
      syncMessage((await codex.revoke()).synced)
    } else {
      const result = await codex.issue(replace)
      if (active && member === auth.user?.id) {
        secret.value = result.key
        replaced.value = replace || !!own.value?.issued_at
        reveal.value = true
      }
    }
    downloaded.value = undefined
  } catch (e) {
    // The refreshed grant shows the next step inline.
    if (active && !(e instanceof ApiError && ['first_use_pending', 'first_use_review'].includes(e.body.code))) showActionError(e)
  } finally {
    if (active) await load()
    busy.value = false
  }
}
</script>

<template>
  <div v-loading="pending && !overview" class="local">
    <el-card v-if="heldDraft" shadow="never">
      <p role="status">设备已断开，草稿只保留在本页。</p>
      <el-input type="textarea" aria-label="保留的草稿" readonly :model-value="heldDraft" :autosize="{ minRows: 2, maxRows: 6 }" />
      <el-button type="primary" text @click="copy(heldDraft)">复制草稿</el-button>
      <el-button type="danger" text @click="discardDraft">清除草稿</el-button>
    </el-card>
    <el-result v-if="!pending && !own" icon="warning" title="无法加载本地 Codex">
      <template #extra>
        <el-button v-if="auth.home !== 'codex'" @click="$router.push({ name: auth.home })">返回首页</el-button>
        <el-button type="primary" @click="load">重试</el-button>
      </template>
    </el-result>
    <template v-if="overview && own">
      <div class="intro" aria-hidden="true"><el-icon><Monitor /></el-icon>本地 Codex</div>
      <el-alert v-if="!overview.available" :closable="false" type="warning" show-icon
                title="网关尚未就绪，用量暂时无法查询" />
      <el-alert v-else-if="own.first_use === 'retry' && !own.missing" :closable="false" type="warning"
                title="首次开通尚未确认，请重试领取密钥。仍无法开通时请联系运维。" />
      <el-alert v-else-if="own.first_use === 'review'" :closable="false" type="warning" title="首次开通未完成，请联系运维核对密钥。" />
      <el-alert v-else-if="own.operator_required" :closable="false" type="warning" title="本地使用已暂停。请联系运维核对网关，再由管理员或导师保存额度。" />
      <el-alert v-else-if="own.missing" :closable="false" type="warning" title="网关记录缺失，请由管理员或导师核对用量后重建。" />
      <el-alert v-else-if="own.sync_pending" :closable="false" type="warning" title="额度待同步，暂停使用。请管理员或导师重新保存额度。" />
      <el-alert v-else-if="own.needs_refresh" :closable="false" type="warning" title="网关配置已变化，请换新密钥后重新配置。" />
      <div class="cards" :class="{ single: !showSetup }">
        <el-card v-if="showSetup" class="setup">
          <template #header>
            <div class="row">
              <h2>电脑配置</h2>
              <el-radio-group v-if="choosePlatform" v-model="platform" aria-label="电脑系统">
                <el-radio-button value="windows">Windows</el-radio-button>
                <el-radio-button value="mac">Mac</el-radio-button>
              </el-radio-group>
            </div>
          </template>
          <div class="system row">
            <svg class="system-icon" aria-hidden="true" viewBox="0 0 24 24">
              <path v-if="isWindows" fill="currentColor" d="M1 1h10.5v10.5H1zM12.5 1H23v10.5H12.5zM1 12.5h10.5V23H1zM12.5 12.5H23V23H12.5z" />
              <g v-else fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round">
                <rect x="4" y="4" width="16" height="12" rx="1.4" />
                <path d="M4 16l-2.5 3h21L20 16M11 17.5h2" />
              </g>
            </svg>
            <template v-if="hasAssistant">
              <div class="grow">
                <h3>{{ assistantName }}</h3>
                <p v-if="!isWindows && downloaded === selected" role="status">
                  解压后将 PhaseCodex 拖到「应用程序」，双击打开。
                  <a v-if="openMac" :href="openMac">在助手中填入本站地址</a>
                </p>
                <p v-if="!own.enabled && overview.handoff">打开助手，选择「只用远程」，核对站点后开启远程连接。</p>
                <p v-else-if="!own.enabled">开通额度后，在助手中配置本地 Codex。</p>
                <p v-else-if="downloaded === selected && own.issued" role="status">若提示更新配置，点「下一步」保存，再重启 ChatGPT。原密钥会保留。</p>
                <p v-else-if="downloaded === selected" role="status">核对站点后点「网页领取」。粘贴个人密钥，点「下一步」保存。</p>
                <p v-else-if="own.enabled">{{ own.issued ? '更新前请退出旧助手。换密钥时，在原助手里点「本地 Codex」旁的铅笔。' : '打开助手，核对站点，点「网页领取」后粘贴个人密钥。' }}</p>
              </div>
              <el-button type="primary" :aria-label="'下载 ' + assistantName" :icon="Download"
                :loading="downloading" @click="downloadAssistant">下载助手</el-button>
            </template>
            <h3 v-else-if="isWindows" class="grow">在 Windows 上配置 Codex</h3>
            <template v-else>
              <div class="grow">
                <h3>在 Mac 上配置 Codex</h3>
                <p>退出 ChatGPT，在「终端」粘贴命令，再粘贴个人密钥。</p>
              </div>
              <el-button type="primary" :icon="CopyDocument" @click="copy(macSetup)">复制命令</el-button>
            </template>
          </div>
          <div class="fields">
            <div v-if="!isWindows || !hasAssistant || !own.enabled" class="field row stacked">
              <strong>接口地址</strong>
              <div class="value row">
                <code>{{ base }}</code>
                <IconButton label="复制接口地址" :icon="CopyDocument" @click="copy(base)" />
              </div>
            </div>
            <div v-if="own.enabled" class="field row">
              <template v-if="own.issued">
                <div class="status"><strong>个人密钥</strong><el-tag class="status-tag" type="success">已领取</el-tag></div>
                <div class="suffix row">
                  <code>•••• {{ own.suffix }}</code>
                  <el-dropdown trigger="click" placement="bottom-end" :disabled="busy || pending" @command="changeKey">
                    <el-button class="icon-only" text circle :icon="MoreFilled" aria-label="管理个人密钥" :disabled="busy || pending" />
                    <template #dropdown>
                      <el-dropdown-menu>
                        <el-dropdown-item command="issue" :icon="Key" :disabled="!canIssue">换新密钥</el-dropdown-item>
                        <el-dropdown-item command="revoke" :icon="Delete" class="revoke">撤销密钥</el-dropdown-item>
                      </el-dropdown-menu>
                    </template>
                  </el-dropdown>
                </div>
              </template>
              <template v-else>
                <div>
                  <strong>个人密钥</strong>
                  <p>完整密钥只显示一次，{{ hasAssistant ? '打开助手后再领取。' : '请及时保存。' }}</p>
                </div>
                <el-button type="primary" plain :disabled="!canIssue || pending" :loading="busy" @click="changeKey('issue')">
                  {{ own.issued_at ? '重新领取密钥' : '领取密钥' }}
                </el-button>
              </template>
            </div>
          </div>
          <details v-if="own.enabled" :key="platform">
            <summary class="link row">
              {{ isWindows ? '手动配置 Windows' : '查看 Mac 配置步骤' }}
              <el-icon><ArrowRight /></el-icon>
            </summary>
            <ol v-if="isWindows">
              <li>
                在开始菜单搜索「编辑帐户的环境变量」。用下方名称添加或更新用户变量，值填个人密钥。保存工作后完全退出并重启 ChatGPT。
                <div class="variable row">
                  <code>{{ variable }}</code>
                  <IconButton label="复制变量名" :icon="CopyDocument" @click="copy(variable)" />
                </div>
              </li>
              <li>在 ChatGPT 桌面版打开 Codex，进入「设置 → 模型提供商 → 添加 → 网关或自定义提供商」。已有 Phase 可直接切换。</li>
              <li>
                名称填 Phase，Base URL 填{{ hasAssistant ? '下方' : '上方' }}接口地址。身份验证选「环境变量」，填变量名 <code>{{ variable }}</code>。
                <div v-if="hasAssistant" class="variable row">
                  <code>{{ base }}</code>
                  <IconButton label="复制接口地址" :icon="CopyDocument" @click="copy(base)" />
                </div>
              </li>
              <li>保存后在「模型提供商」里切换到 Phase，新建对话。之前的对话仍用原来的账号。使用个人订阅时切回 OpenAI，再新建对话。</li>
              <li v-if="hasAssistant">画图和联网搜索需要打开上方的助手，按提示更新配置。</li>
            </ol>
            <ol v-else>
              <li>
                保存工作，按 ⌘ Q 完全退出 ChatGPT。打开「终端」，粘贴下方命令并回车。
                <div class="snippet row">
                  <pre>{{ macSetup }}</pre>
                  <IconButton :icon="CopyDocument" label="复制 Mac 配置命令" @click="copy(macSetup)" />
                </div>
              </li>
              <li>看到「Phase 密钥」后，粘贴个人密钥并回车。输入时不显示字符。</li>
              <li>ChatGPT 会自动打开，新建对话即可使用。换新密钥后重新运行一次。</li>
              <li>使用个人订阅时，在「设置 → 模型提供商」切回 OpenAI，再新建对话。</li>
            </ol>
          </details>
        </el-card>
        <div class="side">
          <el-card class="usage">
            <div class="row">
              <h2>{{ own.quota?.since ? '重置后已用' : own.quota ? (own.quota.period === 'week' ? '本周用量' : '本月用量') : '我的用量' }}</h2>
              <IconButton label="刷新用量" :icon="Refresh" :loading="pending" :disabled="busy" @click="load" />
            </div>
            <template v-if="own.enabled">
              <template v-if="own.quota">
                <QuotaMeter :quota="own.quota" />
                <div v-if="own.quota.reset" class="row stats"><span>下次重置</span>{{ formatTime(own.quota.reset) }}</div>
              </template>
              <div v-if="own.usage" class="row stats">
                <span>今日 {{ formatUSD(own.usage.today.cost) }}</span>
                <span>累计 {{ formatUSD(own.usage.total.cost) }}</span>
              </div>
              <button type="button" class="link row" :disabled="busy" @click="$router.push({ name: 'my-usage', query: { from: 'codex' } })">
                <el-icon><DataAnalysis /></el-icon><span class="grow">用量明细</span><el-icon><ArrowRight /></el-icon>
              </button>
            </template>
            <div v-else class="row stats">
              <span>本地 Codex 尚未开通</span>
              <el-button v-if="auth.isSupervisor" type="primary" @click="$router.push({ name: 'ai-usage', query: { tab: 'keys' } })">设置成员额度</el-button>
            </div>
            <p v-if="own.reset_at">网关记录已重建，仅统计 {{ new Date(own.reset_at).toLocaleDateString('zh-CN') }} 重建后的用量。</p>
          </el-card>
          <MyDevices :key="auth.user?.id" v-if="!heldDraft && auth.showModule('handoff') && overview.handoff"
            :assistant="hasAssistant ? assistantName : undefined" @draft="heldDraft = $event" />
        </div>
      </div>
    </template>
  </div>
  <FormDialog v-model="reveal" title="个人密钥" size="sm" readonly :before-close="leaveKey" @update:model-value="forget">
    <template #after>
      <p>{{ hint }}</p>
      <el-input v-if="reveal" type="password" aria-label="个人密钥" show-password :model-value="secret" readonly autocomplete="off" />
      <el-button class="copy" type="primary" :icon="CopyDocument" @click="copyKey">复制密钥</el-button>
    </template>
  </FormDialog>
</template>

<style scoped>
.local, .side { display: grid; grid-template-columns: minmax(0, 1fr); align-content: start; gap: 16px; }
.local { min-height: 200px; }
.cards { display: grid; grid-template-columns: minmax(0, 3fr) minmax(320px, 2fr); gap: 16px; align-items: start; }
.single { grid-template-columns: minmax(0, 1fr); }
.row, .intro, .status { display: flex; gap: 12px; align-items: center; }
.row { justify-content: space-between; }
.intro { padding-top: 20px; font-size: var(--lab-display); font-weight: 600; }
.intro .el-icon {
  width: 48px; height: 48px; border-radius: var(--lab-radius-lg); color: var(--lab-selected-fg);
  font-size: var(--el-font-size-extra-large); background: var(--lab-selected-bg);
}
h2, h3 { font-size: var(--el-font-size-large); margin: 0; font-weight: 600; }
h3 { font-size: var(--lab-heading); }
.grow { flex: 1; min-width: 0; }
p, .stats { margin: 4px 0 0; font-size: var(--lab-caption); color: var(--lab-text-2); line-height: 1.6; }
.setup { container-type: inline-size; }
.system { margin: 8px 0 24px; gap: 16px; }
.system-icon { flex: none; width: 40px; color: var(--el-color-primary); }
.system .el-button { height: 40px; }
.fields { background: var(--lab-bg-subtle); padding: 0 16px; border-radius: var(--lab-radius-lg); }
.field { min-height: 40px; padding: 12px 0; }
.field + .field { border-top: 1px solid var(--lab-border); }
.field strong { white-space: nowrap; font-weight: 500; }
.value, .status, .suffix { gap: 8px; }
.status { flex-wrap: wrap; }
.value { min-width: 0; }
.icon-button, .suffix { flex: none; }
/* The menu is teleported and its items take no scope id. */
:global(.el-dropdown-menu__item.revoke) { color: var(--el-color-danger); }
code, pre { color: var(--lab-text); font-family: var(--lab-mono); overflow-wrap: anywhere; white-space: pre-wrap; user-select: all; }
.link {
  width: 100%; border: none; border-top: 1px solid var(--lab-border); padding: 16px 0 0; margin-top: 20px;
  color: var(--lab-text); background: transparent; cursor: pointer; text-align: left; font: inherit; line-height: 24px;
}
.link:hover, .link .el-icon:first-child { color: var(--lab-link); }
.link .el-icon { font-size: var(--lab-heading); }
.link .el-icon:last-child { color: var(--lab-text-3); }
summary::-webkit-details-marker { display: none; }
details[open] summary .el-icon { transform: rotate(90deg); }
ol { margin: 12px 0 0; display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px; padding-left: 24px; line-height: 1.65; }
.variable { justify-content: flex-start; }
.snippet { align-items: flex-start; padding: 8px; margin: 8px 0; background: var(--lab-bg-subtle); border-radius: var(--lab-radius); }
.snippet pre { margin: 4px 0; min-width: 0; font-size: var(--lab-caption); }
.usage .quota { margin: 16px 0; gap: 12px; color: var(--lab-text-2); }
.usage .quota :deep(b) { color: var(--lab-text); font-size: var(--lab-display); font-weight: 600; }
.stats { flex-wrap: wrap; gap: 4px 12px; font-variant-numeric: tabular-nums; }
.copy { margin-top: 16px; }
@container (max-width: 480px) {
  .system { flex-wrap: wrap; gap: 12px; margin: 0 0 16px; }
  .system .el-button { width: 100%; }
  .fields { padding: 0 12px; }
  .field { padding: 8px 0; gap: 8px; }
  .stacked { align-items: stretch; flex-direction: column; gap: 0; padding-top: 12px; }
  code { font-size: var(--lab-caption); }
  .link { margin-top: 12px; padding-top: 12px; }
}
@container (max-width: 300px) {
  .fields { padding-inline: 8px; }
  .status, .suffix { gap: 4px; }
  .status .el-tag { padding-inline: 6px; }
}
@media (max-width: 960px) {
  .cards, .cards.single { display: flex; flex-direction: column; align-items: stretch; gap: 12px; }
  .side { display: contents; }
  .setup { order: 1; }
  .side :deep(.device-guide) { order: 2; }
}
@media (max-width: 768px) {
  .intro { display: none; }
  h2 { font-size: var(--lab-heading); }
  .usage .quota { margin: 12px 0; }
  .usage .link { margin-top: 12px; padding-top: 12px; }
  .setup :deep(.el-radio-button__inner) { padding-inline: 12px; }
}
</style>
