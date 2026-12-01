<template>
	<div class="nc-tower-work" :class="{ 'nc-tower-work--phone': phone }">
		<NcNoteCard v-if="error" type="error">{{ error }}</NcNoteCard>
		<NcLoadingIcon v-else-if="loading" :size="32" />
		<template v-else>
			<div v-if="!phone" class="nc-tower-work-header" :class="levelClass" :data-level="header.claude.level">
				<span class="nc-tower-work-slots">Slots {{ header.slotsText }}</span>
				<span class="nc-tower-work-meter">
					<span>Claude 5 h</span>
					<UsageBar :percent="fiveHourPercent" :warn="85" :crit="98" />
				</span>
				<span class="nc-tower-work-meter">
					<span>weekly</span>
					<UsageBar :percent="weeklyPercent" :warn="85" :crit="98" />
				</span>
				<span v-if="usageAgeText" class="nc-tower-work-usage-age">{{ usageAgeText }}</span>
				<span class="nc-tower-work-reset">resets {{ header.claude.resetText }}</span>
				<span class="nc-tower-work-age">data {{ ageLabel }}</span>
				<span v-for="(chip, index) in header.queueChips" :key="'queue-' + index" class="nc-tower-chip">{{ chip }}</span>
				<span v-if="freePanel.show" class="nc-tower-chip">{{ freePanel.freeLine }}</span>
				<span v-if="freePanel.show" class="nc-tower-chip">{{ freePanel.orText }}</span>
			</div>
			<p v-else class="nc-tower-work-header nc-tower-work-header--compact" :class="levelClass">{{ phoneHeader }}</p>

			<WorkUsagePanel :board="sourceBoard" :phone="phone" />

			<div class="nc-tower-work-queue-controls">
				<div v-for="queue in queues" :key="'controls-' + queue.id" class="nc-tower-work-queue" :data-queue="queue.id">
					<template v-if="queueControlState(queue) === 'running'">
						<span class="nc-tower-work-runner">Runner running</span>
						<button v-if="queue.paused !== true"
							type="button"
							data-verb="fu_queue_pause"
							:disabled="isPending('fu_queue_pause:' + queue.id)"
							@click="openPause(queue)">Pause</button>
					</template>
					<button v-else
						type="button"
						data-verb="fu_queue_resume"
						:disabled="isPending('fu_queue_resume:' + queue.id)"
						@click="openResume(queue)">Start runner</button>
					<p v-for="line in outcomesFor(queue.id, 'queue')" :key="line.scopeId" class="nc-tower-work-outcome">{{ line.text }}</p>
				</div>
			</div>

			<StatusBanner v-if="header.stale"
				level="crit"
				:count="1"
				:facts="[staleText]"
				@refresh="load" />

			<Section v-if="freePanel.show"
				id="work-free-lanes"
				title="Free lanes"
				:summary="freePanel.summary"
				:severity="freePanel.severity"
				:default-open="freePanel.defaultOpen"
				@refresh="load">
				<p class="nc-tower-work-free-summary">
					<span>{{ freePanel.freeLine }}</span>
					<span class="nc-tower-chip">{{ freePanel.orText }}</span>
					<span v-if="freePanel.cooldownLabel" class="nc-tower-chip nc-tower-chip--warn">{{ freePanel.cooldownLabel }}</span>
				</p>
				<div class="nc-tower-work-list">
					<article v-for="lane in freePanel.lanes" :key="lane.key" class="nc-tower-work-lane">
						<div class="nc-tower-work-lane__head">
							<span class="nc-tower-work-lane__id">{{ lane.id }}</span>
							<span v-if="lane.model" class="nc-tower-muted">{{ lane.model }}</span>
							<span class="nc-tower-chip" :data-badge="lane.badge">{{ lane.badge }}</span>
							<span v-if="lane.status" class="nc-tower-chip" :class="lane.statusClass" :data-status="lane.status">{{ lane.status }}</span>
							<span v-if="lane.job" class="nc-tower-work-lane__job">{{ lane.job }}</span>
						</div>
						<p v-if="lane.counts" class="nc-tower-muted nc-tower-work-lane__counts">{{ lane.counts }}</p>
					</article>
				</div>
				<p v-if="freePanel.catalog" class="nc-tower-work-catalog">catalog: +{{ freePanel.catalog.newCount }} new, <span class="nc-tower-warn">{{ freePanel.catalog.deadCount }} dead</span>, <span class="nc-tower-muted">{{ freePanel.catalog.disabledCount }} disabled</span>, {{ freePanel.catalog.proposedCount }} proposed<span v-if="freePanel.catalog.age"> · age {{ freePanel.catalog.age }}</span></p>
				<div v-if="freePanel.escalations.length">
					<h4 class="nc-tower-work-detail__title">Escalations</h4>
					<ul class="nc-tower-work-free-list">
						<li v-for="(row, index) in freePanel.escalations" :key="'esc-' + index">{{ row.id }} · {{ row.state }}</li>
					</ul>
				</div>
				<div v-if="freePanel.holds.length">
					<h4 class="nc-tower-work-detail__title">Holds</h4>
					<ul class="nc-tower-work-free-list">
						<li v-for="(row, index) in freePanel.holds" :key="'hold-' + index">{{ row.id }} · {{ row.state }}</li>
					</ul>
				</div>
				<p v-if="freePanel.digest" class="nc-tower-muted nc-tower-work-digest">{{ freePanel.digest }}</p>
			</Section>

			<div class="nc-tower-work-filters">
				<label class="nc-tower-work-filter">
					<input type="checkbox" v-model="filters.problemsOnly" />
					problems only
				</label>
				<label class="nc-tower-work-builder-label">
					Builder
					<select v-model="filters.builder" class="nc-tower-work-builder">
						<option value="">All builders</option>
						<option v-for="name in builders" :key="name" :value="name">{{ name }}</option>
					</select>
				</label>
			</div>

			<Section v-for="section in sectionList"
				:id="section.id"
				:key="section.id"
				:title="section.title"
				:summary="summaryFor(section.name)"
				:severity="section.severity"
				:default-open="section.defaultOpen"
				@refresh="load">
				<template v-if="section.name === 'needsSarge'">
					<article v-for="ask in sections.needsSarge" :key="ask.id || ask.question" class="nc-tower-work-ask">
						<p class="nc-tower-work-ask__question">{{ ask.question }}</p>
						<ol v-if="ask.options.length" class="nc-tower-work-ask__options">
							<li v-for="(option, index) in ask.options" :key="(ask.id || 'ask') + '-' + index">
								<span v-if="index === 0 && ask.rec">Rec: </span>{{ option }}
							</li>
						</ol>
						<p v-if="ask.askedAt" class="nc-tower-muted">{{ ask.askedAt }}</p>
						<div class="nc-tower-work-actions">
							<button type="button"
								data-verb="answer_needs_sarge"
								:disabled="isPending('answer:' + ask.id)"
								@click="openAnswer(ask)">Answer</button>
						</div>
						<p v-for="line in outcomesFor(ask.id, 'ask')" :key="line.scopeId" class="nc-tower-work-outcome">{{ line.text }}</p>
					</article>
				</template>
				<template v-else>
					<div v-if="section.name === 'queued'" class="nc-tower-work-orders">
						<div v-for="queue in queuesWithRows" :key="'order-' + queue.id" class="nc-tower-work-order" :data-queue="queue.id">
							<ol>
								<li v-for="entry in orderRows(queue)"
									:key="queue.id + '-' + entry.id"
									class="nc-tower-work-order__row"
									:data-id="entry.id"
									:data-started="rowStarted(entry) ? 'true' : 'false'"
									:draggable="rowStarted(entry) ? 'false' : 'true'"
									@dragstart="onDragStart(queue, entry, $event)"
									@dragover.prevent
									@drop.prevent="onDrop(queue, entry)">
									<span>{{ entry.title || entry.id }}</span>
									<button type="button"
										:disabled="rowStarted(entry) || waitingIndex(queue, entry.id) <= 0"
										@click="onStep(queue, entry.id, -1)">Up</button>
									<button type="button"
										:disabled="rowStarted(entry) || waitingIndex(queue, entry.id) < 0 || waitingIndex(queue, entry.id) >= draftIds(queue).length - 1"
										@click="onStep(queue, entry.id, 1)">Down</button>
								</li>
							</ol>
							<button type="button"
								data-verb="reorder_queue"
								:disabled="isPending('reorder:' + queue.id)"
								@click="openReorder(queue)">Save order</button>
						</div>
					</div>
					<div class="nc-tower-work-list">
						<article v-for="row in rowsFor(section.name)" :key="row.id" class="nc-tower-work-card">
							<div class="nc-tower-work-card__head">
								<h3 class="nc-tower-work-card__title">{{ row.title }}</h3>
								<span class="nc-tower-chip nc-tower-work-stage" :class="row.stageClass">{{ row.stageLabel }}</span>
							</div>
							<p v-if="row.builderLine" class="nc-tower-work-builder-line">{{ row.builderLine }}</p>
							<p v-if="row.branch" class="nc-tower-work-branch">{{ row.branch }}</p>
							<p v-if="row.why" class="nc-tower-work-why">{{ row.why }}</p>
							<div class="nc-tower-work-percent" :class="percentClass(row)">
								<div class="nc-tower-work-percent__track"
									role="progressbar"
									:aria-label="progressName(row)"
									:aria-valuenow="barNumber(row)"
									aria-valuemin="0"
									aria-valuemax="100">
									<div class="nc-tower-work-percent__fill" :style="{ width: barWidth(row) }" />
								</div>
								<span class="nc-tower-work-percent__label">{{ percentLabel(row) }}</span>
								<span v-if="row.claimedUnverified > 0" class="nc-tower-work-claimed">{{ row.claimedUnverified }} claimed</span>
							</div>
							<p v-if="row.now" class="nc-tower-work-now">Now: {{ row.now }}</p>
							<p class="nc-tower-work-elapsed">{{ row.elapsedText }}</p>
							<p v-if="row.verdict" class="nc-tower-work-verdict">{{ row.verdict }}</p>
							<p v-if="row.queueText" class="nc-tower-work-queue">{{ row.queueText }}</p>
							<div class="nc-tower-work-actions">
								<button v-for="action in actionsFor(row, section.name)"
									:key="action.scopeId"
									type="button"
									:data-verb="action.verb"
									:disabled="isPending(action.scopeId)"
									@click="onAction(action, row)">{{ action.label }}</button>
								<button v-if="showUndo(row.id)"
									type="button"
									class="nc-tower-work-undo"
									:disabled="isPending('undo:' + row.id)"
									@click="undoAck(row.id)">Undo</button>
							</div>
							<p v-for="line in outcomesFor(row.id, 'item')" :key="line.scopeId" class="nc-tower-work-outcome">{{ line.text }}</p>
							<button type="button"
								class="nc-tower-work-details"
								:aria-expanded="isOpen(row.id) ? 'true' : 'false'"
								@click="toggleDetails(row.id)">
								<NcTowerIcon :name="isOpen(row.id) ? 'chevron-down' : 'chevron-right'" :size="16" />
								{{ isOpen(row.id) ? 'Hide details' : 'Details' }}
							</button>
							<div v-if="isOpen(row.id)" class="nc-tower-work-detail">
								<h4 class="nc-tower-work-detail__title">Timeline</h4>
								<ol class="nc-tower-work-attempts">
									<li v-for="(attempt, index) in row.attempts" :key="row.id + '-a-' + index">{{ attemptLine(attempt) }}</li>
								</ol>
								<h4 class="nc-tower-work-detail__title">Checklist</h4>
								<ul class="nc-tower-work-checks">
									<li v-for="(check, index) in row.checklist"
										:key="row.id + '-c-' + index"
										class="nc-tower-work-check"
										:data-state="stateOf(check)">
										<SeverityDot :level="stateLevel(stateOf(check))" />
										<span class="nc-tower-work-check__state">{{ stateOf(check) }}</span>
										<span class="nc-tower-work-check__label">{{ check.label }}</span>
										<a v-if="commitHref(row, check)"
											class="nc-tower-work-commit"
											:href="commitHref(row, check)"
											rel="noopener noreferrer"
											target="_blank">{{ check.commit }}</a>
										<span v-else-if="check.commit" class="nc-tower-work-commit-text">{{ check.commit }}</span>
									</li>
								</ul>
							</div>
						</article>
					</div>
					<button v-if="section.name === 'queued' && queuedMore"
						type="button"
						class="nc-tower-work-show-all"
						@click="showAllQueued = true">show all</button>
				</template>
			</Section>
		</template>
		<WorkControlDialog v-if="dialog"
			:key="dialog.scopeId"
			v-bind="dialog"
			:open="true"
			:phone="phone"
			:pending="isPending(dialog.scopeId)"
			@cancel="closeDialog"
			@confirm="submitDialog"
			@field="onDialogField" />
	</div>
