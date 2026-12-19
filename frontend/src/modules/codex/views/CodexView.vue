<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { CopyDocument, DataAnalysis, Download, Monitor, Refresh, VideoPlay } from '@element-plus/icons-vue'
import macDemo from '@/assets/codex-mac.mp4'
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
const showMacDemo = ref(false)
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
const variable = 'PHASE_CODEX_KEY'
// Scope the key to this launch. Never include its value in a copied command.
const macStart = `(printf 'Phase 密钥：' && read -rs ${variable} && export ${variable} && echo && test -n "$${variable}" && open -a ChatGPT)`
const canIssue = computed(() => overview.value?.available && !own.value?.missing && !own.value?.sync_pending && !own.value?.operator_required)
let active = true
function forget() {
  secret.value = ''
  reveal.value = false
}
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
  } catch {
    ElMessage.warning({ message: '请选中文字手动复制', grouping: true })
  }
}
function syncMessage(synced: boolean) {
  if (!synced) ElMessage.warning('本站已阻止访问。网关暂时无法同步，请联系运维核对。')
}

async function downloadAssistant() {
  if (downloading.value) return
  downloading.value = true
  try {
    await codex.assistant()
  } catch (err) {
    if (active) showActionError(err)
  } finally {
    downloading.value = false
  }
}

async function changeKey(action: 'issue' | 'revoke') {
  if (busy.value || !own.value) return
  const member = own.value.id
  const replace = own.value.issued
  const revoke = action === 'revoke'
  if (replace) {
    const label = revoke ? '撤销密钥' : '刷新密钥'
    const warning = revoke ? '所有设备上的这把密钥都会立即失效。'
      : '旧密钥会立即失效。请在每台电脑上更新密钥，本期用量将保留。'
    if (!await ElMessageBox.confirm(warning, label, {
      type: 'warning', confirmButtonText: label, cancelButtonText: '取消',
    }).then(() => true, () => false)) return
  }
  if (!active || member !== auth.user?.id) return
  busy.value = true
  forget()
  try {
    if (revoke) {
      syncMessage((await codex.revoke()).synced)
    } else {
      const result = await codex.issue(replace)
      if (active && member === auth.user?.id) {
        secret.value = result.key
        reveal.value = true
      }
    }
  } catch (e) {
    if (active) showActionError(e)
  } finally {
    if (active) await load()
    busy.value = false
  }
}
</script>

