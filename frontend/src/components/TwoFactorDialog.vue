<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { ElMessage, type InputInstance } from 'element-plus'
import QRCode from 'qrcode'
import { authApi, type TwoFactorProof } from '@/api/auth'
import { useAuthStore } from '@/stores/auth'
import { copyText } from '@/utils/clipboard'
import { useFieldErrors } from '@/utils/errors'
import FormDialog from './FormDialog.vue'

const props = defineProps<{
  mode: 'setup' | 'regenerate' | 'disable'
  managed?: {
    account: { id: number; name: string; username?: string }
    disable: (id: number, body: TwoFactorProof) => Promise<void>
  }
}>()
const emit = defineEmits<{ close: []; saved: [] }>()
const auth = useAuthStore()
const password = ref('')
const code = ref('')
const recovery = ref(false)
const checked = ref(false)
const secret = ref('')
const qr = ref('')
const codes = ref<string[]>([])
const input = ref<InputInstance>()
const busy = ref(false)
const errors = useFieldErrors(['password', 'code'])
const title = computed(() => {
  if (codes.value.length) return '保存恢复码'
  return { setup: '开启二次验证', regenerate: '重新生成恢复码', disable: '关闭二次验证' }[props.mode]
})
const needsCode = computed(() => props.managed ? auth.user?.two_factor_enabled : props.mode !== 'setup' || !!secret.value)
const disabled = computed(() => (!secret.value && !password.value) || (!!props.managed && !checked.value)
  || (needsCode.value && (recovery.value ? !code.value : !/^\d{6}$/.test(code.value))))

function switchCode() {
  recovery.value = !recovery.value
  code.value = ''
  errors.clear()
  void nextTick(() => input.value?.focus())
}

async function submit() {
  busy.value = true
  errors.clear()
  try {
    if (props.mode === 'setup' && !secret.value) {
      const result = await authApi.setupTwoFactor(password.value)
      password.value = ''
      secret.value = result.secret
      qr.value = await QRCode.toDataURL(result.uri, { width: 220 })
      return
    }
    if (props.mode === 'disable') {
      if (props.managed) {
        await props.managed.disable(props.managed.account.id, {
          password: password.value, code: code.value || undefined, identity_checked: checked.value,
        })
      } else {
        await authApi.disableTwoFactor(password.value, code.value)
      }
      ElMessage.success('二次验证已关闭')
      emit('close')
    } else {
      const result = props.mode === 'setup' ? await authApi.recoveryCodes('enable', code.value)
        : await authApi.recoveryCodes('regenerate', code.value, password.value)
      codes.value = result.recovery_codes
    }
    password.value = code.value = secret.value = qr.value = ''
    emit('saved')
  } catch (e) {
    code.value = ''
    errors.handle(e)
  } finally {
    busy.value = false
    if (secret.value) void nextTick(() => input.value?.focus())
  }
}

function download() {
  const link = document.createElement('a')
  link.href = URL.createObjectURL(new Blob([codes.value.join('\n')], { type: 'text/plain' }))
  link.download = 'Phase-恢复码.txt'
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 1000)
}
</script>

<template>
  <FormDialog :model-value="true" size="sm" :title="title" :loading="busy" :disabled="disabled"
    :readonly="!!codes.length" :cancel-text="codes.length ? '完成' : undefined"
    :confirm-text="mode === 'setup' ? (secret ? '验证并开启' : '下一步') : mode === 'regenerate' ? '作废旧码并重新生成' : '确认关闭'"
    :before-close="() => { if (!busy) emit('close') }" @submit="submit">
    <template v-if="!codes.length">
      <el-form-item v-if="managed">
        <el-checkbox v-model="checked" :disabled="busy" class="check">
          我已核实 {{ managed.account.name }}（{{ managed.account.username }}）的身份
        </el-checkbox>
      </el-form-item>
      <div v-if="secret" class="setup">
        <strong>请用身份验证器 App 扫码</strong>
        <img v-if="qr" :src="qr" alt="二次验证绑定二维码" width="220" height="220" />
        <details :open="!qr">
          <summary>手动输入密钥</summary>
          <code>{{ secret }}</code>
          <el-button link type="primary" @click="copyText(secret)">复制密钥</el-button>
        </details>
      </div>
      <el-form-item v-else :label="managed ? '您的登录密码' : '当前密码'" required :error="errors.fe('password')">
        <el-input v-model="password" type="password" show-password autocomplete="current-password" :disabled="busy" />
      </el-form-item>
      <el-form-item v-if="needsCode" :label="recovery ? '恢复码' : '身份验证器动态码'" required :error="errors.fe('code')">
        <el-input ref="input" v-model.trim="code" :inputmode="recovery ? 'text' : 'numeric'" :maxlength="recovery ? 48 : 6"
          :placeholder="recovery ? '请输入一个未使用的恢复码' : '6 位数字'" autocomplete="one-time-code" :spellcheck="false" :disabled="busy" />
      </el-form-item>
      <el-alert v-for="msg in errors.others.value" :key="msg" :title="msg" type="error" :closable="false" />
    </template>
    <template v-if="codes.length" #after>
      <el-alert title="恢复码只显示这一次。" type="warning" show-icon :closable="false" />
      <pre class="codes">{{ codes.join('\n') }}</pre>
    </template>
    <template #extra>
      <template v-if="codes.length">
        <el-button @click="copyText(codes.join('\n'))">复制</el-button>
        <el-button @click="download">下载</el-button>
      </template>
      <el-button v-else-if="needsCode && !secret" link type="primary" :disabled="busy" @click="switchCode">
        {{ recovery ? '使用动态码' : '使用恢复码' }}
      </el-button>
    </template>
  </FormDialog>
</template>

<style scoped>
.setup { display: grid; justify-items: center; gap: 8px; margin-bottom: 18px; }
.setup img { max-width: 100%; height: auto; }
details { max-width: 100%; text-align: center; overflow-wrap: anywhere; }
summary { cursor: pointer; color: var(--el-color-primary); }
code { display: block; margin: 8px auto; user-select: all; }
.codes {
  margin: 14px 0 0; padding: 12px; color: var(--lab-text); background: var(--lab-bg-subtle); border-radius: var(--lab-radius);
  line-height: 1.9; text-align: center; white-space: pre-wrap; overflow-wrap: anywhere; user-select: all;
}
.check { height: auto; white-space: normal; overflow-wrap: anywhere; }
</style>
