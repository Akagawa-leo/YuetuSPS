<template>
  <section class="panel">
    <div class="line top">
      <div>
        <small>YUETU SPS　/　{{ data?.taskCode || '待机' }}</small>
        <h2>{{ current ? data.taskName : '巡线机器人监测' }}</h2>
      </div>
      <el-tag :type="online ? 'success' : 'info'">{{ online ? 'Unity 正在读取' : 'Unity 未连接' }}</el-tag>
    </div>
    <el-alert v-if="failed" title="暂时无法连接巡检服务，以下为最近一次读数" type="warning" :closable="false" />
    <p v-if="!current" class="hint">{{ data ? '请在管理端启动巡视任务。' : '正在读取运行状态…' }}</p>
    <template v-else>
      <div class="metrics">
        <div><small>运行状态</small><b>{{ !data.running ? '已停止' : data.direction === 'backward' ? '后退' : '前进' }}</b></div>
        <div><small>当前位置</small><b>{{ data.position.toFixed(2) }} m</b></div>
        <div><small>速度</small><b>{{ data.speed ?? '—' }} m/s</b></div>
        <div><small>障碍物</small><b>{{ ({unknown:'暂无数据',person:'人员靠近',clear:'未检出'})[data.obstacle] || data.obstacle }}</b></div>
      </div>
      <div class="line readings">
        <strong>环境监测</strong>
        <span v-for="r in data.environment" :key="r.type" :class="{warn:r.status === '异常'}">{{ r.name }}　{{ r.value }}</span>
        <span v-if="!data.environment.length">等待传感器上报</span>
      </div>
      <div v-if="taskId" class="unity">
        <div class="line top">
          <strong>Unity 隧道联动</strong>
          <el-button type="primary" :disabled="failed" @click="download">导出 Unity 配置</el-button>
        </div>
        <p>在原有 Unity 场景运行后导入 JSON，即可轮询本次任务的状态。裂缝和渗水贴图随配置导入，线缆与照明故障显示为文字。</p>
      </div>
      <template v-if="taskId">
        <div class="line presets">
          <strong>故障位置</strong>
          <el-input-number v-model="distance" :precision="1" :min="0" :max="data.length" aria-label="距起点米数" /> 米
          <el-button text type="primary" @click="distance = data.position">取当前位置</el-button>
        </div>
        <div class="choices">
          <el-button v-for="(label, type) in types" :key="type" :disabled="busy || failed" @click="trigger(type)">{{ label }}</el-button>
        </div>
      </template>
      <div class="list">
        <div class="line" v-for="f in data.faults" :key="f.id">
          <span>{{ f.name }}</span><span>{{ f.distance }} m</span>
          <small>{{ f.simulated ? '模拟故障' : (f.confirmed ? '已确认' : '待复核') }}</small>
          <el-button v-if="taskId && f.simulated" type="primary" link @click="clearFault(f.id)">复位</el-button>
        </div>
        <p v-if="!data.faults.length" class="hint">本次任务暂无故障</p>
      </div>
    </template>
  </section>
</template>

<script setup>
import { computed, ref, onMounted, onBeforeUnmount } from 'vue'
import { ElMessage } from 'element-plus'
import http, { assertSuccess } from '../api/http'

const props = defineProps({ taskId:Number })
const emit = defineEmits(['changed','snapshot'])
const types = { cable:'线缆脱落', crack:'墙壁裂痕', water:'渗水', light:'照明失效' }
const data = ref(null), distance = ref(12)
const failed = ref(false), busy = ref(false)
const current = computed(() => data.value?.active && (!props.taskId || data.value.taskId === props.taskId))
const online = computed(() => current.value && !failed.value && data.value.unityMode === 'polling')
let timer, disposed = false, seq = 0
async function read() {
  const ticket = ++seq
  clearTimeout(timer)
  try {
    const value = await http.get('/agv/simulation/state',{ silent:true, timeout:3500 })
    if (ticket !== seq || disposed) return
    failed.value = false
    if (value.taskId !== data.value?.taskId) distance.value = Math.min(value.length,12)
    data.value = value
    emit('snapshot', current.value ? value : null)
  } catch {
    if (ticket === seq) failed.value = true
  } finally {
    if (!disposed && ticket === seq) timer = setTimeout(read,failed.value ? 3000 : 1000)
  }
}
async function download() {
  try {
    const config = assertSuccess(await http.post(`/agv/simulation/unity/${props.taskId}`))
    const file = new Blob([JSON.stringify(config, null, 2)], { type: 'application/json;charset=utf-8' })
    const link = document.createElement('a')
    link.href = URL.createObjectURL(file)
    link.download = `${config.name}.json`
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 1000)
  } catch (e) { ElMessage.error(e.message) }
}
async function trigger(type) {
  busy.value = true
  try {
    assertSuccess(await http.post('/agv/simulation/faults',{taskId:props.taskId, type, distance:distance.value}))
    await read()
    emit('changed')
  } catch(e) { ElMessage.error(e.message) } finally { busy.value = false }
}
async function clearFault(id) {
  try {
    assertSuccess(await http.delete(`/agv/simulation/faults/${id}`))
    await read()
    emit('changed')
  } catch(e) { ElMessage.error(e.message) }
}
onMounted(read)
onBeforeUnmount(() => { disposed = true; clearTimeout(timer) })
</script>

<style scoped>
.line { display:flex; gap:12px; flex-wrap:wrap; align-items:center; }
.top { justify-content:space-between; }
h2 { font-size:21px; margin:5px 0 0; }
small,.hint { font-size:13px; color:#557089; }
.metrics,.choices { display:grid; gap:10px; grid-template-columns:repeat(4,minmax(0,1fr)); margin-top:16px; }
.metrics { background:#123851; border-radius:12px; color:white; padding:18px; }
.metrics small { display:block; color:#abcad6; margin-bottom:9px; }
.metrics b { font-size:19px; font-variant-numeric:tabular-nums; }
.readings,.presets { padding-top:17px; font-size:14px; }
.readings span { color:#196e70; }
.readings .warn { color:#c4382c; }
.unity { margin-top:18px; padding:13px 17px; background:#eef6fa; border:1px solid #d1e6ee; border-radius:10px; }
.unity p { line-height:1.7; font-size:14px; color:#456374; margin:6px 0 0; }
.choices button { margin:0; }
.list { margin-top:16px; max-height:200px; overflow:auto; }
.list div { padding:10px 3px; border-top:1px solid #e5ebef; font-size:14px; }
.list span:first-child { min-width:105px; }
.list small { margin-left:auto; }
@media (max-width:700px) { .metrics,.choices { grid-template-columns:repeat(2,minmax(0,1fr)); } }
</style>
