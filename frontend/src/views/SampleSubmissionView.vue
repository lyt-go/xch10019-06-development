<template>
  <section class="page" data-module="sample_submission">
    <header class="page-head">
      <div>
        <h2>样本送检</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">送检单总数</span>
        <strong class="stat-value">{{ total }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">待收件</span>
        <strong class="stat-value">{{ countByStatus('待收件') }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">超限复核中</span>
        <strong class="stat-value">{{ countByStatus('超限复核中') }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">已正式受理</span>
        <strong class="stat-value">{{ countByStatus('已正式受理') }}</strong>
      </article>
    </div>

    <form class="filter-bar" @submit.prevent="reload">
      <label class="filter-item">
        <span>送检单号</span>
        <input v-model="filters['送检单号']" data-testid="filter-送检单号" placeholder="按送检单号检索" />
      </label>
      <label class="filter-item">
        <span>样本编号</span>
        <input v-model="filters['样本编号']" data-testid="filter-样本编号" placeholder="按样本编号检索" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>受理资格</th>
          <th>操作</th>
        </tr>
      </thead>
      <tbody>
        <template v-for="row in rows" :key="String(row.id)">
          <tr :data-testid="`row-${row.id}`" :data-status="String(row.status)">
            <td v-for="column in meta.fields" :key="column">{{ displayValue(row, column) }}</td>
            <td>
              <span :class="['status-pill', abnormal(row) ? 'status-bad' : '']">{{ row.status }}</span>
            </td>
            <td class="eligibility-cell">
              <p>预检查：{{ row['可开预检查'] ? '可发起' : '不可' }}</p>
              <p>正式受理：{{ row['可正式受理'] ? `可（来源单 ${row['正式受理来源单']}）` : row['正式受理限制原因'] }}</p>
            </td>
            <td class="row-actions">
              <button class="link" type="button" :data-testid="`detail-${row.id}`" @click="toggleDetail(row.id)">
                {{ expandedId === row.id ? '收起详情' : '核验详情' }}
              </button>
              <button
                v-for="action in availableActions(row)"
                :key="action"
                class="link"
                type="button"
                :data-testid="`action-${row.id}-${action}`"
                @click="runAction(action, row)"
              >
                {{ action }}
              </button>
              <button
                v-if="canSupplement(row)"
                class="link"
                type="button"
                :data-testid="`supplement-${row.id}`"
                @click="openSupplement(row)"
              >
                补报超限温度
              </button>
            </td>
          </tr>
          <tr v-if="expandedId === row.id" class="detail-row">
            <td :colspan="meta.fields.length + 3">
              <dl class="detail-grid">
                <dt>可核验温度记录</dt>
                <dd>{{ row['可核验温度记录'] ? '有' : '无（仅保存条件文字或未登记，无可核验温度记录）' }}</dd>
                <dt>温度范围 / 阈值</dt>
                <dd>{{ row['温度范围'] }} ｜ 阈值 {{ row['阈值时长（分钟）'] }} 分钟</dd>
                <dt>合并后区间（相交已合并）</dt>
                <dd>
                  <ul v-if="mergedIntervals(row).length" class="interval-list">
                    <li v-for="(interval, index) in mergedIntervals(row)" :key="index">
                      {{ interval['开始时间'] }}-{{ interval['结束时间'] }}（{{ interval['时长（分钟）'] }} 分钟）
                      <ul>
                        <li v-for="source in interval['来源记录']" :key="source">来源：{{ source }}</li>
                      </ul>
                    </li>
                  </ul>
                  <span v-else>无温度区间</span>
                </dd>
                <dt>重复提交区间（只算一次）</dt>
                <dd>
                  <ul v-if="duplicateIntervals(row).length" class="interval-list">
                    <li v-for="(item, index) in duplicateIntervals(row)" :key="index">
                      {{ item['开始时间'] }}-{{ item['结束时间'] }}（{{ item['运输区间'] }}）
                    </li>
                  </ul>
                  <span v-else>无</span>
                </dd>
                <dt>关联分析记录</dt>
                <dd>
                  <span v-for="link in linkedAnalyses(row)" :key="link['分析记录ID']" class="linked-tag">
                    #{{ link['分析记录ID'] }} {{ link['受理类别'] }}（{{ link['状态'] }}）
                  </span>
                  <span v-if="!linkedAnalyses(row).length">尚未建立分析记录</span>
                </dd>
                <dt>核验历史</dt>
                <dd>
                  <ul class="interval-list">
                    <li v-for="(history, index) in histories(row)" :key="index">
                      {{ history['环节'] }}：{{ history['说明'] }}
                    </li>
                  </ul>
                </dd>
              </dl>
            </td>
          </tr>
        </template>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 3" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal modal-wide" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label class="create-field"><span>送检单号 *</span><input v-model="form['送检单号']" data-testid="create-送检单号" required /></label>
        <label class="create-field"><span>样本编号 *</span><input v-model="form['样本编号']" data-testid="create-样本编号" required /></label>
        <label class="create-field">
          <span>样本类型 *</span>
          <select v-model="form['样本类型']" data-testid="create-样本类型" required>
            <option value="" disabled>请选择样本类型</option>
            <option v-for="name in sampleTypes" :key="name" :value="name">{{ name }}</option>
          </select>
        </label>
        <label class="create-field"><span>采集人</span><input v-model="form['采集人']" data-testid="create-采集人" /></label>
        <label class="create-field"><span>送检日期</span><input v-model="form['送检日期']" data-testid="create-送检日期" type="date" /></label>
        <label class="create-field">
          <span>阈值时长（分钟）*</span>
          <input v-model.number="form['阈值时长（分钟）']" data-testid="create-阈值" type="number" min="1" required />
        </label>

        <div class="segment-editor">
          <div class="segment-head">
            <span>运输温度偏离区间（相交区间会自动合并，重复提交只算一次）</span>
            <button class="btn" type="button" data-testid="add-segment" @click="addSegment">添加区间</button>
          </div>
          <div v-for="(segment, index) in form['温度记录']" :key="index" class="segment-row">
            <input v-model="segment['开始时间']" type="time" title="开始时间" :data-testid="`segment-start-${index}`" />
            <input v-model="segment['结束时间']" type="time" title="结束时间" :data-testid="`segment-end-${index}`" />
            <input v-model="segment['运输区间']" placeholder="运输区间名称" :data-testid="`segment-route-${index}`" />
            <input v-model="segment['记录来源']" placeholder="记录来源" :data-testid="`segment-source-${index}`" />
            <button class="btn ghost" type="button" @click="removeSegment(index)">删除</button>
          </div>
          <p v-if="!form['温度记录'].length" class="form-hint">不填温度区间时，送检单将标明“无可核验温度记录”，仍可登记和查阅。</p>
        </div>

        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="supplementTarget" class="modal-backdrop" data-testid="supplement-modal">
      <form class="modal" @submit.prevent="submitSupplement">
        <h3>补报超限温度（送检单 {{ supplementTarget['送检单号'] }}）</h3>
        <p class="form-hint">仅分析员已收件、尚未确认期间可补报一次；补报后系统重新合并区间并核验。</p>
        <label class="create-field"><span>开始时间</span><input v-model="supplementForm['开始时间']" type="time" required data-testid="supplement-start" /></label>
        <label class="create-field"><span>结束时间</span><input v-model="supplementForm['结束时间']" type="time" required data-testid="supplement-end" /></label>
        <label class="create-field"><span>运输区间</span><input v-model="supplementForm['运输区间']" data-testid="supplement-route" /></label>
        <label class="create-field"><span>记录来源</span><input v-model="supplementForm['记录来源']" data-testid="supplement-source" /></label>
        <div class="page-actions">
          <button class="btn" type="button" @click="supplementTarget = null">取消</button>
          <button class="btn primary" data-testid="submit-supplement" type="submit" :disabled="creating">确认补报</button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  moduleMeta,
  runAction as applyAction,
  supplementTemperature,
} from '@/api/backend-service'
import type { EntryRow, TemperatureSegment } from '@/data/types'

const meta = moduleMeta('sample_submission')
const sampleTypes = ['血液样本', '组织样本', 'DNA提取物', '唾液拭子', '粪便样本']

const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const showCreate = ref(false)
const creating = ref(false)
const expandedId = ref<number | null>(null)
const supplementTarget = ref<EntryRow | null>(null)

type SubmissionForm = {
  送检单号: string
  样本编号: string
  样本类型: string
  采集人: string
  送检日期: string
  '阈值时长（分钟）': number | null
  温度记录: TemperatureSegment[]
}
const emptyForm = (): SubmissionForm => ({
  送检单号: '',
  样本编号: '',
  样本类型: '',
  采集人: '',
  送检日期: '',
  '阈值时长（分钟）': null,
  温度记录: [],
})
const form = ref<SubmissionForm>(emptyForm())
const supplementForm = ref<TemperatureSegment>({ 开始时间: '', 结束时间: '', 运输区间: '补报段', 记录来源: '采集人补报' })

function displayValue(row: EntryRow, column: string): string {
  const value = row[column]
  return value === null || value === undefined || value === '' ? '—' : String(value)
}
function abnormal(row: EntryRow): boolean {
  return Boolean(row.abnormal) || row['温度结论'] === '超限'
}
type MergedInterval = {
  开始时间: string
  结束时间: string
  '时长（分钟）': number
  来源记录: string[]
}
type DuplicateInterval = {
  开始时间: string
  结束时间: string
  运输区间: string
  记录来源: string
}
type LinkedAnalysis = {
  分析记录ID: number
  受理类别: string
  状态: string
  分析人: string
}
type HistoryEntry = {
  环节: string
  说明: string
}

function mergedIntervals(row: EntryRow): MergedInterval[] {
  return (row['合并后温度区间'] as MergedInterval[] | undefined) ?? []
}
function duplicateIntervals(row: EntryRow): DuplicateInterval[] {
  return (row['重复提交区间'] as DuplicateInterval[] | undefined) ?? []
}
function linkedAnalyses(row: EntryRow): LinkedAnalysis[] {
  return (row['关联分析记录'] as LinkedAnalysis[] | undefined) ?? []
}
function histories(row: EntryRow): HistoryEntry[] {
  return (row['核验历史'] as HistoryEntry[] | undefined) ?? []
}
function countByStatus(status: string): number {
  return rows.value.filter((row) => row.status === status).length
}

// 仅展示当前状态与资格允许的动作，避免分析员对不合格样本误操作。
function availableActions(row: EntryRow): string[] {
  const actions: string[] = []
  const status = String(row.status)
  if (status === '待收件') actions.push('分析员收件')
  if (row['可开预检查'] && !row['预检查记录']) actions.push('发起预检查')
  if (status === '已收件' && row['温度结论'] === '超限') actions.push('发起超限复核')
  if (status === '超限复核中') actions.push('适用性复核通过', '适用性复核不通过')
  if (row['可正式受理'] && !row['正式分析记录']) actions.push('正式受理')
  return actions
}
function canSupplement(row: EntryRow): boolean {
  return String(row.status) === '已收件'
}

function addSegment() {
  form.value.温度记录.push({ 开始时间: '', 结束时间: '', 运输区间: '', 记录来源: '采集人随单' })
}
function removeSegment(index: number) {
  form.value.温度记录.splice(index, 1)
}
function openCreate() {
  form.value = emptyForm()
  errorMessage.value = ''
  showCreate.value = true
}
function toggleDetail(id: number) {
  expandedId.value = expandedId.value === id ? null : id
}
function openSupplement(row: EntryRow) {
  supplementTarget.value = row
  supplementForm.value = { 开始时间: '', 结束时间: '', 运输区间: '补报段', 记录来源: '采集人补报' }
  errorMessage.value = ''
}
function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const segments = form.value.温度记录
      .filter((segment) => segment.开始时间 && segment.结束时间)
      .map((segment) => ({ ...segment }))
    const result = await createEntry(meta.key, {
      送检单号: form.value.送检单号,
      样本编号: form.value.样本编号,
      样本类型: form.value.样本类型,
      采集人: form.value.采集人,
      送检日期: form.value.送检日期,
      '阈值时长（分钟）': String(form.value['阈值时长（分钟）'] ?? ''),
      温度记录: segments,
    })
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function submitSupplement() {
  if (!supplementTarget.value) return
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await supplementTemperature(Number(supplementTarget.value.id), [{ ...supplementForm.value }])
    if (!result.ok) throw new Error(result.message)
    supplementTarget.value = null
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '补报失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>