</template>

<script>
import NcLoadingIcon from '@nextcloud/vue/dist/Components/NcLoadingIcon.js'
import NcNoteCard from '@nextcloud/vue/dist/Components/NcNoteCard.js'
import NcTowerIcon from '../components/NcTowerIcon.vue'
import Section from '../components/Section.vue'
import SeverityDot from '../components/SeverityDot.vue'
import StatusBanner from '../components/StatusBanner.vue'
import UsageBar from '../components/UsageBar.vue'
import WorkControlDialog from '../components/WorkControlDialog.vue'
import WorkUsagePanel from '../components/WorkUsagePanel.vue'
import Poller from '../services/poll.js'
import {
	BUILDER_OPTIONS,
	GRADE_SCALE,
	builderIdOf,
	canStopStage,
	deployPhrase,
	deployVersion,
	formatOutcome,
	moveWaitingId,
	newIdempotencyKey,
	orderLines,
	pauseMessage,
	pollCommand,
	queueControlState,
	requestCommand,
	resumeMessage,
	rowSecurity,
	rowStarted,
	stepWaitingId,
	targetUsageText,
} from '../services/workboardCommands.js'
import {
	buildSections,
	checklistRowState,
	commitUrl,
	fetchBoard,
	headerInfo,
} from '../services/workboard.js'

