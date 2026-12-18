<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { ApiError } from '@/api/client'
import { authApi } from '@/api/auth'
import icon from '@/assets/phase-icon.png'

// A forgotten password: the student number and the account's address, the code mailed there, a new password. The
// server answers the same whether or not the two belong together, so the page cannot say which one is wrong.
const form = reactive({ username: '', email: '', email_code: '', password: '', confirm: '' })
const errors = ref<string[]>([])
const under = ref<Record<string, string>>({}) // the address, the code and the password show what is wrong under them
const FIELDS = ['email', 'email_code', 'password']
const available = ref(true) // until the server says the site's mail is off
const sending = ref(false)
const loading = ref(false)
const done = ref(false)
const wait = ref(0) // seconds until another code can be asked for (the server holds a request for a minute)
let timer = 0

function report(e: unknown, offline: string, field = '') {
  if (e instanceof ApiError && e.body.code === 'mail_off') {
    available.value = false
    return
  }
  const said = e instanceof ApiError ? (e.body.errors ?? { [field]: e.message }) : { [field]: offline }
  const texts = Object.entries(said).map(([key, text]) => [key, [text].flat().join('；')] as const)
  under.value = Object.fromEntries(texts.filter(([key]) => FIELDS.includes(key)))
  errors.value = texts.filter(([key]) => !FIELDS.includes(key)).map(([, text]) => text)
}

// Only a plausible request can ask for a code; the server checks it properly.
const askable = computed(() => !!form.username.trim() && /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(form.email.trim()))
onMounted(async () => {
  try {
    available.value = (await authApi.forgotPassword()).available
  } catch {
    // asking for a code will tell
  }
})
onBeforeUnmount(() => clearInterval(timer))
// The hold is that number and address's: corrected, they can be sent a code at once.
watch(() => [form.username, form.email], () => {
  clearInterval(timer)
  wait.value = 0
})

async function sendCode() {
  if (sending.value || wait.value || loading.value) return
  errors.value = []
  under.value = {}
  sending.value = true
  try {
    await authApi.csrf()
    await authApi.resetCode({ username: form.username, email: form.email })
    ElMessage.success('学号和邮箱与账号一致时，验证码会发到这个邮箱，10 分钟内有效')
    wait.value = 60
    timer = window.setInterval(() => {
      if (--wait.value <= 0) clearInterval(timer)
    }, 1000)
  } catch (e) {
    report(e, '验证码还未发出，请检查网络后重试', 'email')
  } finally {
    sending.value = false
  }
}

async function submit() {
  if (loading.value || done.value) return
  errors.value = []
  under.value = {}
  if (form.password !== form.confirm) {
    errors.value = ['两次输入的密码不一致']
    return
  }
  loading.value = true
  try {
    await authApi.csrf()
    const { confirm: _, ...body } = form
    await authApi.resetPassword(body)
    form.password = form.confirm = form.email_code = ''
    done.value = true
  } catch (e) {
    report(e, '没有收到结果，请先用新密码登录试试')
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="auth-page">
    <div class="auth-panel">
      <img class="auth-logo" :src="icon" alt="" />
      <h2>找回密码</h2>
      <template v-if="done">
        <p class="auth-sub">密码已重置，请用新密码登录。</p>
        <router-link :to="{ name: 'login' }">返回登录</router-link>
      </template>
      <template v-else-if="!available">
        <p class="auth-sub">本站没有开启邮件</p>
        <router-link :to="{ name: 'login' }">返回登录</router-link>
      </template>
      <el-form v-else label-position="top" size="large" :disabled="loading" @submit.prevent="submit">
        <el-form-item label="学号 / 工号" required>
          <el-input v-model="form.username" autocomplete="username" :disabled="sending" />
        </el-form-item>
        <el-form-item label="邮箱" required :error="under.email">
          <el-input v-model="form.email" autocomplete="email" :disabled="sending">
            <template #append>
              <el-button class="auth-code" :loading="sending" :disabled="!askable || !!wait" @click="sendCode">
                {{ wait ? `${wait} 秒后可重发` : '发送验证码' }}
              </el-button>
            </template>
          </el-input>
        </el-form-item>
        <el-form-item label="邮箱验证码" required :error="under.email_code">
          <el-input v-model="form.email_code" inputmode="numeric" maxlength="6" autocomplete="one-time-code" />
        </el-form-item>
        <el-form-item label="新密码" required :error="under.password">
          <el-input v-model="form.password" type="password" show-password autocomplete="new-password" />
        </el-form-item>
        <el-form-item label="确认新密码" required>
          <el-input v-model="form.confirm" type="password" show-password autocomplete="new-password" />
        </el-form-item>
        <el-alert v-for="msg in errors" :key="msg" :title="msg" type="error" :closable="false" class="auth-alert" />
        <el-button type="primary" native-type="submit" :loading="loading" class="auth-submit">重置密码</el-button>
      </el-form>
    </div>
  </div>
</template>
