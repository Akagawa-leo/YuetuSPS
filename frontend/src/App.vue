<template>
  <main v-if="!role" class="gate">
    <form @submit.prevent="login">
      <span>YUETU &nbsp; / &nbsp; SPS &nbsp; &nbsp; 49</span>
      <h1>隧道巡线机器人</h1>
      <p>输入本机访问码，进入巡检控制台或只读监测视图。</p>
      <el-input v-model.trim="token" type="password" show-password placeholder="访问码" autocomplete="off" />
      <el-button type="primary" native-type="submit" :disabled="!token" :loading="loading">进入系统</el-button>
      <small v-if="error" role="alert">{{ error }}</small>
      <p>本机演示访问码保存在后端的 data 目录。管理员使用 admin.key，只读用户使用 viewer.key。</p>
    </form>
  </main>
  <template v-else>
    <section class="session"><span>YUETU &nbsp; / &nbsp; {{ role === 'admin' ? '巡检管理' : '只读监测' }}</span><button @click="logout">退出登录</button></section>
    <router-view v-if="role === 'admin'" :key="$route.path" />
    <main v-else class="observer"><TwinPanel /></main>
  </template>
</template>

<script setup>
import { ref, onBeforeUnmount, onMounted } from 'vue'
import http from './api/http'
import TwinPanel from './components/TwinPanel.vue'

const token = ref(sessionStorage.getItem('yuetu-token') || '')
const role = ref('')
const loading = ref(false)
const error = ref('')
function logout() {
  sessionStorage.removeItem('yuetu-token')
  role.value = token.value = ''
}
async function login() {
  if (loading.value || !token.value) return
  loading.value = true
  error.value = ''
  try {
    const data = await http.get('/agv/simulation/role', { headers: { Authorization: `Bearer ${token.value}` }, silent: true })
    if (!['admin', 'viewer'].includes(data.role)) throw new Error('invalid role')
    sessionStorage.setItem('yuetu-token', token.value)
    role.value = data.role
    token.value = ''
  } catch (e) {
    error.value = e.response?.status === 401 || e.message === 'invalid role' ? '访问码无效' : '连接失败，请检查本机后端服务'
  } finally { loading.value = false }
}
onMounted(() => { window.addEventListener('yuetu-logout', logout); login() })
onBeforeUnmount(() => window.removeEventListener('yuetu-logout', logout))
</script>

<style scoped>
.gate { min-height:100%; display:grid; place-items:center; padding:20px; background:radial-gradient(ellipse at 70% 10%, #1c5364, #0a1f36 72%); }
.gate form { width:min(100%,420px); background:white; border-radius:18px; padding:36px; }
.gate span { color:#086d71; font-weight:700; letter-spacing:2px; font-size:13px; }
.gate p { font-size:14px; line-height:1.75; color:#52657b; }
.gate button { width:100%; margin:12px 0; height:40px; }
.gate small { color:#ac2b39; }
.session { display:flex; padding:9px 26px; background:#102e43; color:#cbebf2; font-size:13px; justify-content:space-between; }
.session button { border:0; background:transparent; color:white; cursor:pointer; }
.observer { max-width:1200px; margin:24px auto; padding:20px; background:white; border-radius:18px; }
</style>