const FILTER_KEY = 'nc-tower-work-filters-v1'
const DEFAULT_REPO = 'nc-tower'
const POLL_MS = 30000

const STATE_LEVEL = {
	done: 'ok',
	claimed: 'warn',
	pending: 'idle',
	dropped: 'crit',
}

/**
 * @return {{problemsOnly: boolean, builder: string}}
 */
function readFilters() {
	try {
		const raw = JSON.parse(window.localStorage.getItem(FILTER_KEY) || '')
		if (!raw || typeof raw !== 'object') {
			return { problemsOnly: false, builder: '' }
		}
		return {
			problemsOnly: raw.problemsOnly === true,
			builder: typeof raw.builder === 'string' ? raw.builder : '',
		}
	} catch (error) {
		return { problemsOnly: false, builder: '' }
	}
}

/**
 * @param {{problemsOnly: boolean, builder: string}} value
 */
function writeFilters(value) {
	try {
		window.localStorage.setItem(FILTER_KEY, JSON.stringify({
			problemsOnly: value.problemsOnly === true,
			builder: typeof value.builder === 'string' ? value.builder : '',
		}))
	} catch (error) {
		// Private mode keeps the choice for this page view only.
	}
}

const FREE_HOT = new Set(['building', 'reviewing', 'disabled', 'dead'])
const FREE_WARN = new Set(['disabled', 'dead', 'cooldown', 'day-capped'])

/**
 * Finite quota or duration. A boolean is not a number.
 *
 * @param {*} value
 * @return {number|null}
 */
function finiteNumber(value) {
	if (typeof value === 'boolean' || value == null || value === '') {
		return null
	}
	const n = typeof value === 'number' ? value : Number(value)
	return Number.isFinite(n) ? n : null
}

/**
 * @param {...*} values
 * @return {string}
 */
function firstText(...values) {
	for (const value of values) {
		if (typeof value === 'string' && value.trim()) {
			return value.trim()
		}
	}
	return ''
}

/**
 * ftq treats a missing enabled key as on. An explicit false or null is off.
 *
 * @param {object} lane
 * @return {boolean}
 */
function laneIsEnabled(lane) {
	if (!Object.prototype.hasOwnProperty.call(lane, 'enabled')) {
		return true
	}
	return lane.enabled === true
}

/**
 * @param {*} status
 * @return {string}
 */
function laneStatus(status) {
	return typeof status === 'string' ? status.trim().toLowerCase() : ''
}

/**
 * Short model name. Drops a leading "<provider>/" prefix when the lane names one.
 *
 * @param {*} model
 * @param {*} provider
 * @return {string}
 */
function shortModel(model, provider) {
	if (typeof model !== 'string') {
		return ''
	}
	let text = model.trim()
	const prov = typeof provider === 'string' ? provider.trim() : ''
	if (prov && text.toLowerCase().startsWith(`${prov.toLowerCase()}/`)) {
		text = text.slice(prov.length + 1)
	}
	return text
}

/**
 * @param {number} seconds
 * @return {string}
 */
function formatSpan(seconds) {
	const s = Math.max(0, Math.round(seconds))
	if (s >= 86400) {
		const days = Math.floor(s / 86400)
		const hours = Math.round((s % 86400) / 3600)
		return hours > 0 ? `${days}d ${hours}h` : `${days}d`
	}
	if (s >= 3600) {
		const hours = Math.floor(s / 3600)
		const minutes = Math.round((s % 3600) / 60)
		return minutes > 0 ? `${hours}h ${minutes}m` : `${hours}h`
	}
	if (s >= 60) {
		return `${Math.round(s / 60)}m`
	}
	return `${s}s`
}

/**
 * @param {*} value
 * @return {number}
 */
function listCount(value) {
	if (Array.isArray(value)) {
		return value.length
	}
	const n = finiteNumber(value)
	if (n == null || n < 0) {
		return 0
	}
	return Math.round(n)
}

/**
 * Today's counts. A lane with only zeros stays quiet.
 *
 * @param {object} lane
 * @return {string}
 */
function countLine(lane) {
	const specs = [
		['built', 'built'],
		['failed', 'failed'],
		['gate_pass', 'gate pass'],
		['gate_fix', 'fix'],
	]
	const parts = []
	let any = false
	for (const [key, label] of specs) {
		if (!Object.prototype.hasOwnProperty.call(lane, key)) {
			continue
		}
		const n = finiteNumber(lane[key])
		if (n == null || n < 0) {
			continue
		}
		const shown = Math.round(n)
		if (shown > 0) {
			any = true
		}
		parts.push(`${shown} ${label}`)
	}
	return any ? parts.join(' · ') : ''
}

/**
 * @param {*} value
 * @return {Array<{id: string, state: string}>}
 */
function pairList(value) {
	if (!Array.isArray(value)) {
		return []
	}
	const out = []
	for (const row of value) {
		if (!row || typeof row !== 'object' || Array.isArray(row)) {
			continue
		}
		const id = typeof row.id === 'string' ? row.id.trim() : ''
		const state = typeof row.state === 'string' ? row.state.trim() : ''
		if (!id && !state) {
			continue
		}
		out.push({ id, state })
	}
	return out
}

/**
 * Cooldowns whose remaining_s is greater than 0. Names render as "nvidia 4m".
 *
 * @param {*} list
 * @return {string}
 */
function cooldownText(list) {
	if (!Array.isArray(list)) {
		return ''
	}
	const names = []
	let count = 0
	for (const row of list) {
		if (!row || typeof row !== 'object' || Array.isArray(row)) {
			continue
		}
		const remaining = finiteNumber(row.remaining_s)
		if (remaining == null || remaining <= 0) {
			continue
		}
		count += 1
		const name = firstText(row.id, row.provider, row.name)
		if (name) {
			names.push(`${name} ${formatSpan(remaining)}`)
		}
	}
	if (!count) {
		return ''
	}
	const head = count === 1 ? '1 cooldown' : `${count} cooldowns`
	return names.length ? `${head} · ${names.join(' · ')}` : head
}

/**
 * @param {*} digest
 * @return {string}
 */
function digestLine(digest) {
	if (typeof digest === 'string') {
		return digest.trim()
	}
	if (!digest || typeof digest !== 'object' || Array.isArray(digest)) {
		return ''
	}
	const line = typeof digest.line === 'string' ? digest.line.trim() : ''
	const at = typeof digest.at === 'string' ? digest.at.trim() : ''
	if (line && at) {
		return `${line} · ${at}`
	}
	return line || at
}

