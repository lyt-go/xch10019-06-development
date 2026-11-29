<template>
  <section class="page" data-module="data_analysis">
    <header class="page-head">
      <div>
        <h2>数据分析受理</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn" data-testid="export" type="button" @click="exportRows">导出分析清单</button>
      </div>
    </header>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">分析记录总数</span>
        <strong class="stat-value">{{ total }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">预检查存查</span>
        <strong class="stat-value">{{ countKind('预检查') }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">正式分析</span>
        <strong class="stat-value">{{ countKind('正式分析') }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">正式结论已签发</span>
        <strong class="stat-value">{{ countByStatus('正式结论已签发') }}</strong>
      </article>
    </div>

    <form class="filter-bar" @submit.prevent="reload">
      <label class="filter-item">
        <span>受理类别</span>
        <input v-model="filters['受理类别']" data-testid="filter-受理类别" placeholder="预检查 / 正式分析" />
      </label>
      <label class="filter-item">
        <span>来源送检单号</span>
        <input v-model="filters['来源送检单号']" data-testid="filter-来源送检单号" placeholder="按送检单号检索" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>操作</th>
        </tr>
      </thead>
      <tbody>
        <template v-for="row in rows" :key="String(row.id)">
          <tr :data-testid="`row-${row.id}`" :data-status="String(row.status)">
            <td v-for="column in meta.fields" :key="column">
              <span v-if="column === '受理类别'" :class="['kind-pill', kindClass(row)]">{{ row[column] }}</span>
              <template v-else>{{ displayValue(row, column) }}</template>
            </td>
            <td><span class="status-pill">{{ row.status }}</span></td>
            <td class="row-actions">
              <button class="link" type="button" :data-testid="`detail-${row.id}`" @click="toggleDetail(row.id)">
                {{ expandedId === row.id ? '收起详情' : '分析详情' }}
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
            </td>
          </tr>
          <tr v-if="expandedId === row.id" class="detail-row">
            <td :colspan="meta.fields.length + 2">
              <dl v-if="basis(row)" class="detail-grid">
                <dt>当前依据的温度记录</dt>
                <dd>
                  <p>
                    样本类型 {{ basis(row)?.['样本类型'] }} ｜ {{ basis(row)?.['温度范围'] }} ｜
                    阈值 {{ basis(row)?.['阈值时长（分钟）'] }} 分钟 ｜
                    累计偏离 {{ basis(row)?.['累计偏离时长（分钟）'] }} 分钟 ｜
                    结论 <strong>{{ basis(row)?.['温度结论'] }}</strong>
                  </p>
                  <ul class="interval-list">
                    <li v-for="(interval, index) in basisIntervals(row)" :key="index">
                      {{ interval['开始时间'] }}-{{ interval['结束时间'] }}（{{ interval['时长（分钟）'] }} 分钟）
                      <ul>
                        <li v-for="source in interval['来源记录']" :key="source">来源：{{ source }}</li>
                      </ul>
                    </li>
                  </ul>
                </dd>
                <dt>续办资格</dt>
                <dd>{{ row['续办资格说明'] }}</dd>
                <dt v-if="row['受理类别'] === '预检查'">预检查提示</dt>
                <dd v-if="row['受理类别'] === '预检查'" class="warn-text">预检查读数单独保存，不得充作正式分析结论；正式分析须从样本送检单办理正式受理。</dd>
              </dl>
              <p v-else class="form-hint">该分析记录未关联样本送检单，无温度保管依据。</p>
            </td>
          </tr>
        </template>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">暂无分析记录，分析记录通过样本送检单的预检查或正式受理建立</td>
        </tr>
      </tbody>
    </table></div>

    <footer class="page-foot">
      <span>共 {{ total }} 条分析记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import {
  downloadEntries,
  listEntries,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const meta = moduleMeta('data_analysis')
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const expandedId = ref<number | null>(null)

type MergedInterval = {
  开始时间: string
  结束时间: string
  '时长（分钟）': number
  来源记录: string[]
}
type TemperatureBasis = {
  样本类型?: string
  温度范围?: string
  '阈值时长（分钟）'?: number
  '累计偏离时长（分钟）'?: number
  温度结论?: string
  合并后温度区间?: MergedInterval[]
}

function displayValue(row: EntryRow, column: string): string {
  const value = row[column]
  return value === null || value === undefined || value === '' ? '—' : String(value)
}
function basis(row: EntryRow): TemperatureBasis | undefined {
  return row['温度依据'] as TemperatureBasis | undefined
}
function basisIntervals(row: EntryRow): MergedInterval[] {
  return basis(row)?.['合并后温度区间'] ?? []
}
function countKind(kind: string): number {
  return rows.value.filter((row) => row['受理类别'] === kind).length
}
function countByStatus(status: string): number {
  return rows.value.filter((row) => row.status === status).length
}
function kindClass(row: EntryRow): string {
  return row['受理类别'] === '预检查' ? 'kind-precheck' : row['受理类别'] === '正式分析' ? 'kind-formal' : 'kind-common'
}

function availableActions(row: EntryRow): string[] {
  const actions: string[] = []
  const kind = String(row['受理类别'] ?? '')
  const status = String(row.status)
  if (kind === '预检查') {
    // 预检查记录只能存查读数，永远不能签发正式结论。
    if (status !== '预检查已存') actions.push('预检查读数存查')
    return actions
  }
  // 正式分析与未关联送检单的通用分析保留常规动作；
  // 正式分析在签发时由后端回查送检单，适用性复核不通过会被拦截。
  if (status !== '正式结论已签发') {
    actions.push('开始分析', '提交报告', '申请复核', '签发正式结论')
  }
  return actions
}

function toggleDetail(id: number) {
  expandedId.value = expandedId.value === id ? null : id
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
