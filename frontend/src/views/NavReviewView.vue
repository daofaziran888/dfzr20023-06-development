<template>
  <section class="nr-page" data-testid="nav-review-page">
    <header class="page-head nr-head">
      <div>
        <h2>限航复核单</h2>
        <p class="page-desc">
          按环境观测浪高复核航段出航窗口，区分采样时刻、录入时间与实际出航时间；
          浪高达到 {{ meta?.wave_limit_m ?? 2.0 }}m 且尚未实际出航不得签出，按航段监测区独立判定，并校验尚未关闭的在途许可。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" data-testid="nav-sync" type="button" :disabled="busy === 'sync'" @click="doSync">
          {{ busy === 'sync' ? '同步中…' : '重新联网同步' }}
        </button>
        <button class="btn primary" data-testid="nav-create" type="button" @click="openCreate">新建限航复核单</button>
      </div>
    </header>

    <div v-if="errorMsg" class="nr-alert error" role="alert" data-testid="nav-error">{{ errorMsg }}</div>
    <div v-else-if="successMsg" class="nr-alert success" role="status" data-testid="nav-success">{{ successMsg }}</div>

    <div class="stat-row nr-stats">
      <article class="stat-card">
        <span class="stat-label">限航复核单</span>
        <strong class="stat-value">{{ orders.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">限航/受阻单据</span>
        <strong class="stat-value nr-danger-text">{{ blockedCount }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">签出资格已收回</span>
        <strong class="stat-value nr-warn-text">{{ revokedCount }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">调度待办（待处理）</span>
        <strong class="stat-value">{{ openTodoCount }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">返航核实中</span>
        <strong class="stat-value nr-warn-text">{{ returnVerifyCount }}</strong>
      </article>
    </div>

    <div class="nr-chips" data-testid="scenario-chips">
      <span class="nr-chips-label">题面场景直达：</span>
      <button
        v-for="s in scenarios"
        :key="s.no"
        class="nr-chip"
        :class="{ active: selectedNo === s.no }"
        type="button"
        @click="selectOrder(s.no)"
      >
        {{ s.label }}
      </button>
    </div>

    <div class="nr-layout">
      <aside class="nr-side">
        <section class="nr-panel">
          <div class="nr-panel-head">
            <h3>调度待办</h3>
            <span class="nr-badge">{{ openTodoCount }}</span>
          </div>
          <ul class="nr-todo-list" data-testid="todo-list">
            <li
              v-for="t in todos"
              :key="t.todo_no"
              class="nr-todo"
              :class="{ done: t.status === '已完成' }"
              :data-testid="`todo-${t.todo_no}`"
            >
              <div class="nr-todo-top">
                <span class="nr-tag" :class="todoTone(t.type)">{{ t.type }}</span>
                <span class="nr-todo-status">{{ t.status }}</span>
              </div>
              <p class="nr-todo-title">{{ t.title }}</p>
              <p class="nr-todo-meta">
                负责核实人：<strong data-testid="todo-assignee">{{ t.assignee }}</strong>
                <template v-if="t.role">（{{ t.role }}）</template> · {{ t.created_at }}
              </p>
              <p class="nr-todo-ref">{{ t.review_no }} · {{ t.segment_no }}</p>
              <div class="nr-todo-actions">
                <button class="link" type="button" @click="selectOrder(t.review_no || '')">前往复核</button>
                <button
                  v-if="t.status !== '已完成'"
                  class="link"
                  type="button"
                  data-testid="complete-todo"
                  @click="completeTodo(t)"
                >
                  标记完成
                </button>
              </div>
            </li>
            <li v-if="!todos.length" class="nr-empty">暂无调度待办</li>
          </ul>
        </section>

        <section class="nr-panel">
          <h3>签出断线重试 · 查原申请</h3>
          <p class="nr-hint">签出请求断线后，用申请号（SO-…）或客户端请求ID查询原申请；携带同一请求ID重试不会重复受理。</p>
          <div class="nr-lookup">
            <input
              v-model="lookupKey"
              data-testid="lookup-input"
              placeholder="SO-20261205-001 或请求ID"
              @keyup.enter="doLookup"
            />
            <button class="btn" data-testid="lookup-btn" type="button" @click="doLookup">查询</button>
          </div>
          <div v-if="lookupResult" class="nr-lookup-result" data-testid="lookup-result">
            <template v-if="lookupResult.ok">
              <p>原申请：<strong class="nr-mono">{{ lookupResult.request?.request_no }}</strong></p>
              <p>状态：{{ lookupResult.request?.status }} · 复核单：{{ lookupResult.review_no }}</p>
              <p class="nr-break">请求ID：{{ lookupResult.request?.client_request_id }}</p>
            </template>
            <p v-else class="error-text">{{ lookupResult.message }}</p>
          </div>
        </section>

        <section class="nr-panel">
          <h3>船端离线上报</h3>
          <p class="nr-hint">船上可依据已经领到的复核单缓存上报出航时间；离线内容先入本地队列，联网后重发，请求ID保证幂等。</p>
          <button class="btn" data-testid="cache-order" type="button" :disabled="!detail" @click="cacheSelected">
            把当前复核单存到船端
          </button>
          <p v-if="cachedOrder" class="nr-cache-info" data-testid="cached-order">
            已领复核单：<strong class="nr-mono">{{ cachedOrder.review_no }}</strong>（缓存于 {{ cachedOrder.cachedAt }}）
          </p>
          <ul class="nr-queue" data-testid="offline-queue">
            <li v-for="q in queue" :key="q.id">
              <span class="nr-mono">{{ q.reviewNo }}</span>
              <span class="nr-sub">{{ queueSummary(q) }}</span>
              <button class="link" type="button" @click="removeQueue(q.id)">移除</button>
            </li>
            <li v-if="!queue.length" class="nr-empty">本地队列为空</li>
          </ul>
          <button
            class="btn primary"
            data-testid="flush-queue"
            type="button"
            :disabled="!queue.length || busy === 'flush'"
            @click="flushQueue"
          >
            {{ busy === 'flush' ? '重发中…' : `联网重发队列（${queue.length}）` }}
          </button>
        </section>
      </aside>

      <div class="nr-main">
        <section class="nr-panel">
          <div class="nr-panel-head">
            <h3>限航复核单列表</h3>
            <span class="nr-hint">点击行查看海况核对、签出资格与负责核实人</span>
          </div>
          <div class="table-scroll">
            <table class="data-table nr-order-table">
              <thead>
                <tr>
                  <th>复核单号</th>
                  <th>航段 / 监测区</th>
                  <th>船舶 / 船长</th>
                  <th>计划出航</th>
                  <th>控制浪高</th>
                  <th>核验结论</th>
                  <th>单据状态</th>
                  <th>负责核实人</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="o in orders"
                  :key="String(o.id)"
                  class="nr-order-row"
                  :class="{ active: selectedNo === o.review_no }"
                  :data-testid="`nav-order-row-${o.review_no}`"
                  @click="selectOrder(o.review_no)"
                >
                  <td class="nr-mono">{{ o.review_no }}</td>
                  <td>
                    {{ o.segment_no }}
                    <br /><span class="nr-sub">{{ o.monitor_area }}</span>
                  </td>
                  <td>
                    {{ o.船名 }}
                    <br /><span class="nr-sub">{{ o.船长 || '—' }} · {{ o.船号 || '—' }}</span>
                  </td>
                  <td class="nr-mono">{{ o.planned_departure_at }}</td>
                  <td><strong :class="waveClass(controllingWaveNumber(o))">{{ controllingWave(o) }}</strong></td>
                  <td><span class="nr-tag" :class="seaVerdictTone(o.verdict)">{{ o.verdict || '待复核' }}</span></td>
                  <td><span class="nr-status" :class="statusTone(o.status)">{{ o.status }}</span></td>
                  <td>{{ o.duty_dispatcher }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>

        <section v-if="detail" class="nr-panel nr-detail" data-testid="order-detail">
          <div class="nr-detail-head">
            <div>
              <h3>
                {{ detail.review_no }}
                <span class="nr-status" :class="statusTone(detail.status)">{{ detail.status }}</span>
                <span v-if="detail.abnormal" class="nr-tag bad">异常</span>
              </h3>
              <p class="nr-sub">{{ detail.segment_name || detail.segment_no }} · {{ detail.monitor_area }}<span v-if="detail.area_code">（{{ detail.area_code }}）</span></p>
            </div>
            <div class="nr-responsible" data-testid="responsible-person">
              <span class="nr-resp-label">负责核实人</span>
              <strong>{{ detail.duty_dispatcher }}</strong>
              <span class="nr-sub">{{ detail.verifier_role }}</span>
            </div>
          </div>

          <div class="nr-verdict" :class="headline.tone" data-testid="verdict-banner">
            <div class="nr-verdict-title" data-testid="verdict-title">{{ headline.title }}</div>
            <ul class="nr-verdict-lines">
              <li v-for="(line, i) in headline.lines" :key="i">{{ line }}</li>
            </ul>
            <div class="nr-verdict-next">处置指引：{{ headline.next }}</div>
          </div>

          <div class="nr-action-bar">
            <button class="btn" data-testid="btn-evaluate" type="button" :disabled="busy === 'evaluate'" @click="doEvaluate">重新复核</button>
            <button
              class="btn primary"
              data-testid="btn-issue-permit"
              type="button"
              :disabled="busy === 'permit' || !!activePermit"
              @click="doIssuePermit"
            >
              签发开航许可
            </button>
            <button
              class="btn primary"
              data-testid="btn-accept-signout"
              type="button"
              :disabled="busy === 'accept' || !pendingRequest"
              @click="doAccept"
            >
              受理签出<template v-if="pendingRequest">（{{ pendingRequest.request_no }}）</template>
            </button>
            <button
              class="btn"
              data-testid="btn-revoke"
              type="button"
              :disabled="busy === 'revoke' || !validPermit"
              @click="doRevoke"
            >
              收回签出资格
            </button>
            <button class="btn" data-testid="btn-delay" type="button" :disabled="busy === 'delay'" @click="doDelay">办理延后</button>
            <button
              class="btn"
              data-testid="btn-return"
              type="button"
              :disabled="busy === 'return' || !detail.departure_confirmed"
              @click="doReturn"
            >
              确认返航核销
            </button>
            <input
              v-model="reasonInput"
              class="nr-reason"
              data-testid="reason-input"
              placeholder="处理说明/原因（可选，用于收回或延后）"
            />
          </div>

          <div class="nr-grid2">
            <section class="nr-subpanel">
              <h4>时间口径：采样时刻 · 录入时间 · 实际出航时间</h4>
              <dl class="nr-facts">
                <dt>计划出航时间</dt>
                <dd class="nr-mono">{{ detail.planned_departure_at }}</dd>
                <dt>控制观测采样时刻</dt>
                <dd class="nr-mono">{{ ev?.controlling_observation?.sampled_at ?? '—' }}</dd>
                <dt>控制观测录入时间</dt>
                <dd class="nr-mono">{{ ev?.controlling_observation?.recorded_at ?? '—' }}</dd>
                <dt>船长实际出航时间</dt>
                <dd class="nr-mono" :class="{ 'nr-missing': !detail.actual_departure_at }" data-testid="actual-departure">
                  {{ detail.actual_departure_at || '未收到出航回执（不得视为已出航）' }}
                </dd>
                <dt>出航回执录入时间</dt>
                <dd class="nr-mono">{{ detail.departure_reported_at || '—' }}</dd>
                <dt>实际返航时间</dt>
                <dd class="nr-mono">{{ detail.actual_return_at || '—' }}</dd>
              </dl>
            </section>

            <section class="nr-subpanel">
              <h4>航段与既定限航标准</h4>
              <dl class="nr-facts">
                <dt>航段编号</dt>
                <dd class="nr-mono">{{ detail.segment_no }}</dd>
                <dt>监测区</dt>
                <dd>{{ detail.monitor_area }}</dd>
                <dt>船舶 / 船号</dt>
                <dd>{{ detail.船名 }} / {{ detail.船号 || '—' }}</dd>
                <dt>船长</dt>
                <dd>{{ detail.船长 || '—' }}</dd>
                <dt>浪高阈值</dt>
                <dd><strong class="nr-danger-text">{{ detail.wave_limit_m }}m</strong>（达到 2.0m 即限航）</dd>
              </dl>
              <p class="nr-standard" data-testid="restriction-standard">{{ detail.restriction_standard }}</p>
            </section>
          </div>

          <div class="nr-grid2">
            <section class="nr-subpanel" data-testid="permit-card">
              <h4>调度开航许可（调度动作）</h4>
              <div v-if="latestPermit">
                <p class="nr-permit-line">
                  许可号 <span class="nr-mono">{{ latestPermit.permit_no }}</span>
                  <span class="nr-status" :class="statusTone(latestPermit.status)">{{ latestPermit.status }}</span>
                </p>
                <p class="nr-sub">签发：{{ latestPermit.issued_at || '—' }} · {{ latestPermit.issued_by || '—' }}</p>
                <p v-if="latestPermit.captain_accepted_at" class="nr-sub">
                  船长领取：{{ latestPermit.captain_accepted_at }} · {{ latestPermit.captain_accepted_by }}
                </p>
                <p v-if="latestPermit.revoked_at" class="nr-sub">
                  收回：{{ latestPermit.revoked_at }} · {{ latestPermit.revoked_by }}
                </p>
                <p v-if="latestPermit.revoke_reason" class="nr-revoke-reason" data-testid="revoke-reason">
                  收回原因：{{ latestPermit.revoke_reason }}
                </p>
                <p class="nr-qual" data-testid="signout-qualification">
                  船长手里的签出资格：<strong :class="qualificationClass">{{ qualificationText }}</strong>
                </p>
              </div>
              <p v-else class="nr-empty">尚未签发开航许可；海况核验通过后由调度签发。</p>
            </section>

            <section class="nr-subpanel" data-testid="signout-card">
              <h4>船长签出与出航回执（船长动作）</h4>
              <ul class="nr-request-list">
                <li v-for="r in detail.signout_requests" :key="r.request_no">
                  <div class="nr-request-head">
                    <span class="nr-mono">{{ r.request_no }}</span>
                    <span class="nr-tag" :class="requestTone(r.status)">{{ r.status }}</span>
                    <span v-if="r.replayed" class="nr-replay">断线重试命中原申请</span>
                  </div>
                  <p class="nr-sub">{{ r.requested_at || '—' }} · {{ r.channel || '船载终端' }} · 请求ID {{ r.client_request_id }} · 第 {{ r.attempts ?? 1 }} 次提交</p>
                  <p v-if="r.decision" class="nr-sub">受理结论：{{ r.decision }}</p>
                </li>
                <li v-if="!detail.signout_requests.length" class="nr-empty">暂无签出申请</li>
              </ul>
              <div class="nr-captain-actions">
                <button class="btn" data-testid="btn-signout" type="button" :disabled="busy === 'signout'" @click="doSubmitSignout">
                  提交签出申请
                </button>
                <button class="btn" data-testid="btn-retry-signout" type="button" :disabled="busy === 'retry'" @click="doRetryDemo">
                  模拟断线重试
                </button>
              </div>
              <div v-if="retryInfo" class="nr-retry-box" data-testid="retry-result">
                <p>首次提交：{{ retryInfo.first.request?.request_no || '—' }}（{{ retryInfo.first.message }}）</p>
                <p>
                  重试：{{ retryInfo.second.request?.request_no || '—' }} ·
                  {{ retryInfo.second.replayed ? 'replayed=true，返回原申请，未重复受理' : '未命中幂等' }}
                </p>
              </div>

              <div class="nr-dep-form" data-testid="departure-form">
                <h5>船上上报实际出航时间（依据已领到的复核单）</h5>
                <label class="nr-form-row">
                  <span>回报类型</span>
                  <select v-model="depKind" data-testid="dep-kind">
                    <option value="departed">已实际出航（填写实际出航时间）</option>
                    <option value="in_port">仍在港，未实际出航</option>
                  </select>
                </label>
                <label v-if="depKind === 'departed'" class="nr-form-row">
                  <span>实际出航时间</span>
                  <input v-model="depTime" type="datetime-local" data-testid="dep-time" />
                </label>
                <label class="nr-form-row nr-check-row">
                  <input v-model="depOffline" type="checkbox" data-testid="dep-offline" />
                  <span>离线模式：先存船端队列，联网后重发</span>
                </label>
                <button class="btn primary" data-testid="btn-dep-report" type="button" :disabled="busy === 'departure'" @click="doDepartureReport">
                  {{ busy === 'departure' ? '上报中…' : '上报出航时间' }}
                </button>
              </div>
            </section>
          </div>

          <section class="nr-subpanel" data-testid="observations-panel">
            <div class="nr-subpanel-head">
              <h4>环境观测与出航依据判定</h4>
              <button class="btn" data-testid="btn-add-obs" type="button" @click="openObsModal">补录观测</button>
            </div>
            <div class="table-scroll">
              <table class="data-table nr-obs-table">
                <thead>
                  <tr>
                    <th>观测号</th>
                    <th>采样时刻</th>
                    <th>录入时间</th>
                    <th>浪高</th>
                    <th>监测区</th>
                    <th>状态</th>
                    <th>依据判定</th>
                    <th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="o in detail.observations" :key="o.obs_id" :class="obsRowClass(o)">
                    <td class="nr-mono">{{ o.obs_id }}</td>
                    <td class="nr-mono">{{ o.sampled_at }}</td>
                    <td class="nr-mono">{{ o.recorded_at }}</td>
                    <td><strong :class="waveClass(o.wave_height_m)">{{ o.wave_height ?? `${o.wave_height_m}m` }}</strong></td>
                    <td>{{ o.monitor_area }}</td>
                    <td><span class="nr-tag" :class="obsStatusTone(o.status)">{{ o.status }}</span></td>
                    <td class="nr-role-cell">{{ obsRole(o) }}</td>
                    <td>
                      <button
                        v-if="o.status === '待确认'"
                        class="link"
                        type="button"
                        :data-testid="`confirm-obs-${o.obs_id}`"
                        @click="doConfirmObs(o)"
                      >
                        确认受理
                      </button>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
            <p class="nr-hint">
              判定口径：同一航段、本监测区、已确认且采样不晚于出航边界的观测才作为派航依据；
              出航后的观测不能追溯充当本次派航依据；其他监测区即使平静也不能放行这一航段。
            </p>
          </section>

          <section class="nr-subpanel">
            <h4>逐项核验清单</h4>
            <ul class="nr-checks" data-testid="checks-list">
              <li v-for="c in ev?.checks ?? []" :key="c.code" :class="{ fail: !c.passed && c.blocking, ok: c.passed }">
                <span class="nr-check-icon">{{ c.passed ? '✓' : '✕' }}</span>
                <div>
                  <strong>{{ c.label }}</strong>
                  <p>{{ c.detail }}</p>
                </div>
              </li>
            </ul>
          </section>

          <section class="nr-subpanel">
            <h4>复核单事件流水</h4>
            <ol class="nr-events" data-testid="events-list">
              <li v-for="(e, i) in [...detail.events].reverse()" :key="`${e.at}-${i}`">
                <span class="nr-event-time nr-mono">{{ e.at }}</span>
                <span class="nr-event-type">{{ e.type }}</span>
                <span class="nr-event-actor">{{ e.actor }}</span>
                <span class="nr-event-detail">{{ e.detail }}</span>
              </li>
            </ol>
          </section>
        </section>

        <section v-else class="nr-panel nr-empty-detail">请选择左侧或上方场景中的一张限航复核单</section>
      </div>
    </div>

    <!-- 新建复核单 -->
    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal" @click.self="showCreate = false">
      <form class="modal nr-modal" @submit.prevent="submitCreate">
        <h3>新建限航复核单</h3>
        <div class="nr-form-grid">
          <label class="create-field"><span>航段编号 *</span><input v-model="createForm.segment_no" data-testid="create-segment_no" required placeholder="SEG-20261205-N01" /></label>
          <label class="create-field"><span>航段名称</span><input v-model="createForm.segment_name" data-testid="create-segment_name" /></label>
          <label class="create-field"><span>监测区 *</span><input v-model="createForm.monitor_area" data-testid="create-monitor_area" required placeholder="北监测区" /></label>
          <label class="create-field"><span>计划出航时间 *</span><input v-model="createForm.planned_departure_at" type="datetime-local" data-testid="create-planned" required /></label>
          <label class="create-field"><span>船名 *</span><input v-model="createForm.船名" data-testid="create-boat" required /></label>
          <label class="create-field"><span>船号</span><input v-model="createForm.船号" data-testid="create-boat-no" /></label>
          <label class="create-field"><span>船长</span><input v-model="createForm.船长" data-testid="create-captain" /></label>
          <label class="create-field"><span>作业类型</span><input v-model="createForm.作业类型" data-testid="create-work-type" /></label>
          <label class="create-field"><span>浪高阈值(m)</span><input v-model="createForm.wave_limit_m" type="number" step="0.1" min="0" data-testid="create-limit" /></label>
          <label class="create-field"><span>负责调度</span><input v-model="createForm.duty_dispatcher" data-testid="create-dispatcher" /></label>
        </div>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">{{ creating ? '提交中…' : '创建复核单' }}</button>
        </div>
      </form>
    </div>

    <!-- 补录观测 -->
    <div v-if="showObs" class="modal-backdrop" data-testid="obs-modal" @click.self="showObs = false">
      <form class="modal nr-modal" @submit.prevent="submitObs">
        <h3>补录环境观测（{{ detail?.review_no }}）</h3>
        <div class="nr-form-grid">
          <label class="create-field"><span>采样时刻 *</span><input v-model="obsForm.sampled_at" type="datetime-local" data-testid="obs-sampled" required /></label>
          <label class="create-field"><span>录入时间</span><input v-model="obsForm.recorded_at" type="datetime-local" data-testid="obs-recorded" /></label>
          <label class="create-field"><span>浪高(m) *</span><input v-model="obsForm.wave_height_m" type="number" step="0.1" min="0" data-testid="obs-wave" required /></label>
          <label class="create-field"><span>海风等级</span><input v-model="obsForm.wind_level" data-testid="obs-wind" placeholder="如 4级" /></label>
          <label class="create-field"><span>记录员</span><input v-model="obsForm.recorder" data-testid="obs-recorder" /></label>
          <label class="create-field"><span>状态</span>
            <select v-model="obsForm.status" data-testid="obs-status">
              <option value="待确认">待确认（排队受理）</option>
              <option value="已确认">已确认（立即参与核验）</option>
            </select>
          </label>
          <label class="create-field nr-span2"><span>观测说明</span><input v-model="obsForm.note" data-testid="obs-note" /></label>
        </div>
        <div class="page-actions">
          <button class="btn" type="button" @click="showObs = false">取消</button>
          <button class="btn primary" data-testid="submit-obs" type="submit">登记观测</button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  acceptSignoutRequest,
  cacheReviewOrder,
  completeNavTodo,
  confirmNavObservation,
  confirmNavReturn,
  createNavObservation,
  createNavOrder,
  createSignoutRequest,
  delayNavOrder,
  evaluateNavOrder,
  getNavOrder,
  issueNavPermit,
  listNavTodos,
  listNavOrders,
  loadCachedReviewOrder,
  loadDepartureQueue,
  lookupSignout,
  nowDateTimeLocal,
  reportDeparture,
  revokeNavPermit,
  saveDepartureQueue,
  syncNav,
  toDateTimeLocal,
  fetchNavMeta,
} from '@/api/nav-review'
import type {
  NavActionResult,
  NavMeta,
  NavObservation,
  NavOrder,
  NavTodo,
  QueuedDeparture,
} from '@/api/nav-review'

const scenarios = [
  { no: 'XH-20261205-001', label: '① 19:00碰撞：2.4m 对 1.2m 补录' },
  { no: 'XH-20261205-002', label: '② 低浪许可后高浪更正·收回资格' },
  { no: 'XH-20261205-003', label: '③ 已出航后高浪·返航核实' },
  { no: 'XH-20261205-004', label: '④ 在途许可未关闭拦截' },
  { no: 'XH-20261205-005', label: '⑤ 正常放行链路' },
]

const meta = ref<NavMeta | null>(null)
const orders = ref<NavOrder[]>([])
const todos = ref<NavTodo[]>([])
const selectedNo = ref('XH-20261205-001')
const detail = ref<NavOrder | null>(null)
const errorMsg = ref('')
const successMsg = ref('')
const busy = ref('')
const reasonInput = ref('')

const lookupKey = ref('')
const lookupResult = ref<NavActionResult | null>(null)

const queue = ref<QueuedDeparture[]>([])
const cachedOrder = ref<ReturnType<typeof loadCachedReviewOrder> | null>(null)
const retryInfo = ref<{ first: NavActionResult; second: NavActionResult } | null>(null)

const showCreate = ref(false)
const showObs = ref(false)
const creating = ref(false)
const createForm = ref<Record<string, string>>({})
const obsForm = ref<Record<string, string>>({})

const depKind = ref<'departed' | 'in_port'>('departed')
const depTime = ref('')
const depOffline = ref(false)

const openTodoCount = computed(() => todos.value.filter((t) => t.status !== '已完成').length)
const blockedCount = computed(
  () =>
    orders.value.filter(
      (o) => o.verdict === '限航' || o.status === '签出受理受阻' || o.status === '限航待处理' || o.status === '在途许可拦截',
    ).length,
)
const revokedCount = computed(() => orders.value.filter((o) => o.status === '许可已收回').length)
const returnVerifyCount = computed(() => orders.value.filter((o) => o.status === '返航核实中').length)

const ev = computed(() => detail.value?.evaluation ?? null)
const latestPermit = computed(() => {
  const permits = detail.value?.permits ?? []
  return permits.length ? permits[permits.length - 1] : null
})
const validPermit = computed(() => latestPermit.value?.status === '已签发')
const activePermit = computed(() => ['已签发', '在途'].includes(latestPermit.value?.status ?? ''))
const pendingRequest = computed(() => {
  const requests = detail.value?.signout_requests ?? []
  return [...requests].reverse().find((r) => r.status === '待受理' || r.status === '受理受阻') ?? null
})
const qualificationText = computed(() => {
  switch (latestPermit.value?.status) {
    case '已签发':
      return '有效，船长可签出'
    case '已收回':
      return '已收回（签出资格失效）'
    case '在途':
      return '已使用（船舶在途）'
    case '已关闭':
      return '已关闭（返航核销）'
    case '已延后':
      return '已随延后作废'
    default:
      return '无有效许可'
  }
})
const qualificationClass = computed(() => {
  const status = latestPermit.value?.status
  if (status === '已收回') return 'nr-danger-text'
  if (status === '已签发') return 'nr-ok-text'
  return 'nr-muted-text'
})

const headline = computed<{ tone: string; title: string; lines: string[]; next: string }>(() => {
  const o = detail.value
  if (!o) return { tone: 'info', title: '', lines: [], next: '' }
  const e = o.evaluation
  const name = o.duty_dispatcher || '周海峰'
  const role = o.verifier_role || '当班调度'
  const who = `负责核实人：${name}（${role}）`

  if (o.status === '已闭环') {
    return {
      tone: 'pass',
      title: `${o.review_no} 已闭环`,
      lines: [`实际返航：${o.actual_return_at || '—'}；在途许可已关闭。`],
      next: '本航段调度与返航核实均已完成。',
    }
  }
  if (o.departure_confirmed) {
    const highPost = (e?.post_departure_observations ?? []).filter((x) => x.wave_height_m >= o.wave_limit_m)
    if (highPost.length) {
      const obs = highPost[highPost.length - 1]
      return {
        tone: 'return',
        title: `船舶已确认出航（${o.actual_departure_at}），遇出航后高浪`,
        lines: [
          `${obs.sampled_at} 采样的补录浪高 ${obs.wave_height} 发生在实际出航之后，不能追溯充当这次派航依据。`,
          '单据保持「已出航 / 返航核实中」，不会因补录观测被重置成待出航。',
        ],
        next: `由${name}（${role}）继续核实返航安排。${who}`,
      }
    }
    return {
      tone: 'pass',
      title: `船舶已于 ${o.actual_departure_at} 确认实际出航`,
      lines: ['已收到船长实际出航回执，签出与出航动作闭环。'],
      next: `由${name}跟踪返航与许可核销。${who}`,
    }
  }
  if (o.status === '许可已收回' || latestPermit.value?.status === '已收回') {
    return {
      tone: 'revoked',
      title: '值班员需判断：船长手里的签出资格已经收回',
      lines: [
        latestPermit.value?.revoke_reason || '同航段已确认高浪更正达到 2.0m 限航阈值。',
        `系统尚未收到船长实际出航回执（船长状态：${o.captain_departure_state || '未回报'}）；不得把尚未收到回执直接当成已经出航。`,
      ],
      next: `需要船长先回报实际出航状态再处理：仍在港则办理延后或重新复核签发；若已实际出航，立即转返航核实。${who}`,
    }
  }
  if (e && !e.can_continue_signout) {
    const hasPending = !!pendingRequest.value
    const lines = e.blockers.length ? e.blockers.map((b) => b.message) : [e.next_step]
    return {
      tone: 'block',
      title: hasPending ? '这笔签出当前不能继续' : '当前出航办理未通过核验',
      lines,
      next: `${e.next_step} ${who}`,
    }
  }
  if (e?.can_continue_signout) {
    const c = e.controlling_observation
    return {
      tone: 'pass',
      title: '海况核验通过，这笔签出可以继续',
      lines: [
        c
          ? `控制依据：${c.sampled_at} 采样、${c.recorded_at} 录入的已确认浪高 ${c.wave_height} < ${o.wave_limit_m}m。`
          : '核验通过。',
        '调度可签发开航许可、受理签出；实际出航时间仍以船长回执为准。',
      ],
      next: e.next_step,
    }
  }
  return {
    tone: 'info',
    title: '单据待核验',
    lines: [o.verdict_reason || '请先登记并确认航段环境观测，再执行复核。'],
    next: who,
  }
})

// ---------------- 展示辅助 ----------------

function statusTone(status: string): string {
  const map: Record<string, string> = {
    限航: 'bad',
    签出受理受阻: 'bad',
    许可已收回: 'bad',
    签出已驳回: 'bad',
    返航核实中: 'warn',
    在途许可拦截: 'warn',
    已延后: 'warn',
    签出待受理: 'warn',
    许可已签发: 'ok',
    签出已受理: 'ok',
    已出航: 'ok',
    已闭环: 'ok',
    复核通过: 'ok',
    限航待处理: 'bad',
    待复核: 'muted',
    船长回报在港: 'warn',
  }
  return map[status] ?? 'muted'
}

function seaVerdictTone(verdict?: string): string {
  if (verdict === '限航') return 'bad'
  if (verdict === '可出航') return 'ok'
  return 'warn'
}

function requestTone(status: string): string {
  return { 待受理: 'warn', 受理受阻: 'bad', 已受理: 'ok', 已驳回: 'bad' }[status] ?? 'muted'
}

function obsStatusTone(status: string): string {
  return { 已确认: 'ok', 待确认: 'warn', 草稿: 'muted', 已撤回: 'bad' }[status] ?? 'muted'
}

function todoTone(type: string): string {
  if (type.includes('收回') || type.includes('受阻') || type.includes('高浪') || type.includes('限航')) return 'bad'
  if (type.includes('返航') || type.includes('在途') || type.includes('延后')) return 'warn'
  return 'info'
}

function waveClass(wave: number): string {
  if (wave >= 2.0) return 'nr-danger-text'
  if (wave >= 1.5) return 'nr-warn-text'
  return 'nr-ok-text'
}

function controllingWaveNumber(o: NavOrder): number {
  const obs = o.observations.find((x) => x.obs_id === o.controlling_obs_id)
  if (obs) return obs.wave_height_m
  const confirmed = o.observations.filter((x) => x.status === '已确认')
  return confirmed.length ? confirmed[confirmed.length - 1].wave_height_m : 0
}

function controllingWave(o: NavOrder): string {
  const obs = o.observations.find((x) => x.obs_id === o.controlling_obs_id)
  if (obs) return obs.wave_height ?? `${obs.wave_height_m}m`
  const confirmed = o.observations.filter((x) => x.status === '已确认')
  return confirmed.length ? confirmed[confirmed.length - 1].wave_height ?? `${confirmed[confirmed.length - 1].wave_height_m}m` : '—'
}

function obsRole(o: NavObservation): string {
  const order = detail.value
  if (!order) return ''
  const e = order.evaluation
  if (o.status !== '已确认') return '待确认 · 暂不采信'
  if (e?.post_departure_observations.some((x) => x.obs_id === o.obs_id)) {
    return '出航后观测 · 不得追溯'
  }
  if (e?.ignored_other_area.some((x) => x.obs_id === o.obs_id) || o.monitor_area !== order.monitor_area) {
    return '其他监测区 · 不参与本航段'
  }
  if (e?.basis_observations.some((x) => x.obs_id === o.obs_id)) {
    return e.controlling_observation?.obs_id === o.obs_id ? '出航前已确认 · 本次依据（最新）' : '出航前已确认 · 参与复核'
  }
  return '—'
}

function obsRowClass(o: NavObservation): Record<string, boolean> {
  const role = obsRole(o)
  return {
    'nr-row-basis': role.includes('本次依据'),
    'nr-row-block': o.status === '已确认' && o.wave_height_m >= 2.0 && role.includes('本次依据'),
    'nr-row-excluded': role.includes('不追溯') || role.includes('不参与'),
    'nr-row-pending': o.status === '待确认',
  }
}

function queueSummary(q: QueuedDeparture): string {
  if (q.payload.report_type === 'in_port') return '仍在港未出航'
  return `实际出航 ${String(q.payload.actual_departure_at ?? '')}`
}

// ---------------- 数据加载 ----------------

async function refreshListsOnly(): Promise<void> {
  const [os, ts] = await Promise.all([
    listNavOrders().catch(() => [] as NavOrder[]),
    listNavTodos().catch(() => [] as NavTodo[]),
  ])
  orders.value = os
  todos.value = ts
}

async function loadDetail(): Promise<void> {
  if (!selectedNo.value) {
    detail.value = null
    return
  }
  try {
    detail.value = await getNavOrder(selectedNo.value)
  } catch (error) {
    errorMsg.value = error instanceof Error ? error.message : '复核单读取失败'
    detail.value = null
  }
}

async function refreshAll(): Promise<void> {
  await refreshListsOnly()
  await loadDetail()
}

async function selectOrder(no: string): Promise<void> {
  if (!no) return
  selectedNo.value = no
  retryInfo.value = null
  lookupResult.value = null
  errorMsg.value = ''
  const metaOrder = orders.value.find((o) => o.review_no === no)
  depTime.value = toDateTimeLocal(metaOrder?.planned_departure_at) || nowDateTimeLocal()
  await loadDetail()
}

onMounted(async () => {
  queue.value = loadDepartureQueue()
  cachedOrder.value = loadCachedReviewOrder()
  depTime.value = toDateTimeLocal('2026-12-05 19:00')
  try {
    meta.value = await fetchNavMeta()
  } catch {
    meta.value = null
  }
  try {
    await refreshAll()
    depTime.value = toDateTimeLocal(detail.value?.planned_departure_at) || depTime.value
  } catch (error) {
    errorMsg.value = error instanceof Error ? error.message : '限航复核数据加载失败'
  }
})

// ---------------- 动作执行 ----------------

function flashSuccess(message: string): void {
  successMsg.value = message
  window.setTimeout(() => {
    if (successMsg.value === message) successMsg.value = ''
  }, 6000)
}

async function runAction(key: string, fn: () => Promise<NavActionResult>): Promise<NavActionResult | null> {
  busy.value = key
  errorMsg.value = ''
  successMsg.value = ''
  try {
    const result = await fn()
    if (!result.ok) {
      errorMsg.value = result.message
      if (result.order) detail.value = result.order
      await refreshListsOnly()
      return result
    }
    flashSuccess(result.message || '操作已完成')
    if (result.order) detail.value = result.order
    await refreshListsOnly()
    if (!result.order) await loadDetail()
    return result
  } catch (error) {
    errorMsg.value = error instanceof Error ? error.message : '操作失败'
    return null
  } finally {
    busy.value = ''
  }
}

function doSync(): void {
  void runAction('sync', syncNav).then((res) => {
    if (res?.ok) void refreshAll()
  })
}

function doEvaluate(): void {
  void runAction('evaluate', () => evaluateNavOrder(selectedNo.value, { actor: meta.value?.duty_dispatcher || '周海峰' }))
}

function doIssuePermit(): void {
  void runAction('permit', () =>
    issueNavPermit(selectedNo.value, {
      actor: meta.value?.duty_dispatcher || '周海峰',
      reason: reasonInput.value,
    }),
  )
}

function doAccept(): void {
  const request = pendingRequest.value
  if (!request) return
  void runAction('accept', () =>
    acceptSignoutRequest(selectedNo.value, request.request_no, { actor: meta.value?.duty_dispatcher || '周海峰' }),
  )
}

function doRevoke(): void {
  void runAction('revoke', () =>
    revokeNavPermit(selectedNo.value, {
      actor: meta.value?.duty_dispatcher || '周海峰',
      reason: reasonInput.value || undefined,
    }),
  )
}

function doDelay(): void {
  void runAction('delay', () =>
    delayNavOrder(selectedNo.value, {
      actor: meta.value?.duty_dispatcher || '周海峰',
      reason: reasonInput.value || '海况达到 2.0m 限航阈值，调度办理延后',
    }),
  )
}

function doReturn(): void {
  void runAction('return', () =>
    confirmNavReturn(selectedNo.value, { actor: meta.value?.duty_dispatcher || '周海峰' }),
  )
}

function completeTodo(todo: NavTodo): void {
  void runAction(`todo-${todo.todo_no}`, () =>
    completeNavTodo(todo.todo_no, { result: '值班调度已核实并处理' }),
  )
}

function doConfirmObs(obs: NavObservation): void {
  void runAction(`obs-${obs.obs_id}`, () =>
    confirmNavObservation(obs.obs_id, { actor: meta.value?.duty_dispatcher || '周海峰' }),
  )
}

async function doLookup(): Promise<void> {
  const key = lookupKey.value.trim()
  if (!key) return
  errorMsg.value = ''
  try {
    lookupResult.value = await lookupSignout(key)
    if (!lookupResult.value.ok) errorMsg.value = lookupResult.value.message
  } catch (error) {
    lookupResult.value = { ok: false, message: error instanceof Error ? error.message : '查询失败' }
  }
}

async function doSubmitSignout(): Promise<void> {
  const clientRequestId = `CAP-SO-${Date.now()}`
  await runAction('signout', () =>
    createSignoutRequest(selectedNo.value, {
      client_request_id: clientRequestId,
      captain: detail.value?.船长,
      channel: '船载终端',
      note: '船长在出航窗口提交签出申请',
    }),
  )
}

async function doRetryDemo(): Promise<void> {
  const clientRequestId = `CAP-DEMO-${Date.now()}`
  busy.value = 'retry'
  errorMsg.value = ''
  try {
    const first = await createSignoutRequest(selectedNo.value, {
      client_request_id: clientRequestId,
      captain: detail.value?.船长,
      note: '首次提交，响应链路中断',
    })
    const second = await createSignoutRequest(selectedNo.value, {
      client_request_id: clientRequestId,
      captain: detail.value?.船长,
      note: '断线后携带同一请求ID重试',
    })
    retryInfo.value = { first, second }
    if (!first.ok) errorMsg.value = first.message
    else flashSuccess('断线重试演示完成：第二次请求命中并返回原申请')
    await refreshAll()
  } catch (error) {
    errorMsg.value = error instanceof Error ? error.message : '重试演示失败'
  } finally {
    busy.value = ''
  }
}

async function doDepartureReport(): Promise<void> {
  const order = detail.value
  if (!order) return
  const payload: Record<string, unknown> = {
    client_request_id: `DEP-${Date.now()}`,
    captain: order.船长,
    channel: depOffline.value ? '船载终端（离线补报）' : '船载终端',
  }
  if (depKind.value === 'in_port') {
    payload.report_type = 'in_port'
  } else {
    payload.report_type = 'departed'
    payload.actual_departure_at = (depTime.value || nowDateTimeLocal()).replace('T', ' ')
  }
  if (depOffline.value) {
    queue.value = [
      ...queue.value,
      {
        id: `Q-${Date.now()}`,
        reviewNo: order.review_no,
        payload,
        queuedAt: new Date().toISOString(),
      },
    ]
    saveDepartureQueue(queue.value)
    depOffline.value = false
    flashSuccess('已存入船端离线队列，联网后点击「联网重发队列」')
    return
  }
  await runAction('departure', () => reportDeparture(order.review_no, payload))
}

async function flushQueue(): Promise<void> {
  busy.value = 'flush'
  const remaining: QueuedDeparture[] = []
  let okCount = 0
  try {
    for (const item of queue.value) {
      try {
        const result = await reportDeparture(item.reviewNo, item.payload)
        if (result.ok) okCount += 1
        else {
          remaining.push(item)
          errorMsg.value = `${item.reviewNo} 重发失败：${result.message}`
        }
      } catch (error) {
        remaining.push(item)
        errorMsg.value = error instanceof Error ? error.message : '离线队列重发失败'
      }
    }
    queue.value = remaining
    saveDepartureQueue(queue.value)
    if (okCount) flashSuccess(`离线队列重发完成 ${okCount} 条，请求ID幂等未重复登记`)
    await refreshAll()
  } finally {
    busy.value = ''
  }
}

function removeQueue(id: string): void {
  queue.value = queue.value.filter((q) => q.id !== id)
  saveDepartureQueue(queue.value)
}

function cacheSelected(): void {
  if (!detail.value) return
  cacheReviewOrder(detail.value)
  cachedOrder.value = loadCachedReviewOrder()
  flashSuccess(`复核单 ${detail.value.review_no} 已缓存到船端，离线可凭此上报出航时间`)
}

// ---------------- 新建表单 ----------------

function openCreate(): void {
  createForm.value = {
    segment_no: '',
    segment_name: '',
    monitor_area: '',
    planned_departure_at: toDateTimeLocal('2026-12-05 19:00'),
    船名: '',
    船号: '',
    船长: '',
    作业类型: '',
    wave_limit_m: '2.0',
    duty_dispatcher: '周海峰',
  }
  showCreate.value = true
  errorMsg.value = ''
}

async function submitCreate(): Promise<void> {
  creating.value = true
  errorMsg.value = ''
  try {
    const form = createForm.value
    const values: Record<string, unknown> = {
      ...form,
      wave_limit_m: Number(form.wave_limit_m || 2.0),
      planned_departure_at: (form.planned_departure_at || '').replace('T', ' '),
    }
    const result = await createNavOrder(values)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    flashSuccess(result.message || '复核单已创建')
    await refreshAll()
    if (result.order?.review_no) await selectOrder(result.order.review_no)
  } catch (error) {
    errorMsg.value = error instanceof Error ? error.message : '创建复核单失败'
  } finally {
    creating.value = false
  }
}

function openObsModal(): void {
  if (!detail.value) return
  obsForm.value = {
    sampled_at: toDateTimeLocal(detail.value.planned_departure_at),
    recorded_at: nowDateTimeLocal(),
    wave_height_m: '',
    wind_level: '',
    recorder: '',
    status: '待确认',
    note: '',
  }
  showObs.value = true
}

async function submitObs(): Promise<void> {
  if (!detail.value) return
  errorMsg.value = ''
  try {
    const form = obsForm.value
    const result = await createNavObservation({
      segment_no: detail.value.segment_no,
      monitor_area: detail.value.monitor_area,
      sampled_at: (form.sampled_at || '').replace('T', ' '),
      recorded_at: (form.recorded_at || '').replace('T', ' '),
      wave_height_m: Number(form.wave_height_m),
      wind_level: form.wind_level,
      recorder: form.recorder,
      note: form.note,
      status: form.status,
    })
    if (!result.ok) throw new Error(result.message)
    showObs.value = false
    flashSuccess(result.message || '观测已登记')
    await refreshAll()
  } catch (error) {
    errorMsg.value = error instanceof Error ? error.message : '观测登记失败'
  }
}
</script>

<style scoped>
.nr-page {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.nr-head {
  margin: 0 0 4px;
}
.nr-alert {
  border-radius: 8px;
  padding: 10px 14px;
  font-size: 13px;
  border: 1px solid;
}
.nr-alert.error {
  background: #fef3f2;
  border-color: #fecdca;
  color: #b42318;
}
.nr-alert.success {
  background: #ecfdf3;
  border-color: #abefc6;
  color: #067647;
}
.nr-stats {
  margin-bottom: 0;
}
.nr-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.nr-chips-label {
  font-size: 13px;
  color: var(--muted);
  font-weight: 600;
}
.nr-chip {
  border: 1px solid var(--border);
  background: #fff;
  border-radius: 999px;
  padding: 6px 12px;
  font-size: 12.5px;
  cursor: pointer;
  color: #344e40;
}
.nr-chip:hover {
  border-color: var(--brand);
}
.nr-chip.active {
  background: var(--brand);
  border-color: var(--brand);
  color: #fff;
  font-weight: 700;
}
.nr-layout {
  display: grid;
  grid-template-columns: 330px minmax(0, 1fr);
  gap: 14px;
  align-items: start;
}
.nr-side {
  display: flex;
  flex-direction: column;
  gap: 14px;
  position: sticky;
  top: 12px;
  max-height: calc(100dvh - 24px);
  overflow-y: auto;
  padding-right: 2px;
}
.nr-main {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
}
.nr-panel {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 14px 16px;
}
.nr-panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
}
.nr-panel h3 {
  margin: 0;
  font-size: 16px;
}
.nr-panel h4 {
  margin: 0 0 10px;
  font-size: 14px;
  color: #192e27;
}
.nr-badge {
  background: #dce9cc;
  color: #163e32;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 700;
  padding: 2px 9px;
}
.nr-hint {
  font-size: 12px;
  color: var(--muted);
  margin: 6px 0;
  line-height: 1.6;
}
.nr-mono {
  font-family: 'IBM Plex Mono', ui-monospace, monospace;
  font-size: 12.5px;
  white-space: nowrap;
}
.nr-sub {
  font-size: 12px;
  color: var(--muted);
  line-height: 1.55;
}
.nr-empty {
  color: var(--muted);
  font-size: 13px;
  text-align: center;
  padding: 14px 0;
  list-style: none;
}
.nr-empty-detail {
  text-align: center;
  color: var(--muted);
  padding: 40px 0;
}
.nr-danger-text {
  color: #b42318;
}
.nr-warn-text {
  color: #b54708;
}
.nr-ok-text {
  color: #067647;
}
.nr-muted-text {
  color: var(--muted);
}

/* 待办 */
.nr-todo-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-height: 420px;
  overflow-y: auto;
}
.nr-todo {
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 10px 12px;
  background: #fbfdfb;
}
.nr-todo.done {
  opacity: 0.62;
  background: #f4f6f4;
}
.nr-todo-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 6px;
  margin-bottom: 6px;
}
.nr-todo-status {
  font-size: 12px;
  color: var(--muted);
  white-space: nowrap;
}
.nr-todo-title {
  margin: 0 0 6px;
  font-size: 13px;
  font-weight: 600;
  line-height: 1.5;
}
.nr-todo-meta,
.nr-todo-ref {
  margin: 2px 0;
  font-size: 12px;
  color: var(--muted);
}
.nr-todo-actions {
  display: flex;
  gap: 12px;
  margin-top: 6px;
}
.nr-tag {
  display: inline-block;
  border-radius: 4px;
  padding: 2px 8px;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
}
.nr-tag.ok {
  background: #d1fadf;
  color: #067647;
}
.nr-tag.warn {
  background: #fef0c7;
  color: #b54708;
}
.nr-tag.bad {
  background: #fecdca;
  color: #b42318;
}
.nr-tag.muted,
.nr-tag.info {
  background: #e9eef5;
  color: #475467;
}
.nr-status {
  display: inline-block;
  border-radius: 6px;
  padding: 2px 10px;
  font-size: 12.5px;
  font-weight: 700;
}
.nr-status.ok {
  background: #d1fadf;
  color: #067647;
}
.nr-status.warn {
  background: #fef0c7;
  color: #b54708;
}
.nr-status.bad {
  background: #fecdca;
  color: #b42318;
}
.nr-status.muted {
  background: #e9eef5;
  color: #475467;
}

/* 查询/队列 */
.nr-lookup {
  display: flex;
  gap: 8px;
}
.nr-lookup input {
  flex: 1;
  min-width: 0;
  border: 1px solid #9eafa4;
  border-radius: 6px;
  padding: 8px;
  font: inherit;
  font-size: 13px;
}
.nr-lookup-result {
  margin-top: 10px;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 8px 10px;
  font-size: 12.5px;
  background: #f8fafc;
}
.nr-lookup-result p {
  margin: 3px 0;
}
.nr-break {
  word-break: break-all;
}
.nr-cache-info {
  font-size: 12px;
  color: #067647;
  margin: 8px 0;
}
.nr-queue {
  list-style: none;
  margin: 8px 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.nr-queue li {
  display: flex;
  align-items: center;
  gap: 8px;
  border: 1px dashed var(--border);
  border-radius: 6px;
  padding: 6px 8px;
  font-size: 12px;
}
.nr-queue .nr-sub {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 列表行 */
.nr-order-table {
  cursor: pointer;
}
.nr-order-row {
  cursor: pointer;
}
.nr-order-row.active {
  background: #eef6ef;
  box-shadow: inset 3px 0 0 var(--brand);
}
.nr-order-row:hover {
  background: #f6f9f6;
}

/* 详情 */
.nr-detail {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.nr-detail-head {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  align-items: flex-start;
  flex-wrap: wrap;
}
.nr-detail-head h3 {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 19px;
  margin: 0 0 4px;
}
.nr-responsible {
  text-align: right;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 8px 14px;
  background: #f4f8f4;
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 170px;
}
.nr-resp-label {
  font-size: 12px;
  color: var(--muted);
}
.nr-responsible strong {
  font-size: 18px;
  color: #163e32;
}

.nr-verdict {
  border-radius: 12px;
  padding: 14px 16px;
  border: 1px solid;
}
.nr-verdict.block {
  background: #fef3f2;
  border-color: #fecdca;
}
.nr-verdict.revoked {
  background: #fffaeb;
  border-color: #fedf89;
}
.nr-verdict.return {
  background: #fff4ed;
  border-color: #f97066;
}
.nr-verdict.pass {
  background: #ecfdf3;
  border-color: #abefc6;
}
.nr-verdict.info {
  background: #f8fafc;
  border-color: var(--border);
}
.nr-verdict-title {
  font-size: 17px;
  font-weight: 800;
  margin-bottom: 6px;
}
.nr-verdict.block .nr-verdict-title {
  color: #b42318;
}
.nr-verdict.revoked .nr-verdict-title {
  color: #b54708;
}
.nr-verdict.return .nr-verdict-title {
  color: #b93815;
}
.nr-verdict.pass .nr-verdict-title {
  color: #067647;
}
.nr-verdict-lines {
  margin: 0;
  padding-left: 18px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 13px;
  line-height: 1.6;
}
.nr-verdict-next {
  margin-top: 8px;
  font-size: 12.5px;
  line-height: 1.6;
  border-top: 1px dashed rgb(0 0 0 / 12%);
  padding-top: 8px;
}

.nr-action-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.nr-reason {
  flex: 1;
  min-width: 220px;
  border: 1px solid #9eafa4;
  border-radius: 6px;
  padding: 8px 10px;
  font: inherit;
  font-size: 13px;
}

.nr-grid2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 14px;
}
.nr-subpanel {
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 12px 14px;
  background: #fcfdfc;
  min-width: 0;
}
.nr-subpanel-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 8px;
}
.nr-facts {
  display: grid;
  grid-template-columns: 132px minmax(0, 1fr);
  gap: 6px 10px;
  margin: 0;
}
.nr-facts dt {
  font-size: 12px;
  color: var(--muted);
}
.nr-facts dd {
  margin: 0;
  font-size: 13px;
  line-height: 1.5;
  word-break: break-word;
}
.nr-missing {
  color: #b42318;
  font-weight: 700;
}
.nr-standard {
  margin: 10px 0 0;
  font-size: 12px;
  line-height: 1.7;
  color: #344e40;
  background: #eef4ee;
  border-radius: 8px;
  padding: 8px 10px;
}
.nr-permit-line {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin: 0 0 6px;
  font-size: 14px;
  font-weight: 600;
}
.nr-revoke-reason {
  background: #fef3f2;
  border: 1px solid #fecdca;
  color: #b42318;
  border-radius: 8px;
  padding: 8px 10px;
  font-size: 12.5px;
  line-height: 1.6;
}
.nr-qual {
  margin: 8px 0 0;
  font-size: 13.5px;
}
.nr-request-list {
  list-style: none;
  margin: 0 0 10px;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.nr-request-list li {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 8px 10px;
  background: #fff;
}
.nr-request-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.nr-replay {
  font-size: 11.5px;
  color: #175849;
  background: #dce9cc;
  border-radius: 4px;
  padding: 1px 7px;
}
.nr-captain-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.nr-retry-box {
  border: 1px solid #abefc6;
  background: #ecfdf3;
  border-radius: 8px;
  padding: 8px 10px;
  font-size: 12.5px;
  margin-bottom: 10px;
}
.nr-retry-box p {
  margin: 3px 0;
}
.nr-dep-form {
  border-top: 1px dashed var(--border);
  padding-top: 10px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.nr-dep-form h5 {
  margin: 0;
  font-size: 13px;
}
.nr-form-row {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 13px;
}
.nr-form-row > span {
  width: 96px;
  color: var(--muted);
  flex-shrink: 0;
}
.nr-form-row select,
.nr-form-row input[type='datetime-local'] {
  flex: 1;
  min-width: 0;
  border: 1px solid #9eafa4;
  border-radius: 6px;
  padding: 7px 9px;
  font: inherit;
}
.nr-check-row {
  justify-content: flex-start;
}
.nr-check-row input {
  width: auto;
}
.nr-check-row span {
  width: auto;
}

/* 观测表 */
.nr-obs-table td {
  font-size: 12.5px;
}
.nr-role-cell {
  font-size: 12px;
  color: #344e40;
  min-width: 150px;
}
.nr-obs-table tr.nr-row-basis {
  background: #f0f7f1;
}
.nr-obs-table tr.nr-row-block {
  background: #fef3f2;
}
.nr-obs-table tr.nr-row-excluded {
  color: var(--muted);
  background: #f6f7f6;
}
.nr-obs-table tr.nr-row-pending {
  background: #fffaeb;
}

/* 核验清单 */
.nr-checks {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}
.nr-checks li {
  display: flex;
  gap: 10px;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 10px 12px;
  background: #fff;
}
.nr-checks li.ok {
  border-color: #abefc6;
  background: #f6fef9;
}
.nr-checks li.fail {
  border-color: #fecdca;
  background: #fff7f6;
}
.nr-check-icon {
  width: 22px;
  height: 22px;
  border-radius: 50%;
  display: inline-grid;
  place-items: center;
  font-weight: 800;
  flex-shrink: 0;
  background: #d1fadf;
  color: #067647;
}
.nr-checks li.fail .nr-check-icon {
  background: #fecdca;
  color: #b42318;
}
.nr-checks strong {
  font-size: 13px;
}
.nr-checks p {
  margin: 3px 0 0;
  font-size: 12px;
  color: var(--muted);
  line-height: 1.6;
}

/* 事件流水 */
.nr-events {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
}
.nr-events li {
  display: grid;
  grid-template-columns: 128px 132px 150px minmax(0, 1fr);
  gap: 10px;
  padding: 8px 0;
  border-bottom: 1px solid #f0f2f5;
  font-size: 12.5px;
  line-height: 1.6;
}
.nr-event-time {
  color: var(--muted);
}
.nr-event-type {
  font-weight: 700;
  color: var(--brand);
}
.nr-event-actor {
  color: #344e40;
}
.nr-event-detail {
  color: #475467;
}

/* 弹窗表单 */
.nr-modal {
  width: min(720px, 100%);
}
.nr-form-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px 14px;
}
.nr-span2 {
  grid-column: 1 / -1;
}

@media (max-width: 1200px) {
  .nr-layout {
    grid-template-columns: 1fr;
  }
  .nr-side {
    position: static;
    max-height: none;
    display: grid;
    grid-template-columns: 1fr 1fr;
    align-items: start;
  }
  .nr-side .nr-panel:first-child {
    grid-column: 1 / -1;
  }
}
@media (max-width: 720px) {
  .nr-grid2,
  .nr-checks,
  .nr-form-grid {
    grid-template-columns: 1fr;
  }
  .nr-events li {
    grid-template-columns: 1fr;
    gap: 2px;
  }
  .nr-responsible {
    text-align: left;
  }
  .nr-side {
    grid-template-columns: 1fr;
  }
}
</style>