/**
 * @param {*} catalog
 * @return {object|null}
 */
function catalogView(catalog) {
	if (!catalog || typeof catalog !== 'object' || Array.isArray(catalog)) {
		return null
	}
	const age = finiteNumber(catalog.age_s)
	return {
		newCount: listCount(catalog.new),
		deadCount: listCount(catalog.dead),
		disabledCount: listCount(catalog.disabled),
		proposedCount: listCount(catalog.proposed),
		age: age == null ? '' : formatSpan(Math.max(0, age)),
	}
}

/**
 * Read-only free-tier panel. The busy/total/OR line is the FT4 header chip.
 * A missing freetier object hides the section. No start or stop controls.
 *
 * @param {object|null} board
 * @param {object} [header] headerInfo() result
 * @return {object}
 */
function buildFreePanel(board, header) {
	const empty = {
		show: false,
		freeLine: '',
		orText: '',
		summary: '',
		cooldownLabel: '',
		lanes: [],
		catalog: null,
		escalations: [],
		holds: [],
		digest: '',
		severity: 'ok',
		defaultOpen: true,
	}
	const ft = board && board.freetier
	if (!ft || typeof ft !== 'object' || Array.isArray(ft)) {
		return empty
	}
	const orRemaining = finiteNumber(ft.or_remaining)
	const orLimit = finiteNumber(ft.or_limit)
	const fallbackOr = orRemaining == null || orLimit == null
		? 'OR —'
		: `OR ${orRemaining}/${orLimit}`

	let laneBusy = 0
	let laneTotal = 0
	let hotLane = false
	const lanes = []
	const rawLanes = Array.isArray(ft.lanes) ? ft.lanes : []
	rawLanes.forEach((lane, index) => {
		if (!lane || typeof lane !== 'object' || Array.isArray(lane)) {
			return
		}
		const status = laneStatus(lane.status)
		if (laneIsEnabled(lane)) {
			laneTotal += 1
		}
		if (status === 'building' || status === 'reviewing') {
			laneBusy += 1
		}
		if (FREE_HOT.has(status)) {
			hotLane = true
		}
		const id = firstText(lane.id, lane.lane)
		if (!id) {
			return
		}
		const trial = lane.trial === true
		lanes.push({
			key: `${id}-${index}`,
			id,
			model: shortModel(lane.model, lane.provider),
			badge: trial ? 'trial' : 'promoted',
			status,
			statusClass: FREE_WARN.has(status) ? 'nc-tower-chip--warn' : '',
			job: typeof lane.job === 'string' ? lane.job.trim() : '',
			counts: countLine(lane),
		})
	})

	const headerLine = header && typeof header.freeLine === 'string' ? header.freeLine : ''
	const headerOr = header && typeof header.orText === 'string' ? header.orText : ''
	const freeLine = headerLine || `Free ${laneBusy}/${laneTotal} busy · ${fallbackOr}`
	const orText = headerOr || fallbackOr
	const cooling = cooldownText(ft.cooldowns)
	const summary = cooling ? `${freeLine} · ${cooling}` : freeLine
	const catalog = catalogView(ft.catalog)
	const escalations = pairList(ft.escalations)
	const holds = pairList(ft.holds)
	const catalogHot = catalog != null && (catalog.deadCount > 0 || catalog.disabledCount > 0)
	const attention = hotLane || catalogHot || escalations.length > 0 || holds.length > 0
	const warn = lanes.some((lane) => lane.status === 'disabled' || lane.status === 'dead')
		|| catalogHot
		|| escalations.length > 0
		|| holds.length > 0

	return {
		show: true,
		freeLine,
		orText,
		summary,
		cooldownLabel: cooling,
		lanes,
		catalog,
		escalations,
		holds,
		digest: digestLine(ft.digest),
		severity: warn ? 'warn' : 'ok',
		// Building, reviewing, disabled, or dead lanes, plus escalations and holds, start open.
		defaultOpen: attention,
	}
}

/**
 * Work board. Polls the schema-1 view-model every 30 seconds.
 * Controls only request a command. The runner re-checks before it runs one.
 * Dialog drafts and pending flags are keyed by item id (trap 8).
 */
