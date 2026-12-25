<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Loading } from '@element-plus/icons-vue'
import { agentApi, type AgentConnection } from '@/api/agent'
import FormDialog from '@/components/FormDialog.vue'
import { useAuthStore } from '@/stores/auth'
import { copyText } from '@/utils/clipboard'
import { useFieldErrors } from '@/utils/errors'

const props = defineProps<{ twoFactor: boolean }>()
const emit = defineEmits<{ close: []; saved: [] }>()
const auth = useAuthStore()
const password = ref('')
const code = ref('')
const prompt = ref('')
const busy = ref(false)
const errors = useFieldErrors(['password', 'code'])
const disabled = computed(() => !prompt.value && (!password.value || (props.twoFactor && !/^\d{6}$/.test(code.value))))
const LIFE = 10 * 60 * 1000 // keys.CODE_SECONDS
let timer: ReturnType<typeof setTimeout> | undefined
let before: AgentConnection[] = [] // connected already when the code was asked for
let left = false

// Read by the AI client, which picks the shell and fills in which of the two it is.
function promptFor(connectCode: string) {
  const site = location.origin
  const args = `${site} ${connectCode} client`
  return `把 Phase 课题组管理平台接入你自己，以后我可以让你在里面查询和操作。这是我本人${auth.user?.name ? `（${auth.user.name}）` : ''}的接入码，10 分钟内只能用一次，不要转发。

在这台电脑上运行下面其中一条命令，把末尾的 client 换成 codex 或 claude，指你自己。命令需要联网，并会写入你自己的配置；沙箱拦住时请向我申请放行。这台电脑的系统账号如果是多人共用的，不要运行，先告诉我。

PowerShell：
& ([scriptblock]::Create((irm ${site}/api/agent/connect.ps1))) ${args}

Bash：
curl -fsS ${site}/api/agent/connect.sh | sh -s -- ${args}

看到「已接入」就成功了，提醒我重新打开你再使用。没有看到就把输出告诉我，不要重复运行。
配置里有我的密钥：不要打开配置文件，也不要运行 mcp get。`
}

async function submit() {
  if (prompt.value) return copyText(prompt.value)
  busy.value = true
  errors.clear()
  try {
    before = await agentApi.connections()
    prompt.value = promptFor((await agentApi.newCode(password.value, code.value || undefined)).code)
    password.value = ''
    if (!left) watchFor(Date.now() + LIFE)
  } catch (e) {
    errors.handle(e)
  } finally {
    code.value = ''
    busy.value = false
  }
}

// Until the client has got through, or the code has ended.
function watchFor(end: number) {
  timer = setTimeout(async () => {
    const rows = await agentApi.connections().catch(() => [])
    if (!timer) return
    const row = rows.find(r => !before.some(c => c.id === r.id))
    if (row) ElMessage.success(`${row.client}（${row.computer}）已接入`)
    else if (Date.now() > end) ElMessage.warning('接入码已过期，请重新接入')
    else return watchFor(end)
    emit('close')
    emit('saved')
  }, 3000)
}
onBeforeUnmount(() => {
  left = true
  clearTimeout(timer)
  timer = undefined
})
</script>

<template>
  <FormDialog :model-value="true" :size="prompt ? 'md' : 'sm'" title="接入 AI 工具" :loading="busy" :disabled="disabled"
    :confirm-text="prompt ? '复制提示词' : '下一步'" :cancel-text="prompt ? '关闭' : undefined"
    :before-close="() => { if (!busy) emit('close') }" @submit="submit">
    <template v-if="prompt">
      <p class="lead">粘给自己电脑上的 Codex 或 Claude Code</p>
      <pre class="prompt" tabindex="0" aria-label="接入提示词">{{ prompt }}</pre>
    </template>
    <template v-else>
      <el-form-item label="当前密码" required :error="errors.fe('password')">
        <el-input v-model="password" type="password" show-password autocomplete="current-password" :disabled="busy" />
      </el-form-item>
      <el-form-item v-if="twoFactor" label="身份验证器动态码" required :error="errors.fe('code')">
        <el-input v-model.trim="code" inputmode="numeric" autocomplete="one-time-code" maxlength="6" placeholder="6 位数字" :disabled="busy" />
      </el-form-item>
    </template>
    <el-alert v-for="msg in errors.others.value" :key="msg" :title="msg" type="error" :closable="false" />
    <template #extra>
      <span v-if="prompt" class="waiting" role="status"><el-icon class="is-loading"><Loading /></el-icon>等待接入</span>
    </template>
  </FormDialog>
</template>

<style scoped>
.lead { margin: 0 0 12px; }
.prompt {
  max-height: 52vh; margin: 0; padding: 14px 16px; overflow: auto; background: var(--lab-bg-subtle); border-radius: var(--lab-radius);
  color: var(--lab-text); font-family: inherit; font-size: var(--lab-caption); line-height: 1.7; white-space: pre-wrap; overflow-wrap: anywhere;
}
/* phone: the dialog body scrolls (theme.css), a second scroll area inside it would cut the text */
@media (max-width: 768px) { .prompt { max-height: none; } }
.waiting { display: inline-flex; align-items: center; gap: 6px; color: var(--lab-text-2); font-size: var(--lab-caption); }
</style>