<template>
  <div v-loading="pending" class="local">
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
      <el-card shadow="never">
        <div class="intro">
          <div class="badge"><el-icon><Monitor /></el-icon></div>
          <div class="grow">
            <h2>在电脑上使用 Phase</h2>
          </div>
          <IconButton v-if="own.enabled" label="我的用量" :icon="DataAnalysis" :disabled="busy"
            @click="$router.push({ name: 'my-usage', query: { from: 'codex' } })" />
          <IconButton label="刷新用量" :icon="Refresh" :disabled="busy" @click="load" />
        </div>
        <el-alert v-if="!overview.available" :closable="false" type="warning" show-icon
                  title="网关尚未就绪，用量暂时无法查询" />
        <el-alert v-else-if="own.operator_required" :closable="false" type="warning" title="本地使用已暂停。请联系运维核对网关，再由管理员或导师保存额度。" />
        <el-alert v-else-if="own.missing" :closable="false" type="warning" title="网关记录缺失，请由管理员或导师核对用量后重建。" />
        <el-alert v-else-if="own.sync_pending" :closable="false" type="warning" title="额度待同步，暂停使用。请管理员或导师重新保存额度。" />
        <el-alert v-else-if="own.needs_refresh" :closable="false" type="warning" title="网关配置已变化，请刷新密钥后重新配置。" />
        <p v-if="own.reset_at">网关记录已重建，仅统计 {{ new Date(own.reset_at).toLocaleDateString('zh-CN') }} 重建后的用量。</p>
        <div class="personal">
          <section v-if="own.enabled" class="meter">
            <template v-if="own.quota">
              <b>{{ own.quota.period === 'week' ? '本周' : '本月' }}已用金额</b>
              <QuotaMeter :quota="own.quota" />
              <span v-if="own.quota.reset">下次刷新 {{ formatTime(own.quota.reset) }}</span>
            </template>
            <span v-if="own.usage">今日 {{ formatUSD(own.usage.today.cost) }} · 累计 {{ formatUSD(own.usage.total.cost) }}</span>
          </section>
          <div v-else class="hint">
            <el-button v-if="auth.isSupervisor" type="primary" @click="$router.push({ name: 'ai-usage', query: { tab: 'keys' } })">设置成员额度</el-button>
            <span v-else>本地 Codex 尚未开通</span>
          </div>
          <!-- the order a new member follows: the key first, then Codex, then (optional) the phone -->
          <ol v-if="own.enabled || overview.windows" class="steps">
            <li v-if="own.enabled">
              <h3>领取个人密钥</h3>
              <div class="pair key">
                <template v-if="own.issued">
                  <span>个人密钥</span><code>•••• {{ own.suffix }}</code>
                  <IconButton label="刷新密钥" :icon="Refresh" :disabled="!canIssue || busy" @click="changeKey('issue')" />
                  <el-button text type="danger" :disabled="busy" @click="changeKey('revoke')">撤销密钥</el-button>
                </template>
                <el-button v-else type="primary" :disabled="!canIssue" :loading="busy" @click="changeKey('issue')">
                  {{ own.issued_at ? '重新领取密钥' : '领取密钥' }}
                </el-button>
              </div>
            </li>
            <li>
              <h3>{{ own.enabled ? '配置 Codex' : '下载配置助手' }}</h3>
              <div class="pair">
                <span>接口地址</span><code>{{ base }}</code>
                <IconButton label="复制接口地址" :icon="CopyDocument" @click="copy(base)" />
              </div>
              <div v-if="overview.windows" class="helper">
                <div class="pair">
                  <strong>Windows 配置助手</strong>
                  <IconButton label="下载 Windows 配置助手" :icon="Download" :loading="downloading" @click="downloadAssistant" />
                </div>
                <span v-if="own.enabled">双击 PhaseCodex.exe，粘贴接口地址和个人密钥。重启 ChatGPT 后新对话默认使用 Phase，之前的对话仍用原来的账号。换密钥时再打开同一个助手。</span>
              </div>
              <el-collapse v-if="own.enabled">
                <el-collapse-item name="setup">
                  <template #title>
                    <span>手动配置 Codex</span><span class="platforms">Mac · Windows</span>
                  </template>
                  <el-button type="primary" link :icon="VideoPlay" @click="showMacDemo = true">播放 Mac 设置演示</el-button>
                  <ol class="setup">
                    <li>
                      让 ChatGPT 读取个人密钥。已设置好环境变量可直接到下一步。
                      <details>
                        <summary>Mac 首次设置或更新密钥</summary>
                        <p>保存工作，按 ⌘ Q 完全退出 ChatGPT。在「终端」运行下方命令。</p>
                        <div class="snippet">
                          <pre>{{ macStart }}</pre>
                          <IconButton :icon="CopyDocument" label="复制 Mac 启动命令" @click="copy(macStart)" />
                        </div>
                        <p>看到「Phase 密钥」提示后，粘贴密钥并回车。输入时不显示字符。仅本次启动有效。</p>
                      </details>
                      <details>
                        <summary>Windows 手动设置密钥</summary>
                        <p>在开始菜单搜索「编辑帐户的环境变量」。在用户变量中添加或更新 <code>PHASE_CODEX_KEY</code>，变量值填个人密钥。保存工作后完全退出并重启 ChatGPT。</p>
                      </details>
                    </li>
                    <li>在 ChatGPT 桌面版打开 Codex，进入「设置 → 模型提供商 → 添加 → 网关或自定义提供商」。已有 Phase 可直接切换。</li>
                    <li>
                      名称填 Phase，Base URL 填上方接口地址。身份验证选「环境变量」，填下方变量名。
                      <div class="pair">
                        <code>{{ variable }}</code>
                        <IconButton label="复制变量名" :icon="CopyDocument" @click="copy(variable)" />
                      </div>
                    </li>
                    <li>保存后在「模型提供商」里切换到 Phase，新建对话。之前的对话仍用原来的账号。使用个人订阅时切回 OpenAI，再新建对话。</li>
                  </ol>
                </el-collapse-item>
              </el-collapse>
            </li>
            <li v-if="overview.windows && overview.handoff">
              <h3>远程连接（可选）</h3>
              <p>在助手里开启「远程连接」并选择工作目录。</p>
            </li>
          </ol>
        </div>
      </el-card>
      <MyDevices :key="auth.user?.id" v-if="!heldDraft && auth.showModule('handoff') && overview.handoff"
        @draft="heldDraft = $event" />
    </template>
  </div>
  <el-dialog v-model="showMacDemo" title="在 Mac 上连接 Phase" width="min(1080px, 95vw)" align-center destroy-on-close>
    <video :src="macDemo" aria-label="在 ChatGPT 的 Codex 中添加 Phase 并切回个人提供商" controls playsinline muted autoplay />
  </el-dialog>
  <FormDialog v-model="reveal" title="个人密钥" size="sm" readonly @update:model-value="forget">
    <template #after>
      <p>完整密钥只显示一次。请先存入自己的密码管理器。</p>
      <el-input type="password" aria-label="个人密钥" show-password :model-value="secret" readonly autocomplete="off" />
      <el-button class="copy" type="primary" :icon="CopyDocument" @click="copy(secret)">复制密钥</el-button>
    </template>
  </FormDialog>