export default {
	name: 'Work',
	components: {
		NcLoadingIcon,
		NcNoteCard,
		NcTowerIcon,
		Section,
		SeverityDot,
		StatusBanner,
		UsageBar,
		WorkControlDialog,
		WorkUsagePanel,
	},
	data() {
		return {
			loading: true,
			error: '',
			board: null,
			phone: typeof window !== 'undefined' && window.innerWidth < 600,
			showAllQueued: false,
			openDetails: {},
			filters: readFilters(),
			dialog: null,
			outcomes: {},
			pending: {},
			orderDrafts: {},
			dragId: '',
			dragQueue: '',
		}
	},
	computed: {
		header() {
			return headerInfo(this.board, Date.now())
		},
		freePanel() {
			return buildFreePanel(this.sourceBoard, this.header)
		},
		sections() {
			return buildSections(this.board, Date.now())
		},
		sourceBoard() {
			const board = this.board
			if (!board || typeof board !== 'object' || Array.isArray(board)) {
				return null
			}
			if (Array.isArray(board.items) || board.schema != null || board.generated_at != null || board.slots != null) {
				return board
			}
			if (board.data && typeof board.data === 'object' && !Array.isArray(board.data)) {
				return board.data
			}
			return board
		},
		levelClass() {
			const level = this.header.claude.level
			return level ? `nc-tower-work-level--${level}` : 'nc-tower-work-level--none'
		},
		fiveHourPercent() {
			return this.fractionPercent(this.header.claude.fiveHour)
		},
		weeklyPercent() {
			return this.fractionPercent(this.header.claude.sevenDay)
		},
		/**
		 * Claude usage age from the view-model. Empty when the field is missing
		 * so the header does not invent a stamp.
		 *
		 * @return {string}
		 */
		usageAgeText() {
			const claude = this.header && this.header.claude
			const text = claude && typeof claude.ageText === 'string' ? claude.ageText.trim() : ''
			if (!text || text === '—') {
				return ''
			}
			return text
		},
		ageLabel() {
			if (this.header.dataAgeS == null) {
				return '—'
			}
			return `${this.header.dataAgeS} s old`
		},
		phoneHeader() {
			const weekly = this.header.claude.sevenDay == null
				? '—'
				: `${Math.round(this.header.claude.sevenDay * 100)}%`
			const base = `Slots ${this.header.slotsText} · Claude wk ${weekly} · ${this.header.problemCount} problems`
			if (!this.freePanel.show) {
				return base
			}
			return `${base} · ${this.freePanel.freeLine}`
		},
		staleText() {
			const age = this.header.dataAgeS == null ? 'unknown age' : `${this.header.dataAgeS} s old`
			return `stale: board data is ${age}`
		},
		builders() {
			const names = new Set()
			for (const name of ['problems', 'active', 'queued', 'done']) {
				for (const row of this.sections[name]) {
					if (row.builderLine) {
						names.add(row.builderLine)
					}
				}
			}
			return [...names].sort()
		},
		queuedMore() {
			return this.filtered('queued').length > 5 && !this.showAllQueued
		},
		queues() {
			const board = this.sourceBoard
			if (!board || !Array.isArray(board.queues)) {
				return []
			}
			return board.queues.filter((queue) => queue && typeof queue.id === 'string' && queue.id)
		},
		queuesWithRows() {
			return this.queues.filter((queue) => Array.isArray(queue.rows))
		},
		sectionList() {
			return [
				{
					id: 'work-needs',
					name: 'needsSarge',
					title: 'Needs Sarge',
					severity: this.sections.needsSarge.length ? 'warn' : 'ok',
					defaultOpen: true,
				},
				{
					id: 'work-problems',
					name: 'problems',
					title: 'Problems',
					severity: this.filtered('problems').length ? 'crit' : 'ok',
					defaultOpen: true,
				},
				{
					id: 'work-active',
					name: 'active',
					title: 'Active',
					severity: 'ok',
					defaultOpen: true,
				},
				{
					id: 'work-queued',
					name: 'queued',
					title: 'Queued',
					severity: 'ok',
					defaultOpen: !this.phone,
				},
				{
					id: 'work-done',
					name: 'done',
					title: 'Done today',
					severity: 'ok',
					defaultOpen: false,
				},
			].filter((section) => {
				const rows = this.sections[section.name]
				return Array.isArray(rows) && rows.length > 0
			})
		},
	},
	watch: {
		filters: {
			deep: true,
			handler(value) {
				writeFilters(value)
			},
		},
	},
	created() {
		this.poller = new Poller()
		this.poller.add('board', () => this.load(), POLL_MS)
		this.poller.start()
	},
	mounted() {
		this.onResize = () => {
			this.phone = window.innerWidth < 600
		}
		window.addEventListener('resize', this.onResize)
	},
	beforeDestroy() {
		window.removeEventListener('resize', this.onResize)
		if (this.poller) {
			this.poller.stop()
		}
	},
	methods: {
		/**
		 * @param {number|null} value fraction 0..1
		 * @return {number} 0..100
		 */
		fractionPercent(value) {
			const n = Number(value)
			if (!Number.isFinite(n)) {
				return 0
			}
			return Math.max(0, Math.min(100, n * 100))
		},
		async load() {
			try {
				const body = await fetchBoard()
				if (this._isDestroyed) {
					return
				}
				this.board = body
				this.error = ''
				this.$emit('problem-count', headerInfo(body, Date.now()).problemCount)
			} catch (err) {
				if (this._isDestroyed) {
					return
				}
				this.error = err && err.message ? err.message : 'Could not load the work board'
				this.$emit('problem-count', 0)
			} finally {
				if (!this._isDestroyed) {
					this.loading = false
				}
			}
		},
		/**
		 * @param {string} name section key
		 * @return {Array<object>}
		 */
		filtered(name) {
			let rows = this.sections[name] || []
			if (name !== 'needsSarge' && this.filters.builder) {
				rows = rows.filter((row) => row.builderLine === this.filters.builder)
			}
			if (this.filters.problemsOnly && name !== 'problems' && name !== 'needsSarge') {
				return []
			}
			return rows
		},
		/**
		 * @param {string} name section key
		 * @return {Array<object>}
		 */
		rowsFor(name) {
			const rows = this.filtered(name)
			if (name === 'queued' && !this.showAllQueued) {
				return rows.slice(0, 5)
			}
			return rows
		},
		/**
		 * @param {string} name section key
		 * @return {string}
		 */
		summaryFor(name) {
			if (name === 'needsSarge') {
				return String(this.sections.needsSarge.length)
			}
			const count = this.filtered(name).length
			if (name === 'queued' && count > 5 && !this.showAllQueued) {
				return `${count} · showing 5`
			}
			return String(count)
		},
		/**
		 * @param {string} id card id
		 * @return {boolean}
		 */
		isOpen(id) {
			return this.openDetails[id] === true
		},
		/**
		 * @param {string} id card id
		 */
		toggleDetails(id) {
			this.$set(this.openDetails, id, !this.openDetails[id])
		},
		/**
		 * @param {object} row card
		 * @return {string}
		 */
		percentClass(row) {
			return row.percentKind === 'verified'
				? 'nc-tower-work-percent--verified'
				: 'nc-tower-work-percent--est'
		},
		/**
		 * @param {object} row card
		 * @return {number}
		 */
		barNumber(row) {
			const n = Number(row.percent)
			if (!Number.isFinite(n)) {
				return 0
			}
			return Math.max(0, Math.min(100, Math.round(n)))
		},
		/**
		 * @param {object} row card
		 * @return {string}
		 */
		barWidth(row) {
			return `${this.barNumber(row)}%`
		},
		/**
		 * @param {object} row card
		 * @return {string}
		 */
		percentLabel(row) {
			const n = Number(row.percent)
			const body = Number.isFinite(n) ? `${Math.round(n)}%` : '—'
			if (row.percentKind === 'est') {
				return `~${body} est.`
			}
			return body
		},
		/**
		 * Accessible name for the percent track: the card title plus its label.
		 *
		 * @param {object} row card
		 * @return {string}
		 */
		progressName(row) {
			const title = row && typeof row.title === 'string' ? row.title.trim() : ''
			const label = this.percentLabel(row)
			return title ? `${title}, ${label}` : label
		},
		/**
		 * @param {object} attempt
		 * @return {string}
		 */
		attemptLine(attempt) {
			if (!attempt || typeof attempt !== 'object') {
				return ''
			}
			const parts = []
			if (attempt.kind) {
				parts.push(String(attempt.kind))
			}
			if (attempt.n != null && attempt.n !== '') {
				parts.push(String(attempt.n))
			}
			if (attempt.status) {
				parts.push(String(attempt.status))
			}
			if (attempt.verdict) {
				parts.push(String(attempt.verdict))
			}
			if (attempt.ended_at) {
				parts.push(String(attempt.ended_at))
			}
			return parts.join(' · ')
		},
		/**
		 * @param {object} check checklist entry
		 * @return {string}
		 */
		stateOf(check) {
			return checklistRowState(check)
		},
		/**
		 * @param {string} state
		 * @return {string}
		 */
		stateLevel(state) {
			return STATE_LEVEL[state] || 'idle'
		},
		/**
		 * @param {object} row card
		 * @return {string}
		 */
		repoFor(row) {
			const board = this.sourceBoard
			const items = board && Array.isArray(board.items) ? board.items : []
			const src = items.find((item) => item && item.id === row.id)
			if (src && typeof src.repo === 'string' && src.repo) {
				return src.repo
			}
			if (board && typeof board.repo === 'string' && board.repo) {
				return board.repo
			}
			return DEFAULT_REPO
		},
		/**
		 * @param {object} row card
		 * @param {object} check checklist entry
		 * @return {string|null}
		 */
		commitHref(row, check) {
			const hash = check && typeof check.commit === 'string' ? check.commit : ''
			return commitUrl(hash, this.repoFor(row))
		},
		queueControlState,
		rowStarted,
		/**
		 * @param {string} scopeId
		 * @return {boolean}
		 */
		isPending(scopeId) {
			return this.pending[scopeId] === true
		},
		/**
		 * @param {string} id item, ask, or queue id
		 * @return {Array<object>}
		 */
		outcomesFor(id, bucket) {
			const lines = []
			for (const key of Object.keys(this.outcomes)) {
				const line = this.outcomes[key]
				if (line && line.itemId === id && line.bucket === bucket) {
					lines.push(line)
				}
			}
			return lines
		},
		/**
		 * @param {string} id
		 * @return {object|null}
		 */
		rawItem(id) {
			const board = this.sourceBoard
			const items = board && Array.isArray(board.items) ? board.items : []
			return items.find((item) => item && item.id === id) || null
		},
		/**
		 * @param {object} row card
		 * @param {string} sectionName
		 * @return {Array<object>}
		 */
		actionsFor(row, sectionName) {
			const item = this.rawItem(row.id) || {}
			const stage = typeof item.stage === 'string' ? item.stage : ''
			const actions = []
			if (sectionName === 'problems') {
				actions.push({ verb: 'ack_problem', label: 'Acknowledge', scopeId: `ack:${row.id}` })
			}
			if (canStopStage(stage)) {
				actions.push({ verb: 'stop_job', label: 'Stop', scopeId: `stop:${row.id}` })
			}
			if (sectionName !== 'queued') {
				actions.push({ verb: 'mark_grade', label: 'Mark grade', scopeId: `grade:${row.id}` })
				actions.push({ verb: 'requeue_findings', label: 'Requeue', scopeId: `requeue:${row.id}` })
			}
			if (stage === 'queued' || stage === 'held') {
				actions.push({ verb: 'move_builder', label: 'Move builder', scopeId: `move:${row.id}` })
			}
			if (deployVersion(item)) {
				actions.push({ verb: 'approve_deploy', label: 'Approve deploy', scopeId: `deploy:${row.id}` })
			}
			return actions
		},
		/**
		 * @param {string} id
		 * @return {boolean}
		 */
		showUndo(id) {
			const line = this.outcomes[`ack:${id}`]
			return Boolean(line && (line.state === 'requested' || line.state === 'done'))
		},
		/**
		 * @param {object} queue
		 * @return {Array<string>}
		 */
		baselineIds(queue) {
			if (!queue || !Array.isArray(queue.rows)) {
				return []
			}
			return queue.rows.filter((row) => row && row.id && !rowStarted(row)).map((row) => row.id)
		},
		/**
		 * Draft order for this queue only. A refresh that changes the waiting
		 * set drops the draft instead of applying it to a different row set.
		 *
		 * @param {object} queue
		 * @return {Array<string>}
		 */
		draftIds(queue) {
			const base = this.baselineIds(queue)
			const draft = this.orderDrafts[queue.id]
			if (!Array.isArray(draft)) {
				return base
			}
			if (draft.length !== base.length || draft.some((id) => !base.includes(id))) {
				return base
			}
			return draft
		},
		/**
		 * @param {object} queue
		 * @param {string} id
		 * @return {number}
		 */
		waitingIndex(queue, id) {
			return this.draftIds(queue).indexOf(id)
		},
		/**
		 * @param {object} queue
		 * @return {Array<object>}
		 */
		orderRows(queue) {
			const rows = Array.isArray(queue.rows) ? queue.rows.filter((row) => row && row.id) : []
			const started = rows.filter((row) => rowStarted(row))
			const byId = {}
			for (const row of rows) {
				if (!rowStarted(row)) {
					byId[row.id] = row
				}
			}
			const waiting = []
			for (const id of this.draftIds(queue)) {
				if (byId[id]) {
					waiting.push(byId[id])
				}
			}
			return started.concat(waiting)
		},
		/**
		 * @param {object} action
		 * @param {object} row
		 */
		onAction(action, row) {
			if (!action || this.isPending(action.scopeId)) {
				return
			}
			if (action.verb === 'ack_problem') {
				this.sendDirect({
					verb: 'ack_problem',
					scopeId: action.scopeId,
					itemId: row.id,
					bucket: 'item',
					args: { item: row.id },
					confirmText: '',
					idempotencyKey: newIdempotencyKey(),
				})
				return
			}
			this.openForRow(action.verb, row)
		},
		/**
		 * @param {string} id
		 */
		undoAck(id) {
			this.sendDirect({
				verb: 'ack_problem',
				scopeId: `undo:${id}`,
				itemId: id,
				bucket: 'item',
				args: { item: id },
				note: 'undo',
				confirmText: 'undo',
				idempotencyKey: newIdempotencyKey(),
			})
		},
		/**
		 * @param {object} queue
		 */
		openPause(queue) {
			const message = pauseMessage(queue)
			this.openDialog({
				kind: 'pause',
				verb: 'fu_queue_pause',
				scopeId: `fu_queue_pause:${queue.id}`,
				itemId: queue.id,
				title: 'Pause FU queue',
				message,
				confirmLabel: 'Pause',
				bucket: 'queue',
			})
		},
		/**
		 * @param {object} queue
		 */
		openResume(queue) {
			const message = resumeMessage(queue)
			this.openDialog({
				kind: 'resume',
				verb: 'fu_queue_resume',
				scopeId: `fu_queue_resume:${queue.id}`,
				itemId: queue.id,
				title: 'Start runner',
				message,
				confirmLabel: 'Start runner',
				bucket: 'queue',
			})
		},
		/**
		 * @param {object} queue
		 */
		openReorder(queue) {
			if (this.isPending(`reorder:${queue.id}`)) {
				return
			}
			const oldIds = this.baselineIds(queue)
			const newIds = this.draftIds(queue).slice()
			this.openDialog({
				kind: 'reorder',
				verb: 'reorder_queue',
				scopeId: `reorder:${queue.id}`,
				itemId: queue.id,
				title: 'Save order',
				message: 'Save this order?',
				confirmLabel: 'Save order',
				lines: orderLines(oldIds, newIds),
				oldText: oldIds.join(', '),
				newText: newIds.join(', '),
				order: newIds,
				bucket: 'queue',
			})
		},
		/**
		 * @param {object} ask
		 */
		openAnswer(ask) {
			this.openDialog({
				kind: 'answer',
				verb: 'answer_needs_sarge',
				scopeId: `answer:${ask.id}`,
				itemId: ask.id,
				title: 'Answer Needs Sarge',
				message: ask.question || '',
				confirmLabel: 'Send answer',
				answer: '',
				bucket: 'ask',
			})
		},
		/**
		 * @param {string} verb
		 * @param {object} row
		 */
		openForRow(verb, row) {
			const item = this.rawItem(row.id) || {}
			const security = rowSecurity(item)
			let builderId = builderIdOf(item)
			if (security && builderId === 'openclaw') {
				builderId = 'grok'
			}
			const builders = BUILDER_OPTIONS.map((option) => ({
				id: option.id,
				label: option.label,
				disabled: security && option.id === 'openclaw',
			}))
			if (verb === 'stop_job') {
				const verified = row.percentKind === 'verified' && row.percent != null
				this.openDialog({
					kind: 'stop',
					verb,
					scopeId: `stop:${row.id}`,
					itemId: row.id,
					title: 'Stop job',
					message: '',
					confirmLabel: 'Stop',
					jobTitle: row.title,
					builder: row.builderLine,
					elapsed: row.elapsedText,
					progress: verified ? `${Math.round(row.percent)}%` : 'none',
					reason: '',
					bucket: 'item',
				})
				return
			}
			if (verb === 'mark_grade') {
				this.openDialog({
					kind: 'grade',
					verb,
					scopeId: `grade:${row.id}`,
					itemId: row.id,
					title: 'Mark grade',
					message: row.title,
					confirmLabel: 'Save grade',
					grade: '',
					note: '',
					grades: GRADE_SCALE.slice(),
					bucket: 'item',
				})
				return
			}
			if (verb === 'requeue_findings') {
				this.openDialog({
					kind: 'requeue',
					verb,
					scopeId: `requeue:${row.id}`,
					itemId: row.id,
					title: 'Requeue with findings',
					message: row.title,
					confirmLabel: 'Requeue',
					builderId,
					builders,
					bucket: 'item',
				})
				return
			}
			if (verb === 'move_builder') {
				this.openDialog({
					kind: 'move',
					verb,
					scopeId: `move:${row.id}`,
					itemId: row.id,
					title: 'Move builder',
					message: row.title,
					confirmLabel: 'Move',
					builderId,
					builders,
					usageText: targetUsageText(this.sourceBoard, builderId),
					bucket: 'item',
				})
				return
			}
			if (verb === 'approve_deploy') {
				const version = deployVersion(item)
				this.openDialog({
					kind: 'deploy',
					verb,
					scopeId: `deploy:${row.id}`,
					itemId: row.id,
					title: 'Approve deploy',
					message: row.title,
					confirmLabel: 'Approve deploy',
					version,
					phrase: deployPhrase(version),
					typed: '',
					bucket: 'item',
				})
			}
		},
		/**
		 * Replace the open dialog. A new scope gets an empty draft and a new key.
		 *
		 * @param {object} fields
		 */
		openDialog(fields) {
			if (this.isPending(fields.scopeId)) {
				return
			}
			this.dialog = {
				error: '',
				reason: '',
				grade: '',
				note: '',
				answer: '',
				typed: '',
				builderId: '',
				builders: [],
				usageText: '',
				lines: [],
				oldText: '',
				newText: '',
				order: [],
				phrase: '',
				version: '',
				jobTitle: '',
				builder: '',
				elapsed: '',
				progress: '',
				message: '',
				confirmLabel: 'Confirm',
				...fields,
				idempotencyKey: newIdempotencyKey(),
			}
		},
		closeDialog() {
			if (this.dialog && this.isPending(this.dialog.scopeId)) {
				return
			}
			this.dialog = null
		},
		/**
		 * @param {{field: string, value: string}} payload
		 */
		onDialogField(payload) {
			if (!this.dialog || !payload || !payload.field) {
				return
			}
			this.$set(this.dialog, payload.field, payload.value)
			if (payload.field === 'builderId') {
				this.$set(this.dialog, 'usageText', targetUsageText(this.sourceBoard, payload.value))
			}
		},
		/**
		 * @param {object} queue
		 * @param {string} id
		 * @param {number} delta
		 */
		onStep(queue, id, delta) {
			const row = (queue.rows || []).find((item) => item && item.id === id)
			if (!row || rowStarted(row)) {
				return
			}
			this.$set(this.orderDrafts, queue.id, stepWaitingId(this.draftIds(queue), id, delta))
		},
		/**
		 * @param {object} queue
		 * @param {object} row
		 * @param {Event} event
		 */
		onDragStart(queue, row, event) {
			if (rowStarted(row)) {
				if (event) {
					event.preventDefault()
				}
				return
			}
			this.dragId = row.id
			this.dragQueue = queue.id
		},
		/**
		 * @param {object} queue
		 * @param {object} row
		 */
		onDrop(queue, row) {
			const fromId = this.dragId
			const fromQueue = this.dragQueue
			this.dragId = ''
			this.dragQueue = ''
			if (!fromId || fromQueue !== queue.id || rowStarted(row)) {
				return
			}
			this.$set(this.orderDrafts, queue.id, moveWaitingId(this.draftIds(queue), fromId, row.id))
		},
		/**
		 * @param {object} dialog
		 * @return {object}
		 */
		buildArgs(dialog) {
			if (dialog.verb === 'mark_grade') {
				return { item: dialog.itemId, grade: dialog.grade }
			}
			if (dialog.verb === 'requeue_findings') {
				return { item: dialog.itemId, builder: dialog.builderId }
			}
			if (dialog.verb === 'move_builder') {
				return { row: dialog.itemId, builder: dialog.builderId }
			}
			if (dialog.verb === 'approve_deploy') {
				return { item: dialog.itemId, version: dialog.version }
			}
			if (dialog.verb === 'answer_needs_sarge') {
				return { id: dialog.itemId }
			}
			if (dialog.verb === 'reorder_queue') {
				return { queue: dialog.itemId, order: dialog.order.slice() }
			}
			if (dialog.verb === 'stop_job') {
				return { item: dialog.itemId }
			}
			if (dialog.verb === 'fu_queue_pause' || dialog.verb === 'fu_queue_resume') {
				return { queue: dialog.itemId }
			}
			return {}
		},
		/**
		 * @param {string} scopeId
		 * @param {string} itemId
		 * @param {{state: string, text: string}} formatted
		 */
		record(scopeId, itemId, formatted, bucket) {
			this.$set(this.outcomes, scopeId, {
				scopeId,
				itemId,
				bucket: bucket || 'item',
				state: formatted.state,
				text: formatted.text,
			})
		},
		/**
		 * @param {object} spec
		 * @return {Promise<void>}
		 */
		async sendDirect(spec) {
			if (this.isPending(spec.scopeId)) {
				return
			}
			this.$set(this.pending, spec.scopeId, true)
			try {
				const sent = await requestCommand(spec)
				if (!sent.id) {
					this.record(spec.scopeId, spec.itemId, formatOutcome(sent, spec.verb), spec.bucket)
					return
				}
				this.record(spec.scopeId, spec.itemId, { state: 'requested', text: 'requested' }, spec.bucket)
				const status = await pollCommand(sent.id)
				this.record(spec.scopeId, spec.itemId, formatOutcome(status, spec.verb), spec.bucket)
			} finally {
				if (!this._isDestroyed) {
					this.$delete(this.pending, spec.scopeId)
				}
			}
		},
		/**
		 * @return {Promise<void>}
		 */
		async submitDialog() {
			const dialog = this.dialog
			if (!dialog || this.isPending(dialog.scopeId)) {
				return
			}
			const scopeId = dialog.scopeId
			const itemId = dialog.itemId
			const verb = dialog.verb
			const bucket = dialog.bucket || 'item'
			this.$set(this.pending, scopeId, true)
			let confirmText = typeof dialog.message === 'string' ? dialog.message : ''
			let reason
			let note
			if (verb === 'stop_job') {
				reason = dialog.reason.trim()
				confirmText = reason
			} else if (verb === 'answer_needs_sarge') {
				note = dialog.answer
				confirmText = dialog.answer
			} else if (verb === 'mark_grade' && typeof dialog.note === 'string' && dialog.note.trim()) {
				note = dialog.note.trim()
			} else if (verb === 'approve_deploy') {
				confirmText = dialog.typed
			}
			try {
				const sent = await requestCommand({
					verb,
					args: this.buildArgs(dialog),
					confirmText,
					reason,
					note,
					idempotencyKey: dialog.idempotencyKey,
				})
				if (!sent.id) {
					const formatted = formatOutcome(sent, verb)
					this.record(scopeId, itemId, formatted, bucket)
					if (this.dialog && this.dialog.scopeId === scopeId) {
						this.$set(this.dialog, 'error', formatted.text)
					}
					return
				}
				this.record(scopeId, itemId, { state: 'requested', text: 'requested' }, bucket)
				if (this.dialog && this.dialog.scopeId === scopeId) {
					this.dialog = null
				}
				const status = await pollCommand(sent.id)
				if (!this._isDestroyed) {
					this.record(scopeId, itemId, formatOutcome(status, verb), bucket)
				}
			} finally {
				if (!this._isDestroyed) {
					this.$delete(this.pending, scopeId)
				}
			}
		},
	},
}
</script>

