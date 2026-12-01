<template>
  <section class="closure-panel" data-testid="closure-panel">
    <div class="cl-head">
      <div class="cl-head-text">
        <h3>闭水记录查找 · 凭证据号办理工序验收</h3>
        <p class="cl-hint">
          按<b>实际区段</b>（如 <code>S4</code>，精确匹配，<code>S4≠S40</code>）与<b>闭水轮次</b>
          （如 <code>2</code> / <code>第二轮</code>）查找可核销的闭水记录；监理携带闭水证据号（如 <code>T22</code>）
          去办工序验收。施工员更正会生成同区同轮的接续版本，旧号可回查版本链，但已失效记录不作为验收依据。
        </p>
      </div>
      <button class="btn primary" data-testid="closure-create" type="button" @click="openRegister">
        登记闭水结果
      </button>
    </div>

    <form class="filter-bar cl-search" @submit.prevent="onSearch">
      <label class="filter-item">
        <span>区段（实际编码，精确）</span>
        <input v-model="query.section" data-testid="closure-section" placeholder="如 S4" />
      </label>
      <label class="filter-item">
        <span>闭水轮次</span>
        <input v-model="query.round" data-testid="closure-round" placeholder="如 2 或 第二轮" />
      </label>
      <label class="filter-item">
        <span>闭水证据号（可空，旧号回查）</span>
        <input v-model="query.evidence" data-testid="closure-evidence" placeholder="如 T22" />
      </label>
      <label class="cl-check">
        <input v-model="query.includeInvalid" type="checkbox" data-testid="closure-include-invalid" />
        <span>含已失效版本</span>
      </label>
      <button class="btn primary" data-testid="closure-search" type="submit" :disabled="loading">
        {{ loading ? '查找中…' : '按区段+轮次查找' }}
      </button>
      <button class="btn ghost" data-testid="closure-reset" type="button" @click="resetQuery">重置</button>
    </form>

    <p v-if="message" class="cl-message" :class="message.kind" data-testid="closure-message">{{ message.text }}</p>

    <!-- 原选中窗口：更正发生后保持不丢，提交时由后端沿证据链解析有效接续结果 -->
    <div v-if="selected" class="cl-selected" data-testid="closure-selected">
      <div class="cl-selected-title">
        <span class="cl-selected-label">原选中窗口（保持中，不因更正/重新查找而清空）</span>
        <span
          class="cl-tag"
          :class="selectedChain?.核销 ? 'tag-done' : selectedChain ? 'tag-ok' : 'tag-muted'"
          data-testid="closure-selected-state"
        >
          <template v-if="selectedChain?.核销">该轮已核销（台账 #{{ selectedChain.核销.id }}）</template>
          <template v-else-if="selectedChain">
            当前有效：记录 #{{ selectedChain.id }} v{{ selectedChain.版本 }} · {{ selectedChain.结论 }}
          </template>
          <template v-else>当前结果中未见该证据链（可含已失效版本查询）</template>
        </span>
      </div>
      <dl class="cl-grid">
        <div><dt>区段 / 轮次</dt><dd>{{ selected.section }} · {{ selected.roundLabel }}</dd></div>
        <div>
          <dt>原选证据</dt>
          <dd>{{ selected.evidenceNo }}（选中记录 #{{ selected.closureId }}，v{{ selected.versionAtSelect }}，{{ selected.conclusionAtSelect }}）</dd>
        </div>
        <div>
          <dt>工序验收申请</dt>
          <dd>{{ selected.applicationId ? `#${selected.applicationId}${selected.applicationNo ? ` / ${selected.applicationNo}` : ''}` : '尚未建单' }}</dd>
        </div>
      </dl>
      <p v-if="selectedSuccessor && selectedSuccessor.结论 === '合格'" class="cl-banner warn" data-testid="closure-successor">
        原选记录 #{{ selected.closureId }} 已被更正取代（失效）；同区同轮的有效接续结果为
        #{{ selectedSuccessor.id }}（{{ selectedSuccessor.记录类型 }} v{{ selectedSuccessor.版本 }}，结论「{{ selectedSuccessor.结论 }}」）。
        在此窗口提交验收将直接采用该有效更正；已失效的 {{ selected.evidenceNo }} 不会作为依据。
      </p>
      <p
        v-else-if="(selectedSuccessor && selectedSuccessor.结论 !== '合格') || (selectedChain && selectedChain.结论 !== '合格')"
        class="cl-banner bad"
        data-testid="closure-failed"
      >
        <template v-if="selectedSuccessor">
          原选记录 #{{ selected.closureId }} 已被更正取代，而接续结果 #{{ selectedSuccessor.id }}
          （{{ selectedSuccessor.记录类型 }} v{{ selectedSuccessor.版本 }}）结论为「{{ selectedSuccessor.结论 }}」，不能核销；
          请施工员登记补测，补测合格后凭新的闭水证据号再让监理确认一次。
        </template>
        <template v-else>
          证据号 {{ selected.evidenceNo }} 当前有效结果为「{{ selectedChain?.结论 }}」，不能核销；
          请施工员登记补测，补测合格后凭新证据号再让监理确认。
        </template>
      </p>
      <p v-else class="cl-banner info" data-testid="closure-ready">
        原选记录即为当前有效合格结果，可直接凭证据号办理验收。
      </p>
      <div class="page-actions">
        <button v-if="!selected.applicationId" class="btn" data-testid="closure-create-app" type="button" @click="createApplication">
          补建工序验收申请
        </button>
        <button class="btn primary" data-testid="closure-accept" type="button" :disabled="accepting" @click="submitAccept">
          {{ accepting ? '办理中…' : '凭原选中窗口提交验收确认' }}
        </button>
        <button class="btn ghost" data-testid="closure-clear-selected" type="button" @click="clearSelected">清除选中</button>
      </div>
      <p
        v-if="acceptResult"
        class="cl-message"
        :class="acceptResult.ok ? (acceptResult.duplicate ? 'info' : 'success') : 'error'"
        data-testid="closure-accept-result"
      >
        {{ acceptResult.message }}
      </p>
    </div>

    <div class="table-scroll">
      <table class="data-table cl-table">
        <thead>
          <tr>
            <th>区段</th>
            <th>闭水轮次</th>
            <th>证据号</th>
            <th>结论</th>
            <th>类型/版本</th>
            <th>记录状态</th>
            <th>核销状态</th>
            <th>版本链</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="chain in chains"
            :key="chain.chain_key"
            :data-testid="`closure-row-${chain.id}`"
            :data-section="chain.区段"
            :data-round="chain.轮次"
            :data-evidence="chain.证据号"
          >
            <td>{{ chain.区段 }}</td>
            <td>{{ chain.轮次名称 }}</td>
            <td><strong>{{ chain.证据号 }}</strong></td>
            <td><span class="cl-tag" :class="chain.结论 === '合格' ? 'tag-ok' : 'tag-bad'">{{ chain.结论 }}</span></td>
            <td>{{ chain.记录类型 }} v{{ chain.版本 }}</td>
            <td><span class="cl-tag" :class="chain.状态 === '有效' ? 'tag-ok' : 'tag-muted'">{{ chain.状态 }}</span></td>
            <td>
              <span v-if="chain.核销" class="cl-tag tag-done">
                已核销 #{{ chain.核销.id }}<br />验收单 #{{ chain.核销.inspection_id }}
              </span>
              <span v-else class="cl-tag tag-muted">未核销</span>
            </td>
            <td>
              <button class="link" type="button" :data-testid="`chain-toggle-${chain.id}`" @click="toggleChain(chain.chain_key)">
                {{ expandedChains.has(chain.chain_key) ? '收起版本链' : `版本链(${chain.版本链.length})` }}
              </button>
              <div v-if="expandedChains.has(chain.chain_key)" class="cl-versions">
                <div
                  v-for="v in chain.版本链"
                  :key="v.id"
                  class="cl-version"
                  :class="{ stale: v.状态 === '已失效' }"
                  :data-testid="`chain-version-${v.id}`"
                >
                  #{{ v.id }} · v{{ v.版本 }} · {{ v.记录类型 }} · {{ v.结论 }} · {{ v.状态 }}<span v-if="v.接续"> → 接续 #{{ v.接续 }}</span>
                </div>
              </div>
            </td>
            <td class="row-actions">
              <button class="link" type="button" :data-testid="`select-chain-${chain.id}`" @click="selectChain(chain)">
                选用并建申请
              </button>
              <button class="link" type="button" :data-testid="`correct-${chain.id}`" @click="openCorrect(chain)">更正</button>
              <button class="link" type="button" :data-testid="`retest-${chain.id}`" @click="openRetest(chain)">补测</button>
            </td>
          </tr>
          <tr v-if="!chains.length">
            <td colspan="9" class="empty-state">
              没有符合「实际区段 + 闭水轮次」的闭水记录，可先登记闭水结果。
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="cl-ledger" data-testid="writeoff-panel">
      <div class="cl-ledger-head">
        <h4>闭水核销台账</h4>
        <span class="cl-ledger-note">同一区段同一轮次重复提交只记一次核销；验收单保留办理当时采用的试验快照，补记或调整排序不改变历史来源。</span>
        <button class="btn ghost" data-testid="writeoff-refresh" type="button" @click="loadWriteoffs">刷新台账</button>
      </div>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>核销键</th>
              <th>证据号</th>
              <th>当时采用的试验</th>
              <th>工序验收单</th>
              <th>办理人 / 时间</th>
              <th>历史来源</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="w in writeoffs" :key="w.id" :data-testid="`writeoff-row-${w.id}`">
              <td>{{ w.核销键 }}</td>
              <td>{{ w.证据号 }}</td>
              <td>#{{ w.closure_id }} · v{{ w.来源快照?.版本 ?? '—' }} · {{ w.来源快照?.结论 ?? '—' }}</td>
              <td>#{{ w.inspection_id }} {{ w.验收单编号 ?? '' }}<br /><span class="cl-time">{{ w.验收单状态 }}</span></td>
              <td>{{ w.operator }}<br /><span class="cl-time">{{ w.created_at }}</span></td>
              <td>
                <button class="link" type="button" :data-testid="`snapshot-${w.id}`" @click="toggleSnapshot(w.id)">
                  {{ expandedSnapshots.has(w.id) ? '收起来源快照' : '查看历史来源' }}
                </button>
                <pre v-if="expandedSnapshots.has(w.id)" class="cl-snapshot" data-testid="snapshot-detail">{{ formatSnapshot(w.来源快照) }}</pre>
              </td>
            </tr>
            <tr v-if="!writeoffs.length">
              <td colspan="6" class="empty-state">暂无闭水核销记录。</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <div v-if="modal.kind" class="modal-backdrop" data-testid="closure-modal" @click.self="closeModal">
      <form class="modal cl-modal" @submit.prevent="submitModal">
        <h3>{{ modal.title }}</h3>
        <p v-if="modal.context" class="cl-modal-context" data-testid="closure-modal-context">{{ modal.context }}</p>
        <label v-for="field in modalFields" :key="field.key" class="create-field">
          <span>{{ field.label }}</span>
          <select
            v-if="field.type === 'select'"
            v-model="modalValues[field.key]"
            :data-testid="`modal-field-${field.testid}`"
          >
            <option value="合格">合格</option>
            <option value="不合格">不合格</option>
          </select>
          <input
            v-else
            v-model="modalValues[field.key]"
            :type="field.type === 'date' ? 'date' : 'text'"
            :data-testid="`modal-field-${field.testid}`"
            :placeholder="field.placeholder ?? ''"
          />
        </label>
        <p v-if="modalError" class="error-text" data-testid="closure-modal-error">{{ modalError }}</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="closeModal">取消</button>
          <button class="btn primary" data-testid="closure-modal-submit" type="submit" :disabled="modalSaving">
            {{ modalSaving ? '提交中…' : '提交' }}
          </button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import { createEntry } from '@/api/backend-service'
