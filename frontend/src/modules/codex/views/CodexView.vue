<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { CopyDocument, Monitor, Refresh, VideoPlay } from '@element-plus/icons-vue'
import macDemo from '@/assets/codex-mac.mp4'
import PageToolbar from '@/components/PageToolbar.vue'
import FormDialog from '@/components/FormDialog.vue'
import IconButton from '@/components/IconButton.vue'
import { ApiError } from '@/api/client'
import { useUnsavedGuard } from '@/composables/useUnsavedGuard'
import { useAuthStore } from '@/stores/auth'
import { showActionError, showError, useFieldErrors } from '@/utils/errors'
import { codex, type Grant, type Overview } from '../api'
import PhoneLink from '../PhoneLink.vue'

const auth = useAuthStore()
const overview = ref<Overview>()
const own = computed(() => overview.value?.members.find(row => row.id === auth.user?.id))
const pending = ref(false)
const busy = ref(false)
const visible = ref(false)
const member = ref<Grant>()
const limit = ref(0)
const errors = useFieldErrors(['monthly_tokens'], 'monthly_tokens')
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
const models = computed(() => overview.value?.models.map(m => m.split('/').at(-1)) ?? [])
// Both zsh and bash accept this prompt. Keep the desktop key in the launch subshell.
const keyPrompt = "printf 'Phase 密钥：' && read -rs PHASE_CODEX_KEY && export PHASE_CODEX_KEY && echo"
const macStart = `(${keyPrompt} && test -n "$PHASE_CODEX_KEY" && open -a ChatGPT)`
const setupSteps = computed(() => [
  {
    title: '添加 Phase 提供商',
    path: '~/.codex/config.toml',
    help: '追加到文件末尾；已有同名配置时修改原条目。',
    label: '复制提供商配置',
    text: `[model_providers.phase]
name = "Phase"
base_url = "${base}"
env_key = "PHASE_CODEX_KEY"
wire_api = "responses"`,
  },
  {
    title: '保存命令行配置',
    path: '~/.codex/phase.config.toml',
    help: '需要 Codex 0.134 及以上。',
    label: '复制命令行配置',
    text: `model_provider = "phase"
model = "${models.value[0]}"`,
  },
  {
    title: '在终端输入密钥',
    help: '看到「Phase 密钥：」后粘贴密钥并回车。新开终端需重做此步。',
    label: '复制密钥输入命令',
    text: keyPrompt,
  },
  {
    title: '启动并核对',
    help: '在同一终端进入工作目录后运行。输入 /status 核对提供商和模型。',
    label: '复制启动命令',
    text: 'codex --profile phase',
  },
])
const canIssue = computed(() => overview.value?.available && !own.value?.missing && !own.value?.sync_pending && !own.value?.operator_required)
function status(row: Grant) {
  if (!row.active) return '已停用'
  if (row.operator_required) return '待运维核对'
  if (row.missing) return '记录缺失'
  if (row.sync_pending) return '额度待同步'
  if (!row.monthly_tokens) return '未开通'
  if (row.needs_refresh) return '待刷新'
  return row.issued ? '已领密钥' : '待领取'
}
function tone(row: Grant) {
  if (!row.active) return 'info'
  if (row.missing || row.sync_pending || row.operator_required) return 'danger'
  if (!row.monthly_tokens) return 'info'
  return row.issued && !row.needs_refresh ? 'success' : 'warning'
}
const formatted = (v?: number) => v == null ? '—' : v.toLocaleString('zh-CN')
const ratio = computed(() => {
  const row = own.value
  return row?.monthly_tokens && row.usage ? Math.min(100, row.usage.month.tokens / row.monthly_tokens * 100) : 0
})
let active = true
function forget() {
  secret.value = ''
  reveal.value = false
}
onBeforeUnmount(() => { active = false; forget() })