<style lang="scss" scoped>
.nc-tower-work--phone {
	overflow-x: hidden;
}

.nc-tower-work-header {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 10px 14px;
	margin-bottom: 12px;
}

.nc-tower-work-header--compact {
	margin: 0 0 8px;
	overflow-wrap: anywhere;
}

.nc-tower-work-level--amber {
	color: var(--color-warning);
}

.nc-tower-work-level--red {
	color: var(--color-error);
}

.nc-tower-work-meter {
	display: inline-flex;
	align-items: center;
	gap: 8px;
	min-width: 180px;
}

.nc-tower-work-filters {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 10px 16px;
	margin-bottom: 12px;
}

.nc-tower-work-filter,
.nc-tower-work-builder-label {
	display: inline-flex;
	align-items: center;
	gap: 8px;
	min-height: 44px;
	cursor: pointer;
}

.nc-tower-work-builder {
	min-height: 44px;
	font: inherit;
}

.nc-tower-work-list {
	display: flex;
	flex-direction: column;
	gap: 8px;
}

.nc-tower-work-free-summary {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px 8px;
	margin: 0 0 8px;
	overflow-wrap: anywhere;
}

.nc-tower-work-lane {
	border: 1px solid var(--color-border);
	border-radius: var(--border-radius-large, 8px);
	padding: 8px 10px;
	min-width: 0;
}

