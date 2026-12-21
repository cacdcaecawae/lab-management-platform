<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { ElMessage, type InputInstance } from 'element-plus'
import { authApi, type EmailStep } from '@/api/auth'
import FormDialog from '@/components/FormDialog.vue'
import { useFieldErrors } from '@/utils/errors'

const props = defineProps<{ mode: 'bind' | 'verify' | 'change'; current: string; twoFactor: boolean }>()
const emit = defineEmits<{ close: []; saved: [] }>()
const title = { bind: '绑定邮箱', verify: '验证邮箱', change: '更换邮箱' }[props.mode]
const password = ref('')
const email = ref(props.mode === 'verify' ? props.current : '')
const code = ref('')
const input = ref<InputInstance>()
const step = ref<EmailStep>('start')
const busy = ref(false)
const errors = useFieldErrors(['password', 'email', 'code'])
const disabled = computed(() => step.value === 'start'
  ? !password.value || !email.value || (props.mode === 'change' && email.value.toLowerCase() === props.current.toLowerCase())
    || (props.twoFactor && !/^\d{6}$/.test(code.value))
  : !/^\d{6}$/.test(code.value))

function restart() {
  step.value = 'start'
  password.value = code.value = ''
  errors.clear()
}

async function submit() {
  busy.value = true
  errors.clear()
  try {
    const result = await authApi.emailStep({
      step: step.value, email: email.value,
      password: step.value === 'start' ? password.value : undefined,
      code: code.value || undefined,
    })
    if (!result) {
      ElMessage.success('安全邮箱已验证')
      emit('close')
      emit('saved')
      return
    }
    step.value = result.step
    password.value = code.value = ''
    busy.value = false
    await nextTick()
    input.value?.focus()
  } catch (e) {
    code.value = ''
    errors.handle(e)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <FormDialog :model-value="true" size="sm" :title="title" :loading="busy" :disabled="disabled"
    :confirm-text="step === 'start' ? '发送验证码' : '确认' + title"
    :before-close="(done: () => void) => { if (!busy) done() }" @update:model-value="emit('close')" @submit="submit">
    <template #extra>
      <el-button v-if="step !== 'start'" link :disabled="busy" @click="restart">重新开始</el-button>
    </template>
    <template v-if="step === 'start'">
      <el-form-item v-if="current" label="当前邮箱"><span class="address">{{ current }}</span></el-form-item>
      <el-form-item v-if="mode !== 'verify'" :label="mode === 'change' ? '新邮箱' : '邮箱'" required :error="errors.fe('email')">
        <el-input v-model.trim="email" type="email" autocomplete="email" :disabled="busy" maxlength="254" />
      </el-form-item>
      <el-form-item label="当前密码" required :error="errors.fe('password')">
        <el-input v-model="password" type="password" show-password autocomplete="current-password" :disabled="busy" />
      </el-form-item>
      <el-form-item v-if="twoFactor" label="身份验证器动态码" required :error="errors.fe('code')">
        <el-input v-model.trim="code" inputmode="numeric" autocomplete="one-time-code" maxlength="6" placeholder="6 位数字" :disabled="busy" />
      </el-form-item>
    </template>
    <template v-else>
      <p class="address" role="status">验证码已发送至 {{ email }}，10 分钟内有效。</p>
      <el-form-item :label="mode === 'change' ? '新邮箱验证码' : '邮箱验证码'"
        required :error="errors.fe('code')">
        <el-input ref="input" v-model.trim="code" inputmode="numeric" autocomplete="one-time-code" maxlength="6" placeholder="6 位数字" :disabled="busy" />
      </el-form-item>
    </template>
    <el-alert v-for="msg in errors.others.value" :key="msg" :title="msg" type="error" :closable="false" />
  </FormDialog>
</template>

<style scoped>
.address { overflow-wrap: anywhere; }
</style>
