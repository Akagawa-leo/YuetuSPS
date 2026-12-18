<template>
  <div class="init-page">
    <div class="init-card page-card">
      <div class="brand">
        <div class="logo"><el-icon><Van /></el-icon></div>
        <div>
          <h1>隧道巡线机器人 · 系统自检</h1>
          <p>系统自检通过后方可进入任务管理与实时巡检页面</p>
        </div>
      </div>

      <div class="mock-row">
        <span><span class="status-dot" :class="mockMode ? 'warning' : 'success'"></span>{{ mockMode ? '模拟自检 · 无需连接设备' : '设备自检 · 车辆控制模式由后端配置' }}</span>
        <el-switch v-model="mockMode" active-text="模拟自检" inactive-text="设备自检" :loading="mockLoading" @change="changeMock" />
      </div>

      <el-timeline class="check-list">
        <el-timeline-item v-for="item in checks" :key="item.key" :type="item.type" :hollow="item.loading" :timestamp="item.time || ''">
          <div class="check-item">
            <div>
              <strong>{{ item.label }}</strong>
              <p>{{ item.message }}</p>
            </div>
            <el-icon v-if="item.loading" class="is-loading"><Loading /></el-icon>
            <el-icon v-else-if="item.passed" color="#16a34a"><CircleCheckFilled /></el-icon>
            <el-icon v-else color="#e5484d"><CircleCloseFilled /></el-icon>
          </div>
        </el-timeline-item>
      </el-timeline>

      <div class="init-actions">
        <el-button :icon="Setting" @click="router.push('/settings')">系统设置</el-button>
        <el-button :icon="Refresh" :loading="checking" @click="runCheck">重新检测</el-button>
        <el-button type="primary" size="large" :disabled="!allPassed" @click="router.push('/tasks')">进入系统</el-button>
      </div>

      <el-alert v-if="!allPassed && checked" type="warning" show-icon :closable="false" title="存在未通过的检查项，可先进入系统设置确认 IP、端口、数据库和摄像头配置。" />
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Refresh, Setting } from '@element-plus/icons-vue'
import { systemApi, unwrap } from '../api/agv'

const router = useRouter()
const checking = ref(false)
const checked = ref(false)
const mockMode = ref(true)
const mockLoading = ref(false)
const checks = ref([
  { key: 'fs', label: '文件系统完整性', passed: false, loading: false, message: '等待检查', type: 'info' },
  { key: 'db', label: '数据库连接', passed: false, loading: false, message: '等待检查', type: 'info' },
  { key: 'agv', label: '车辆通信 / 控制接口', passed: false, loading: false, message: '等待检查', type: 'info' },
  { key: 'cam', label: '摄像头通道 / 视频服务', passed: false, loading: false, message: '等待检查', type: 'info' }
])
const allPassed = computed(() => checks.value.every(i => i.passed))

onMounted(async () => {
  await loadMockMode()
  runCheck()
})

async function loadMockMode() {
  try {
    mockMode.value = !!unwrap(await systemApi.getMockMode(), '读取演示模式失败')
  } catch (_) {}
}
async function changeMock(value) {
  mockLoading.value = true
  try {
    unwrap(await systemApi.setMockMode(value), '切换模式失败')
    ElMessage.success(value ? '已切换为模拟自检' : '已切换为设备自检')
    runCheck()
  } catch (e) { ElMessage.error(e.message) }
  finally { mockLoading.value = false }
}
function setItem(key, patch) {
  const item = checks.value.find(i => i.key === key)
  if (item) Object.assign(item, patch, { time: new Date().toLocaleTimeString() })
}
async function checkOne(key, apiCall) {
  setItem(key, { loading: true, message: '正在检测...', type: 'primary' })
  try {
    const result = await apiCall()
    const data = unwrap(result)
    const message = data?.message || data?.msg || result.msg || '检查通过'
    setItem(key, { loading: false, passed: true, message, type: 'success' })
  } catch (e) {
    setItem(key, { loading: false, passed: false, message: e.message, type: 'danger' })
  }
}
async function runCheck() {
  checking.value = true
  checked.value = false
  checks.value.forEach(i => Object.assign(i, { passed: false, loading: false, message: '等待检查', type: 'info' }))
  await checkOne('fs', systemApi.checkFs)
  await checkOne('db', systemApi.checkDb)
  await checkOne('agv', systemApi.checkAgv)
  await checkOne('cam', systemApi.checkCam)
  checked.value = true
  checking.value = false
  if (allPassed.value) ElMessage.success('系统自检全部通过，可以进入系统')
}
</script>

<style scoped>
.init-page { min-height: 100%; display: grid; place-items: center; padding: 24px; }
.init-card { width: min(560px, 96vw); padding: 28px; }
.brand { display: flex; gap: 16px; align-items: center; margin-bottom: 22px; }
.logo { width: 64px; height: 64px; border-radius: 20px; display: grid; place-items: center; background: linear-gradient(135deg, #0f4c81, #38bdf8); color: #fff; font-size: 32px; box-shadow: 0 12px 24px rgba(15,76,129,.2); }
h1 { margin: 0 0 6px; font-size: 25px; }
p { margin: 0; color: var(--agv-muted); }
.mock-row { display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 12px 14px; border-radius: 14px; background: #f8fafc; border: 1px solid var(--agv-border); margin-bottom: 18px; }
.check-list { padding-left: 4px; }
.check-item { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
.check-item p { margin-top: 4px; font-size: 13px; }
.init-actions { display: flex; justify-content: center; gap: 12px; margin: 22px 0 14px; flex-wrap: wrap; }
</style>