import {
  acceptClosure,
  correctClosure,
  listWriteoffs,
  registerClosure,
  registerRetest,
  searchClosures,
  type AcceptClosureResult,
  type ClosureChain,
  type ClosureVersion,
  type WriteoffRow,
} from '@/api/closure'

const emit = defineEmits<{ (e: 'changed'): void }>()

type MessageKind = 'success' | 'error' | 'info'
const message = ref<{ kind: MessageKind; text: string } | null>(null)

const query = reactive({ section: '', round: '', evidence: '', includeInvalid: false })
const loading = ref(false)
const chains = ref<ClosureChain[]>([])
const expandedChains = ref<Set<string>>(new Set())

const writeoffs = ref<WriteoffRow[]>([])
const expandedSnapshots = ref<Set<number>>(new Set())

interface SelectedWindow {
  section: string
  round: number
  roundLabel: string
  evidenceNo: string
  closureId: number
  versionAtSelect: number
  conclusionAtSelect: string
  applicationId: number | null
  applicationNo: string
}
const selected = ref<SelectedWindow | null>(null)
const acceptResult = ref<AcceptClosureResult | null>(null)
const accepting = ref(false)

const selectedKey = computed(() =>
  selected.value ? `${selected.value.section}|${selected.value.round}|${selected.value.evidenceNo}` : '',
)
const selectedChain = computed<ClosureChain | null>(
  () => chains.value.find((item) => item.chain_key === selectedKey.value) ?? null,
)
const selectedSuccessor = computed<ClosureChain | null>(() => {
  const current = selectedChain.value
  if (!selected.value || !current) return null
  return current.id !== selected.value.closureId ? current : null
})