.nc-tower-work-lane__head {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px 8px;
	min-width: 0;
}

.nc-tower-work-lane__id {
	font-weight: 600;
}

.nc-tower-work-catalog,
.nc-tower-work-digest,
.nc-tower-work-lane__counts,
.nc-tower-work-lane__job {
	margin: 4px 0 0;
	overflow-wrap: anywhere;
}

.nc-tower-work-free-list {
	margin: 0;
	padding-inline-start: 1.2em;
}

.nc-tower-work-card,
.nc-tower-work-ask {
	border: 1px solid var(--color-border);
	border-radius: var(--border-radius-large, 8px);
	padding: 10px 12px;
	min-width: 0;
}

.nc-tower-work-card__head {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 8px;
}

.nc-tower-work-card__title,
.nc-tower-work-ask__question {
	margin: 0;
	font-size: 1em;
}

.nc-tower-work-ask__options {
	margin: 6px 0;
	padding-inline-start: 1.2em;
}

.nc-tower-work-percent {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 8px;
	margin: 6px 0;

	&__track {
		flex: 1 1 80px;
		height: 8px;
		min-width: 60px;
		border-radius: 4px;
		background: var(--color-background-darker);
		overflow: hidden;
	}

	&__fill {
		height: 100%;
	}

	&--verified &__fill {
		background: var(--color-primary-element);
	}

	&--est &__fill {
		background: repeating-linear-gradient(
			-45deg,
			var(--color-primary-element),
			var(--color-primary-element) 3px,
			transparent 3px,
			transparent 6px
		);
	}
}