async function load() {
  pending.value = true
  try {
    const next = await codex.overview()
    if (!Array.isArray(next?.members) || !Array.isArray(next.models)) throw new Error('用量数据不完整')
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
function edit(row: Grant) {
  errors.clear()
  member.value = row
  limit.value = row.monthly_tokens
  visible.value = true
}
function syncMessage(synced: boolean) {
  if (!synced) ElMessage.warning('本站已阻止访问。网关暂时无法同步，请联系运维核对。')
}

async function save() {
  if (!member.value || busy.value) return
  errors.clear()
  busy.value = true
  try {
    const recover = member.value.missing && !member.value.operator_required && limit.value > 0
    if (!limit.value && !await ElMessageBox.confirm(
      `暂停后，${member.value.name} 的密钥和未激活的配置包都会失效。重新开通后需要重新配置。`,
      '暂停本地 Codex', { type: 'warning', confirmButtonText: '暂停', cancelButtonText: '取消' },
    ).then(() => true, () => false)) return
    if (recover && !await ElMessageBox.confirm(
      '重建会作废旧密钥，原用量不会计入新额度。请按本月剩余量设置，并在下月恢复正常上限。',
      '确认重建网关记录', { type: 'warning', confirmButtonText: '重建', cancelButtonText: '取消' },
    ).then(() => true, () => false)) return
    const result = await codex.change(member.value.id, limit.value, recover)
    if (!result.synced && limit.value) ElMessage.warning('无法确认网关额度，已暂停使用。请按成员状态核对后再开通。')
    else syncMessage(result.synced)
    if (member.value.id === own.value?.id && (!limit.value || recover)) forget()
    visible.value = false
    await load()
  } catch (err) {
    errors.handle(err)
  } finally {
    busy.value = false
  }
}

async function cancelSetup() {
  if (busy.value || !await ElMessageBox.confirm(
    '尚未激活的配置包将失效，已有密钥仍可使用。', '作废配置包',
    { type: 'warning', confirmButtonText: '作废', cancelButtonText: '取消' },
  ).then(() => true, () => false)) return
  busy.value = true
  try {
    await codex.cancelSetup()
  } catch (err) {
    showActionError(err)
  } finally {
    if (active) await load()
    busy.value = false
  }
}

async function changeKey(action: 'issue' | 'revoke' | 'setup') {
  if (busy.value || !own.value) return
  const replace = own.value.issued
  const replaceSetup = !!own.value.setup_pending
  const revoke = action === 'revoke'
  const setup = action === 'setup'
  const label = revoke ? '撤销密钥' : setup ? '下载配置助手' : replace ? '刷新密钥' : '领取密钥'
  let warning = replaceSetup ? '上次下载的配置包将立即失效。' : ''
  if (revoke) warning = '所有已配置的设备都将无法继续使用这把密钥，未激活的配置包也会失效。'
  else if (replace) warning += (setup ? '运行助手完成激活时，' : '') + '旧密钥会立即失效。请在所有设备上重新配置，本月额度不会重置。'
  if (warning && !await ElMessageBox.confirm(warning,
    label, { type: 'warning', confirmButtonText: label, cancelButtonText: '取消' },
  ).then(() => true, () => false)) return
  busy.value = true
  forget()
  try {
    if (setup) {
      await codex.setup(replace, replaceSetup)
    } else if (revoke) {
      syncMessage((await codex.revoke()).synced)
    } else {
      const result = await codex.issue(replace, replaceSetup)
      if (active) {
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
      <p role="status">手机接续已断开，草稿只保留在本页。</p>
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
            <p>在自己的电脑上工作。Phase 只统计用量，文件和问题由 Codex 按需发给模型。</p>
          </div>
          <IconButton label="刷新用量" :icon="Refresh" :disabled="busy" @click="load" />
        </div>
        <el-alert v-if="!overview.available" :closable="false" type="warning" show-icon
                  title="网关尚未就绪，用量暂时无法查询" />
        <el-alert v-else-if="own.operator_required" :closable="false" type="warning" title="本地使用已暂停。请联系运维核对网关，再由导师保存额度。" />
        <el-alert v-else-if="own.missing" :closable="false" type="warning" title="网关记录缺失，请由导师核对用量后重建。" />
        <el-alert v-else-if="own.sync_pending" :closable="false" type="warning" title="额度待同步，暂停使用。请导师重新保存额度。" />
        <el-alert v-else-if="own.needs_refresh" :closable="false" type="warning" title="网关配置已变化，请刷新密钥后重新配置。" />
        <p v-if="own.reset_at">网关记录已重建，仅统计 {{ new Date(own.reset_at).toLocaleDateString('zh-CN') }} 重建后的用量。</p>
        <div v-if="own.monthly_tokens" class="personal">
          <section class="meter">
            <p>本月用量 · token</p>
            <strong>{{ formatted(own.usage?.month.tokens) }}</strong> / {{ formatted(own.monthly_tokens) }}
            <el-progress v-if="own.usage" :percentage="ratio" :show-text="false" />
            <p v-if="own.usage">今日 {{ formatted(own.usage.today.tokens) }} · 累计 {{ formatted(own.usage.total.tokens) }}</p>
            <p v-else>{{ own.issued ? '暂时没有统计' : '领取密钥后开始记录' }}</p>
          </section>
          <section class="settings">
            <div class="pair">
              <span>接口地址</span><code>{{ base }}</code>
              <IconButton label="复制接口地址" :icon="CopyDocument" @click="copy(base)" />
            </div>
            <div class="pair">
              <span>个人密钥</span>
              <code>{{ own.issued ? '•••• •••• ' + own.suffix : own.issued_at ? '已撤销' : '未领取' }}</code>
            </div>
            <div class="actions">
              <el-button v-if="overview.windows" type="primary" :disabled="!canIssue" :loading="busy" @click="changeKey('setup')">配置 Windows</el-button>
              <el-button :type="overview.windows ? 'default' : 'primary'" :disabled="!canIssue || busy" @click="changeKey('issue')">
                {{ own.issued ? '刷新密钥' : '领取密钥' }}
              </el-button>
              <el-button v-if="own.issued" text type="danger" :disabled="busy" @click="changeKey('revoke')">撤销密钥</el-button>
            </div>
            <p v-if="own.setup_pending" role="status">
              助手仅支持 Windows 原生代理，WSL 请使用手动配置。请在下载后 5 分钟内解压并运行 PhaseCodex.exe。激活码只能用一次，勿转发安装包。完成后点「刷新用量」。
              <el-button link type="danger" :disabled="busy" @click="cancelSetup">作废配置包</el-button>
            </p>
          </section>
        </div>
        <p v-else class="hint">{{ auth.isAdvisor ? '如需本人使用，请在下方为自己设置月额度。' : '尚未开通。请由导师在本地 Codex 页面设置月额度。' }}</p>
        <el-collapse v-if="own.monthly_tokens && models.length">
          <el-collapse-item name="setup">
            <template #title>
              <span>手动配置 Codex</span><span class="platforms">macOS · Windows · Linux</span>
            </template>
            <el-button type="primary" link :icon="VideoPlay" @click="showMacDemo = true">播放 Mac 设置演示</el-button>
            <p>打开 ChatGPT 桌面版，选择 Codex。进入「设置 → 模型提供商 → 添加 → 网关或自定义提供商」。</p>
            <p>名称填 Phase，Base URL 复制上方接口地址。身份验证选「环境变量」，只填变量名 <code>PHASE_CODEX_KEY</code>，不要粘贴密钥。</p>
            <p>保存后切换到 Phase，新建课题组对话。切回 OpenAI 后，新对话使用个人额度。已有对话保留各自的提供商。</p>
            <p>可用模型 {{ models.join('、') }}</p>
            <details>
              <summary>Mac 首次设置密钥或读不到密钥</summary>
              <p>桌面版已能读取变量时可跳过。先把密钥存入密码管理器。保存工作，按 ⌘ Q 退出 ChatGPT。在 Mac「终端」运行下方命令。</p>
              <p>看到「Phase 密钥」提示后，才粘贴密钥并回车。输入时不显示字符。仅本次启动有效。</p>
              <div class="snippet">
                <pre>{{ macStart }}</pre>
                <IconButton :icon="CopyDocument" label="复制 Mac 启动命令" @click="copy(macStart)" />
              </div>
            </details>
            <details>
              <summary>命令行配置</summary>
              <p>已在桌面版添加 Phase 可跳过第 1 步。</p>
              <ol class="setup">
                <li v-for="step in setupSteps" :key="step.label">
                  <strong>{{ step.title }}</strong>
                  <code v-if="step.path" class="path">{{ step.path }}</code>
                  <p>{{ step.help }}</p>
                  <div class="snippet">
                    <pre>{{ step.text }}</pre>
                    <IconButton :icon="CopyDocument" :label="step.label" @click="copy(step.text)" />
                  </div>
                </li>
              </ol>
              <p>Windows：设置环境变量 <code>PHASE_CODEX_KEY</code>，跳过第 3 步；配置目录为 <code>%USERPROFILE%\.codex</code>。</p>
            </details>
          </el-collapse-item>
        </el-collapse>
      </el-card>
      <PhoneLink v-if="!heldDraft && auth.showModule('handoff') && overview.handoff && own.issued && own.monthly_tokens && !own.sync_pending && !own.needs_refresh"
        @draft="heldDraft = $event" />
      <el-card v-if="auth.isAdvisor" shadow="never">
        <PageToolbar :foldable="false"><h2>成员额度与用量</h2></PageToolbar>
        <el-table :data="overview.members" empty-text="暂无成员">
          <el-table-column prop="name" label="成员" min-width="104" />
          <el-table-column label="状态" min-width="120">
            <template #default="{ row }">
              <el-tag class="status-tag" :type="tone(row as Grant)" disable-transitions>{{ status(row as Grant) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="今日请求 / token" min-width="150">
            <template #default="{ row }">{{ formatted(row.usage?.today.calls) }} / {{ formatted(row.usage?.today.tokens) }}</template>
          </el-table-column>
          <el-table-column label="本月请求" min-width="100">
            <template #default="{ row }">{{ formatted(row.usage?.month.calls) }}</template>
          </el-table-column>
          <el-table-column label="本月 token / 上限" min-width="172">
            <template #default="{ row }">{{ formatted(row.usage?.month.tokens) }} / {{ formatted(row.monthly_tokens) }}</template>
          </el-table-column>
          <el-table-column label="累计 token" min-width="120">
            <template #default="{ row }">
              {{ formatted(row.usage?.total.tokens) }}
              <div v-if="row.reset_at">仅含 {{ new Date(row.reset_at).toLocaleDateString('zh-CN') }} 重建后</div>
            </template>
          </el-table-column>
          <el-table-column fixed="right" label="操作" width="108">
            <template #default="{ row }">
              <el-button v-if="row.active || row.monthly_tokens" type="primary" link :disabled="busy" @click="edit(row as Grant)">设置额度</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-card>
      <p class="foot">本地用量按网关所在时区统计，不含缓存命中。横线表示暂无统计。</p>
    </template>
  </div>
  <el-dialog v-model="showMacDemo" title="在 Mac 上连接 Phase" width="min(1080px, 95vw)" align-center destroy-on-close>
    <video :src="macDemo" aria-label="在 ChatGPT 的 Codex 中添加 Phase 并切回个人提供商" controls playsinline muted autoplay />
  </el-dialog>
  <FormDialog v-model="visible" :title="'本地额度 · ' + member?.name" size="sm" :loading="busy" @submit="save">
    <p v-if="member?.operator_required">请先联系运维核对网关。核对完成前只能暂停。</p>
    <p v-else-if="member?.missing">原网关记录缺失。先核对网关是否正确。设为正数并确认后重建，原用量不能自动恢复。</p>
    <p v-else-if="member?.sync_pending">上次同步结果未知。请核对目标上限，重新保存后再使用。</p>
    <el-form-item class="limit" label="每月 token 上限" :error="errors.fe('monthly_tokens')" required>
      <el-input-number v-model="limit" :min="0" :max="10000000000" :precision="0" :value-on-clear="0" />
    </el-form-item>
    <p>设为 0 将暂停使用，已领取的密钥同时作废。重新开通后需再次领取。</p>
    <el-alert v-for="msg in errors.others.value" :key="msg" :title="msg" type="error" :closable="false" />
  </FormDialog>
  <FormDialog v-model="reveal" title="个人密钥" size="sm" readonly @update:model-value="forget">
    <template #after>
      <p>密钥只显示这一次。请先存入自己的密码管理器，再复制配置或命令。不要转发。</p>
      <el-input type="password" aria-label="个人密钥" show-password :model-value="secret" readonly autocomplete="off" />
      <el-button class="copy" type="primary" :icon="CopyDocument" @click="copy(secret)">复制密钥</el-button>
    </template>
  </FormDialog>
</template>

<style scoped>
.local { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; min-height: 200px; }
h2 { font-size: var(--el-font-size-large); margin: 0; font-weight: 600; }
p { color: var(--lab-text-3); line-height: 1.6; margin: 8px 0; }
.intro, .pair, .actions { display: flex; gap: 12px; align-items: center; }
.grow { flex: 1; }
.intro { margin-bottom: 20px; }
.badge { background: var(--lab-selected-bg); color: var(--lab-selected-fg); padding: 16px; display: flex; border-radius: var(--lab-radius-lg); font-size: var(--el-font-size-extra-large); }
.personal { display: grid; grid-template-columns: 2fr 3fr; gap: 24px; margin: 16px 0; align-items: center; }
.meter, .hint { border-radius: var(--lab-radius-lg); padding: 16px 20px; background: var(--lab-bg-subtle); }
.meter strong { color: var(--lab-text); font-size: var(--el-font-size-extra-large); }
.meter .el-progress { margin: 16px 0; }
.settings { min-width: 0; }
.limit :deep(.el-form-item__error) { position: static; flex-basis: 100%; line-height: 1.5; }
.pair { min-height: 44px; }
.pair span { flex: none; color: var(--lab-text-3); }
code, pre { font-family: var(--lab-mono); color: var(--lab-text); overflow-wrap: anywhere; white-space: pre-wrap; }
.platforms { margin-left: 12px; font-weight: 400; color: var(--lab-text-3); font-size: var(--el-font-size-small); }
video { display: block; width: 100%; aspect-ratio: 16 / 9; max-height: calc(100dvh - 132px); border-radius: var(--lab-radius); }
summary { padding: 8px 0; cursor: pointer; font-weight: 500; }
.setup { display: grid; gap: 20px 44px; margin: 20px 0 16px; padding-left: 24px; grid-template-columns: minmax(0, 1fr); }
@media (max-width: 768px) {
  .platforms { display: none; } /* a second line would drop below the collapse header */
}
@media (min-width: 1200px) {
  .setup { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
.setup li::marker, .setup strong { font-weight: 600; font-size: var(--el-font-size-base); }
.path { display: inline-block; margin-left: 12px; max-width: 100%; }
.snippet { display: flex; gap: 8px; align-items: flex-start; padding: 8px 12px; background: var(--lab-bg-subtle); border-radius: var(--lab-radius); }
.snippet pre { margin: 4px 0; min-width: 0; flex: 1; line-height: 1.6; user-select: all; }
.actions { margin-top: 12px; flex-wrap: wrap; }
.actions .el-button { margin: 0; }
.copy { margin-top: 16px; }
.foot { font-size: var(--el-font-size-small); text-align: center; }
@media (max-width: 1024px) {
  .personal { grid-template-columns: minmax(0, 1fr); gap: 12px; }
}
@media (max-width: 768px) {
  .badge { display: none; }
  .pair { gap: 8px; }
  .path { display: block; margin: 4px 0 0; }
  .setup li { position: relative; }
  .setup strong { display: block; padding-right: 32px; }
  .setup .snippet { display: block; padding: 6px 8px; }
  .setup .snippet :deep(.icon-button) { position: absolute; right: 0; top: -6px; }
}
</style>