interface ModalField {
  key: string
  testid: string
  label: string
  type?: 'text' | 'date' | 'select'
  placeholder?: string
}
type ModalKind = '' | 'register' | 'correct' | 'retest'
const modal = reactive<{ kind: ModalKind; title: string; targetId: number | null; context: string }>({
  kind: '',
  title: '',
  targetId: null,
  context: '',
})
const modalValues = reactive<Record<string, string>>({})
const modalError = ref('')
const modalSaving = ref(false)

const today = () => new Date().toISOString().slice(0, 10)
const errText = (error: unknown) => (error instanceof Error ? error.message : '请求失败，请重试')

const modalFields = computed<ModalField[]>(() => {
  if (modal.kind === 'register') {
    return [
      { key: '区段', testid: 'section', label: '实际区段（精确，如 S4）', placeholder: 'S4' },
      { key: '轮次', testid: 'round', label: '闭水轮次（2 或 第二轮）', placeholder: '2' },
      { key: '证据号', testid: 'evidence', label: '闭水证据号/报告编号', placeholder: 'T22' },
      { key: '结论', testid: 'conclusion', label: '闭水结论', type: 'select' },
      { key: '检测日期', testid: 'date', label: '检测日期', type: 'date' },
      { key: '登记人', testid: 'operator', label: '登记人（施工员）' },
      { key: '闭水结果', testid: 'result', label: '闭水结果描述' },
      { key: '备注', testid: 'remark', label: '备注' },
    ]
  }
  if (modal.kind === 'correct') {
    return [
      { key: '结论', testid: 'conclusion', label: '更正后结论（同区同轮）', type: 'select' },
      { key: '检测日期', testid: 'date', label: '更正日期', type: 'date' },
      { key: '闭水结果', testid: 'result', label: '更正说明 / 结果数据' },
      { key: '备注', testid: 'remark', label: '备注' },
    ]
  }
  if (modal.kind === 'retest') {
    return [
      { key: '证据号', testid: 'evidence', label: '补测新证据号（新报告编号）', placeholder: 'T31' },
      { key: '结论', testid: 'conclusion', label: '补测结论', type: 'select' },
      { key: '检测日期', testid: 'date', label: '补测日期', type: 'date' },
      { key: '登记人', testid: 'operator', label: '登记人（施工员）' },
      { key: '闭水结果', testid: 'result', label: '补测结果描述' },
      { key: '备注', testid: 'remark', label: '备注' },
    ]
  }
  return []
})