</template>

<style scoped>
.local { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; min-height: 200px; }
h2 { font-size: var(--el-font-size-large); margin: 0; font-weight: 600; }
p { color: var(--lab-text-2); line-height: 1.6; margin: 8px 0; }
.intro, .pair, .helper { display: flex; gap: 12px; align-items: center; }
.grow { flex: 1; }
.intro { margin-bottom: 20px; }
.badge { background: var(--lab-selected-bg); color: var(--lab-selected-fg); padding: 16px; display: flex; border-radius: var(--lab-radius-lg); font-size: var(--el-font-size-extra-large); }
.personal { display: grid; grid-template-columns: 2fr 3fr; gap: 24px; margin: 16px 0; align-items: start; }
.meter, .hint { border-radius: var(--lab-radius-lg); padding: 16px 20px; background: var(--lab-bg-subtle); }
.meter { display: grid; gap: 12px; }
.meter .el-progress { margin: 16px 0; }
.steps li, .setup li { min-width: 0; }
.steps h3 { margin: 0 0 4px; font-size: inherit; font-weight: 600; }
.key { flex-wrap: wrap; }
.helper { flex-wrap: wrap; gap: 4px 20px; }
.helper span { color: var(--lab-text-2); line-height: 1.6; }
.pair { min-height: 44px; }
.pair span { flex: none; color: var(--lab-text-3); }
code, pre { font-family: var(--lab-mono); color: var(--lab-text); overflow-wrap: anywhere; white-space: pre-wrap; }
.platforms { margin-left: 12px; font-weight: 400; color: var(--lab-text-3); font-size: var(--el-font-size-small); }
video { display: block; width: 100%; aspect-ratio: 16 / 9; max-height: calc(100dvh - 132px); border-radius: var(--lab-radius); }
summary { padding: 8px 0; cursor: pointer; font-weight: 500; }
.steps, .setup { display: grid; gap: 12px; line-height: 1.6; margin: 16px 0 0; padding-left: 24px; grid-template-columns: minmax(0, 1fr); }
.steps { gap: 20px; margin: 0; }
.steps > li::marker, .setup li::marker { font-weight: 600; }
.snippet { display: flex; gap: 8px; align-items: flex-start; padding: 8px 12px; background: var(--lab-bg-subtle); border-radius: var(--lab-radius); }
.snippet pre { margin: 4px 0; min-width: 0; flex: 1; line-height: 1.6; user-select: all; }
.copy { margin-top: 16px; }
@media (max-width: 1024px) {
  .personal { grid-template-columns: minmax(0, 1fr); gap: 12px; }
}
@media (max-width: 768px) {
  .badge { display: none; }
  .pair { gap: 8px; }
  .platforms { display: none; }
}
</style>