.nc-tower-work-claimed {
	color: var(--color-warning);
	font-weight: 600;
}

.nc-tower-work-now,
.nc-tower-work-elapsed,
.nc-tower-work-verdict,
.nc-tower-work-queue,
.nc-tower-work-why,
.nc-tower-work-branch,
.nc-tower-work-builder-line {
	margin: 2px 0;
	overflow-wrap: anywhere;
}

.nc-tower-work-actions,
.nc-tower-work-queue-controls,
.nc-tower-work-order {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 8px;
	margin: 6px 0;
}

.nc-tower-work-actions button,
.nc-tower-work-queue button,
.nc-tower-work-order button,
.nc-tower-work-undo {
	min-height: 44px;
	min-width: 44px;
	padding: 8px 12px;
	font: inherit;
}

.nc-tower-work-order__row {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 8px;
	min-height: 44px;
}

.nc-tower-work-outcome {
	margin: 4px 0;
	overflow-wrap: anywhere;
}

.nc-tower-work-details,
.nc-tower-work-show-all {
	display: inline-flex;
	align-items: center;
	gap: 6px;
	min-height: 44px;
	min-width: 44px;
	margin-top: 6px;
	padding: 8px 12px;
	background: none;
	border: 1px solid var(--color-border);
	border-radius: var(--border-radius, 4px);
	color: inherit;
	font: inherit;
	cursor: pointer;
}

.nc-tower-work-detail__title {
	margin: 8px 0 4px;
	font-size: 0.9em;
}

.nc-tower-work-checks,
.nc-tower-work-attempts {
	margin: 0;
	padding-inline-start: 1.2em;
}

.nc-tower-work-check {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px;
	margin: 4px 0;
}

@media (max-width: 599px) {
	.nc-tower-work {
		overflow-x: hidden;
	}

	.nc-tower-work-card,
	.nc-tower-work-ask {
		overflow-wrap: anywhere;
	}
}
</style>
