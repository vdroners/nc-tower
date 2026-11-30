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
				<span class="nc-tower-work-reset">resets {{ header.claude.resetText }}</span>
				<span class="nc-tower-work-age">data {{ ageLabel }}</span>
				<span v-for="(chip, index) in header.queueChips" :key="'queue-' + index" class="nc-tower-chip">{{ chip }}</span>
			</div>
			<p v-else class="nc-tower-work-header nc-tower-work-header--compact" :class="levelClass">{{ phoneHeader }}</p>

			<StatusBanner v-if="header.stale"
				level="crit"
				:count="1"
				:facts="[staleText]"
				@refresh="load" />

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
					</article>
				</template>
				<template v-else>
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
import Poller from '../services/poll.js'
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

/**
 * Read-only Work board. Polls the schema-1 view-model every 30 seconds.
 * Answer buttons and the other controls belong to a later slice.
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
		}
	},
	computed: {
		header() {
			return headerInfo(this.board, Date.now())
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
			return `Slots ${this.header.slotsText} · Claude wk ${weekly} · ${this.header.problemCount} problems`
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
			]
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
	white-space: nowrap;
	overflow: hidden;
	text-overflow: ellipsis;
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