async function runSearch() {
  loading.value = true
  try {
    const result = await searchClosures({
      section: query.section.trim(),
      round: query.round.trim(),
      evidence: query.evidence.trim(),
      includeInvalid: query.includeInvalid,
    })
    if (!result.ok) {
      chains.value = []
      message.value = { kind: 'error', text: result.message || '闭水记录查找失败' }
      return
    }
    chains.value = result.items
  } catch (error) {
    chains.value = []
    message.value = { kind: 'error', text: errText(error) }
  } finally {
    loading.value = false
  }
}

async function onSearch() {
  message.value = null
  await runSearch()
}

function resetQuery() {
  query.section = ''
  query.round = ''
  query.evidence = ''
  query.includeInvalid = false
  message.value = null
  void runSearch()
}

async function loadWriteoffs() {
  try {
    const result = await listWriteoffs()
    writeoffs.value = result.items
  } catch (error) {
    message.value = { kind: 'error', text: `核销台账读取失败：${errText(error)}` }
  }
}

function toggleChain(key: string) {
  const next = new Set(expandedChains.value)
  if (next.has(key)) next.delete(key)
  else next.add(key)
  expandedChains.value = next
}

function toggleSnapshot(id: number) {
  const next = new Set(expandedSnapshots.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  expandedSnapshots.value = next
}

function formatSnapshot(snapshot: ClosureVersion | undefined): string {
  if (!snapshot) return '—'
  return [
    `记录 #${snapshot.id} · ${snapshot.区段} ${snapshot.轮次名称} · 证据号 ${snapshot.证据号}`,
    `版本 v${snapshot.版本}（${snapshot.记录类型}） · 结论：${snapshot.结论} · 状态：${snapshot.状态}`,
    `检测日期：${snapshot.检测日期 || '—'} · 登记人：${snapshot.登记人 || '—'}`,
    `结果：${snapshot.闭水结果 || '—'}`,
    `备注：${snapshot.备注 || '—'}`,
  ].join('\n')
}

async function createApplicationFrom(chain: ClosureChain) {
  const applicationNo = `INSP-CL-${chain.区段}-R${chain.轮次}-${Date.now().toString().slice(-6)}`
  const result = await createEntry('inspection', {
    工序名称: `${chain.区段}区${chain.轮次名称}闭水工序验收`,
    验收日期: today(),
    验收结果: `待凭闭水证据 ${chain.证据号} 核销`,
    验收人员: '监理',
    登记编号: applicationNo,
    负责人: '监理',
    附注: `在${chain.轮次名称}选中证据号 ${chain.证据号}（记录 #${chain.id} v${chain.版本}）`,
    区段: chain.区段,
    闭水轮次: String(chain.轮次),
    闭水证据号: chain.证据号,
  })
  if (!result.ok || !result.entry) {
    throw new Error(result.message || '工序验收申请创建失败')
  }
  return { id: result.entry.id as number, no: applicationNo }
}

async function selectChain(chain: ClosureChain) {
  message.value = null
  acceptResult.value = null
  try {
    const app = await createApplicationFrom(chain)
    selected.value = {
      section: chain.区段,
      round: chain.轮次,
      roundLabel: chain.轮次名称,
      evidenceNo: chain.证据号,
      closureId: chain.id,
      versionAtSelect: chain.版本,
      conclusionAtSelect: chain.结论,
      applicationId: app.id,
      applicationNo: app.no,
    }
    message.value = {
      kind: 'success',
      text: `已选中 ${chain.区段} ${chain.轮次名称} 证据号 ${chain.证据号}（记录 #${chain.id}），并建好工序验收申请 #${app.id}。该选中窗口会保持；施工员更正后在此直接提交即可。`,
    }
  } catch (error) {
    message.value = { kind: 'error', text: errText(error) }
  }
}

async function createApplication() {
  const current = selected.value
  if (!current) return
  try {
    const fakeChain = {
      区段: current.section,
      轮次: current.round,
      轮次名称: current.roundLabel,
      证据号: current.evidenceNo,
      id: current.closureId,
      版本: current.versionAtSelect,
      结论: current.conclusionAtSelect,
    } as ClosureChain
    const app = await createApplicationFrom(fakeChain)
    current.applicationId = app.id
    current.applicationNo = app.no
    message.value = { kind: 'success', text: `已补建工序验收申请 #${app.id}。` }
  } catch (error) {
    message.value = { kind: 'error', text: errText(error) }
  }
}

function clearSelected() {
  selected.value = null
  acceptResult.value = null
}

async function submitAccept() {
  const current = selected.value
  if (!current) return
  accepting.value = true
  acceptResult.value = null
  try {
    const result = await acceptClosure({
      section: current.section,
      round: current.round,
      evidence_no: current.evidenceNo,
      closure_id: current.closureId,
      application_id: current.applicationId ?? undefined,
      operator: '监理',
    })
    acceptResult.value = result
    message.value = {
      kind: result.ok ? (result.duplicate ? 'info' : 'success') : 'error',
      text: result.message,
    }
    await Promise.all([runSearch(), loadWriteoffs()])
    if (result.ok) emit('changed')
  } catch (error) {
    message.value = { kind: 'error', text: errText(error) }
  } finally {
    accepting.value = false
  }
}

function openRegister() {
  modal.kind = 'register'
  modal.title = '登记闭水结果（初测 / 补测）'
  modal.targetId = null
  modal.context = ''
  modalError.value = ''
  Object.keys(modalValues).forEach((key) => delete modalValues[key])
  Object.assign(modalValues, {
    区段: query.section.trim() || '',
    轮次: query.round.trim() || '',
    证据号: query.evidence.trim() || '',
    结论: '合格',
    检测日期: today(),
    登记人: '施工员',
    闭水结果: '',
    备注: '',
  })
}

function openCorrect(chain: ClosureChain) {
  modal.kind = 'correct'
  modal.title = `更正闭水记录 #${chain.id}（${chain.证据号}）`
  modal.targetId = chain.id
  modal.context =
    `${chain.区段} ${chain.轮次名称} 证据号 ${chain.证据号}，当前有效版本 #${chain.id} ` +
    `v${chain.版本}（${chain.结论}）。更正强制同区同轮：提交后旧版本标记失效并生成接续版本。`
  modalError.value = ''
  Object.keys(modalValues).forEach((key) => delete modalValues[key])
  Object.assign(modalValues, {
    结论: chain.结论 === '不合格' ? '不合格' : '合格',
    检测日期: today(),
    闭水结果: chain.闭水结果 || '',
    备注: '',
  })
}

function openRetest(chain: ClosureChain) {
  modal.kind = 'retest'
  modal.title = `登记补测（参照记录 #${chain.id}）`
  modal.targetId = chain.id
  modal.context =
    `${chain.区段} ${chain.轮次名称} 证据号 ${chain.证据号}（当前结论：${chain.结论}）。` +
    '补测请填写新的证据号；补测合格后，监理凭新证据号办理/再次确认验收。'
  modalError.value = ''
  Object.keys(modalValues).forEach((key) => delete modalValues[key])
  Object.assign(modalValues, {
    证据号: `${chain.证据号}-BC`,
    结论: '合格',
    检测日期: today(),
    登记人: chain.登记人 || '施工员',
    闭水结果: '',
    备注: '',
  })
}

function closeModal() {
  modal.kind = ''
  modal.targetId = null
  modal.context = ''
  modalError.value = ''
}

async function submitModal() {
  modalError.value = ''
  modalSaving.value = true
  try {
    if (modal.kind === 'register') {
      if (!modalValues['区段']?.trim() || !modalValues['轮次']?.trim() || !modalValues['证据号']?.trim()) {
        modalError.value = '区段、闭水轮次、证据号为必填项。'
        return
      }
      const result = await registerClosure({ ...modalValues }, modalValues['登记人'] || '施工员')
      if (!result.ok) {
        modalError.value = result.message || '登记失败'
        return
      }
      closeModal()
      message.value = { kind: 'success', text: result.message }
      await runSearch()
      emit('changed')
    } else if (modal.kind === 'correct' && modal.targetId !== null) {
      const result = await correctClosure(modal.targetId, { ...modalValues }, modalValues['登记人'] || '施工员')
      if (!result.ok) {
        modalError.value = result.message || '更正失败'
        return
      }
      closeModal()
      message.value = { kind: 'success', text: result.message }
      await runSearch()
      emit('changed')
    } else if (modal.kind === 'retest' && modal.targetId !== null) {
      if (!modalValues['证据号']?.trim()) {
        modalError.value = '补测必须填写新的闭水证据号。'
        return
      }
      const result = await registerRetest(modal.targetId, { ...modalValues }, modalValues['登记人'] || '施工员')
      if (!result.ok) {
        modalError.value = result.message || '补测登记失败'
        return
      }
      closeModal()
      message.value = { kind: 'success', text: result.message }
      await runSearch()
      await loadWriteoffs()
      emit('changed')
    }
  } catch (error) {
    modalError.value = errText(error)
  } finally {
    modalSaving.value = false
  }
}

onMounted(() => {
  void runSearch()
  void loadWriteoffs()
})
</script>

<style scoped>
.closure-panel {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 16px;
  margin: 16px 0;
  box-shadow: 0 1px 2px rgb(16 24 40 / 4%);
}
.cl-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 16px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}
.cl-head h3 {
  margin: 0 0 6px;
  font-size: 17px;
  color: #163e32;
}
.cl-hint {
  margin: 0;
  color: var(--muted);
  font-size: 12.5px;
  line-height: 1.7;
  max-width: 880px;
}
.cl-hint code {
  background: #eef3ee;
  border: 1px solid var(--border);
  border-radius: 4px;
  padding: 0 5px;
  font-size: 12px;
  color: #163e32;
}
.cl-search {
  margin: 10px 0 12px;
  background: #f7faf7;
}
.cl-check {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: var(--muted);
  padding-bottom: 9px;
  white-space: nowrap;
}
.cl-check input {
  min-height: auto;
  width: auto;
}
.cl-message {
  margin: 8px 0;
  padding: 8px 12px;
  border-radius: 8px;
  font-size: 13px;
  line-height: 1.6;
}
.cl-message.success { background: #e8f5ec; color: #166534; border: 1px solid #b7e0c2; }
.cl-message.error { background: #fdecec; color: #b42318; border: 1px solid #f3c2bd; }
.cl-message.info { background: #eaf1fb; color: #1d4ed8; border: 1px solid #c4d6f5; }

.cl-selected {
  border: 1.5px solid var(--brand);
  border-radius: 10px;
  padding: 14px;
  margin: 12px 0;
  background: #fbfdfb;
}
.cl-selected-title {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 8px;
}
.cl-selected-label {
  font-weight: 700;
  color: #163e32;
  font-size: 14px;
}
.cl-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: 6px 18px;
  margin: 0 0 8px;
}
.cl-grid dt {
  font-size: 12px;
  color: var(--muted);
}
.cl-grid dd {
  margin: 2px 0 0;
  font-size: 13px;
}
.cl-banner {
  margin: 8px 0;
  padding: 8px 12px;
  border-radius: 8px;
  font-size: 13px;
  line-height: 1.65;
}
.cl-banner.warn { background: #fff7e6; border: 1px solid #f0d9a8; color: #8a5a00; }
.cl-banner.bad { background: #fdecec; border: 1px solid #f3c2bd; color: #b42318; }
.cl-banner.info { background: #eef6f0; border: 1px solid #c5e0cf; color: #166534; }

.cl-tag {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 12px;
  line-height: 1.5;
  white-space: nowrap;
}
.tag-ok { background: #e8f5ec; color: #166534; border: 1px solid #b7e0c2; }
.tag-bad { background: #fdecec; color: #b42318; border: 1px solid #f3c2bd; }
.tag-muted { background: #f1f3f5; color: #667085; border: 1px solid #e4e7ec; }
.tag-done { background: #e7f0ec; color: #173c32; border: 1px solid #9ec4b0; }

.cl-versions {
  margin-top: 6px;
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 220px;
}
.cl-version {
  font-size: 12px;
  color: #344e40;
  background: #f4f8f5;
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 3px 8px;
}
.cl-version.stale {
  color: #98a2b3;
  background: #f7f8fa;
  text-decoration: line-through;
  text-decoration-color: #c0c6cf;
}
.cl-time {
  color: var(--muted);
  font-size: 12px;
}
.cl-ledger {
  margin-top: 18px;
}
.cl-ledger-head {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 8px;
}
.cl-ledger-head h4 {
  margin: 0;
  font-size: 15px;
  color: #163e32;
}
.cl-ledger-note {
  flex: 1;
  min-width: 240px;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.6;
}
.cl-snapshot {
  margin: 6px 0 0;
  padding: 10px;
  background: #1e293b;
  color: #d7e3dc;
  border-radius: 8px;
  font-size: 12px;
  line-height: 1.7;
  white-space: pre-wrap;
  word-break: break-all;
  max-width: 420px;
}
.cl-modal {
  width: min(620px, 100%);
}
.cl-modal-context {
  background: #f4f8f5;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 8px 10px;
  font-size: 12.5px;
  line-height: 1.7;
  color: #344e40;
  margin: 0 0 12px;
}
@media (max-width: 720px) {
  .closure-panel { padding: 12px; }
  .cl-grid { grid-template-columns: 1fr; }
  .cl-snapshot { max-width: 100%; }
}
</style>
