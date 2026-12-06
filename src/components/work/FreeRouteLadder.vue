<template>
	<section v-if="ready" class="free-route-ladder" data-component="free-route-ladder">
		<h2 class="free-route-ladder__title">Cascade ladder</h2>
		<div
			class="free-route-ladder__drawing"
			data-drawing
			tabindex="0"
			aria-label="Cascade ladder drawing">
			<svg
				class="free-route-ladder__svg"
				role="img"
				:viewBox="viewBox"
				:aria-labelledby="titleId">
				<title :id="titleId">Cascade ladder</title>
				<g v-if="rails" class="free-route-ladder__rails" aria-hidden="true">
					<line
						class="free-route-ladder__rail"
						:x1="rails.x1"
						:x2="rails.x1"
						:y1="rails.y1"
						:y2="rails.y2"></line>
					<line
						class="free-route-ladder__rail"
						:x1="rails.x2"
						:x2="rails.x2"
						:y1="rails.y1"
						:y2="rails.y2"></line>
				</g>
				<g
					v-for="row in rows"
					:key="row.key"
					class="free-route-ladder__rung"
					:class="{ 'is-muted': row.muted }"
					:data-lane="row.lane"
					:data-rank="row.rank"
					:data-status="row.kind">
					<line
						class="free-route-ladder__rung-bar"
						:x1="railX1"
						:x2="railX2"
						:y1="row.y"
						:y2="row.y"></line>
					<text class="free-route-ladder__lane" x="8" :y="row.y - 14">{{ row.rank }} {{ row.lane }}</text>
					<text class="free-route-ladder__model" x="8" :y="row.y + 4">{{ row.model }}</text>
					<text v-if="row.mark" class="free-route-ladder__mark" x="8" :y="row.y + 22">{{ row.mark }}</text>
					<g
						v-for="token in row.tokens"
						:key="token.key"
						class="free-route-ladder__token"
						:data-job="token.id"
						:data-lane="token.lane">
						<circle class="free-route-ladder__token-mark" :cx="token.x" :cy="row.y" r="6"></circle>
						<text :x="token.x + 10" :y="row.y - 8">{{ token.id }}</text>
					</g>
				</g>
				<g
					v-for="arrow in arrows"
					:key="arrow.key"
					class="free-route-ladder__arrow"
					:class="arrow.dashed ? 'free-route-ladder__arrow--wait' : 'free-route-ladder__arrow--handoff'"
					:data-action="arrow.action"
					:data-job="arrow.jobId"
					:data-from="arrow.from"
					:data-to="arrow.to"
					:data-reason="arrow.reason">
					<path class="free-route-ladder__shaft" :d="arrow.d" :stroke-dasharray="arrow.dash"></path>
					<text :x="arrow.labelX" :y="arrow.labelY">{{ arrow.label }}</text>
				</g>
			</svg>
		</div>
		<div class="free-route-ladder__alt">
			<h3 class="free-route-ladder__alt-title">Rungs</h3>
			<ol data-alt="rungs">
				<li
					v-for="row in rows"
					:key="'alt-' + row.key"
					:data-lane="row.lane"
					:data-rank="row.rank">{{ row.altLine }}</li>
			</ol>
			<h3 class="free-route-ladder__alt-title">Handoffs</h3>
			<ul data-alt="handoffs">
				<li v-for="(line, index) in handoffLines" :key="'hop-' + index">{{ line }}</li>
			</ul>
		</div>
	</section>
</template>

<script>
import { formatReset } from '../../services/workboard.js'

const TOP = 36
const PITCH = 84
const RAIL_LEFT = 188
const RAIL_RIGHT = 340
const SVG_WIDTH = 760

/**
 * Plain text from a board string. Numbers and other types are not labels.
 *
 * @param {*} value
 * @return {string}
 */
function clean(value) {
	if (typeof value !== 'string') {
		return ''
	}
	return value.replace(/\s+/g, ' ').trim()
}

/**
 * @param {*} value
 * @return {Array}
 */
function asList(value) {
	return Array.isArray(value) ? value : []
}

/**
 * @param {*} status
 * @return {'disabled'|'timeout'|'open'}
 */
function statusKind(status) {
	const text = clean(status).toLowerCase()
	if (text === 'disabled' || text.startsWith('disabled ')) {
		return 'disabled'
	}
	if (text === 'timeout' || text.startsWith('timeout ')) {
		return 'timeout'
	}
	return 'open'
}

/**
 * @param {string|null} formatted formatReset result
 * @return {string} clock like "8:50 PM", or empty
 */
function clockFrom(formatted) {
	if (!formatted) {
		return ''
	}
	const match = String(formatted).match(/(\d{1,2}:\d{2})\s*([AP]M)/i)
	if (!match) {
		return ''
	}
	return match[1] + ' ' + match[2].toUpperCase()
}

/**
 * @param {*} until ISO, epoch, or a clock string the Pacific helper understands
 * @return {string}
 */
function clockLabel(until) {
	if (until == null || until === '') {
		return ''
	}
	return clockFrom(formatReset(until))
}

/**
 * @param {object} rung
 * @return {string}
 */
function timeoutMark(rung) {
	const until = rung.until != null && rung.until !== '' ? rung.until : rung.timeout_until
	const clock = clockLabel(until)
	if (clock) {
		return 'timeout until ' + clock
	}
	const embedded = clean(rung.status).match(/timeout until\s+(.+)$/i)
	if (embedded) {
		const piece = embedded[1].trim()
		const fromPiece = clockFrom(formatReset(piece) || piece)
		return 'timeout until ' + (fromPiece || piece)
	}
	return 'timeout'
}

/**
 * @param {*} action
 * @return {'wait'|'handoff'|''}
 */
function actionOf(action) {
	const text = clean(action).toLowerCase().replace(/[\s-]+/g, '_')
	if (text === 'wait' || text === 'waited') {
		return 'wait'
	}
	if (text === 'handoff' || text === 'handed_off') {
		return 'handoff'
	}
	return ''
}

/**
 * @param {'wait'|'handoff'|''} action
 * @return {string}
 */
function verbFor(action) {
	if (action === 'wait') {
		return 'waited'
	}
	if (action === 'handoff') {
		return 'handed off'
	}
	return '—'
}

/**
 * @param {string} jobId
 * @param {string} from
 * @param {string} to
 * @param {*} reason
 * @param {'wait'|'handoff'|''} action
 * @return {string}
 */
function handoffPhrase(jobId, from, to, reason, action) {
	const why = clean(reason) || '—'
	return jobId + ': ' + (from || '—') + ' → ' + (to || '—') + ' · ' + why + ' · ' + verbFor(action)
}

/**
 * @param {number} y1
 * @param {number} y2
 * @param {number} slot
 * @return {{d: string, labelX: number, labelY: number}}
 */
function arrowPath(y1, y2, slot) {
	const x = RAIL_RIGHT + 24 + slot * 18
	let d
	let labelY
	if (Math.abs(y1 - y2) < 2) {
		d = 'M ' + RAIL_RIGHT + ' ' + y1 + ' H ' + x + ' v -18 H ' + RAIL_RIGHT
		labelY = y1 - 24 - slot * 14
	} else {
		d = 'M ' + RAIL_RIGHT + ' ' + y1 + ' H ' + x + ' V ' + y2 + ' H ' + RAIL_RIGHT
		labelY = (y1 + y2) / 2 + slot * 16 - 8
	}
	return { d, labelX: x + 12, labelY }
}

/**
 * Presentational cascade ladder for freetier.ladder.
 *
 * U5 owns the Free route tab. This component fills that slot when the tab
 * is present, and renders alone in tests when the tab is not merged yet.
 * A missing ladder draws nothing. Colours come from Nextcloud variables.
 */
export default {
	name: 'FreeRouteLadder',
	props: {
		ladder: {
			default: null,
		},
	},
	computed: {
		ready() {
			const ladder = this.ladder
			return !!ladder && typeof ladder === 'object' && !Array.isArray(ladder)
		},
		titleId() {
			return 'free-route-ladder-title-' + this._uid
		},
		railX1() {
			return RAIL_LEFT
		},
		railX2() {
			return RAIL_RIGHT
		},
		rows() {
			if (!this.ready) {
				return []
			}
			const source = asList(this.ladder.rungs).filter((rung) => rung && typeof rung === 'object')
			const sorted = source.map((rung, index) => {
				const rank = Number(rung.rank)
				return {
					rung,
					index,
					rank: Number.isFinite(rank) ? rank : index + 1,
				}
			})
			sorted.sort((a, b) => a.rank - b.rank || a.index - b.index)
			const jobs = asList(this.ladder.jobs).filter((job) => job && typeof job === 'object')
			return sorted.map((entry, order) => {
				const rung = entry.rung
				const lane = clean(rung.lane)
				const model = clean(rung.model)
				const kind = statusKind(rung.status)
				const mark = kind === 'disabled' ? 'disabled' : (kind === 'timeout' ? timeoutMark(rung) : '')
				const y = TOP + order * PITCH + (PITCH / 2)
				const tokens = []
				jobs.forEach((job, jobIndex) => {
					if (clean(job.lane) !== lane || lane === '') {
						return
					}
					tokens.push({
						key: (clean(job.id) || 'job') + '-' + jobIndex,
						id: clean(job.id) || '—',
						lane,
						x: RAIL_LEFT + 22 + tokens.length * 28,
					})
				})
				const laneLabel = lane || '—'
				const modelLabel = model || '—'
				const altLine = mark
					? entry.rank + ' · ' + laneLabel + ' · ' + modelLabel + ' · ' + mark
					: entry.rank + ' · ' + laneLabel + ' · ' + modelLabel
				return {
					key: laneLabel + '-' + entry.rank + '-' + order,
					lane,
					model: modelLabel,
					rank: entry.rank,
					kind,
					muted: kind === 'disabled' || kind === 'timeout',
					mark,
					y,
					altLine,
					tokens,
				}
			})
		},
		rails() {
			if (!this.rows.length) {
				return null
			}
			return {
				x1: RAIL_LEFT,
				x2: RAIL_RIGHT,
				y1: this.rows[0].y,
				y2: this.rows[this.rows.length - 1].y,
			}
		},
		viewBox() {
			const height = this.rows.length ? TOP + this.rows.length * PITCH + 20 : 48
			return '0 0 ' + SVG_WIDTH + ' ' + height
		},
		handoffLines() {
			return this.handoffRecords().map((record) => record.phrase)
		},
		arrows() {
			const byLane = new Map()
			this.rows.forEach((row) => {
				if (row.lane && !byLane.has(row.lane)) {
					byLane.set(row.lane, row)
				}
			})
			const arrows = []
			this.handoffRecords().forEach((record) => {
				if (record.action !== 'wait' && record.action !== 'handoff') {
					return
				}
				const fromRow = byLane.get(record.from)
				const toRow = byLane.get(record.to)
				if (!fromRow || !toRow) {
					return
				}
				const slot = arrows.length
				const path = arrowPath(fromRow.y, toRow.y, slot)
				arrows.push({
					key: record.jobId + '-' + record.from + '-' + record.to + '-' + slot,
					jobId: record.jobId,
					from: record.from,
					to: record.to,
					action: record.action,
					reason: record.reason,
					dashed: record.action === 'wait',
					dash: record.action === 'wait' ? '6 4' : null,
					label: record.reason + ' · ' + verbFor(record.action),
					d: path.d,
					labelX: path.labelX,
					labelY: path.labelY,
				})
			})
			return arrows
		},
	},
	methods: {
		/**
		 * @return {Array<object>}
		 */
		handoffRecords() {
			if (!this.ready) {
				return []
			}
			const records = []
			asList(this.ladder.jobs).forEach((job) => {
				if (!job || typeof job !== 'object') {
					return
				}
				const jobId = clean(job.id) || '—'
				asList(job.handoffs).forEach((hop) => {
					if (!hop || typeof hop !== 'object') {
						return
					}
					const action = actionOf(hop.action)
					const reason = clean(hop.reason) || '—'
					const from = clean(hop.from)
					const to = clean(hop.to)
					records.push({
						jobId,
						from,
						to,
						action,
						reason,
						phrase: handoffPhrase(jobId, from, to, hop.reason, action),
					})
				})
			})
			return records
		},
	},
}
</script>

<style lang="scss" scoped>
.free-route-ladder {
	color: var(--color-main-text);
	background: var(--color-main-background);
}

.free-route-ladder__title,
.free-route-ladder__alt-title {
	margin: 0 0 0.4rem;
	color: var(--color-main-text);
	font-size: 1rem;
	font-weight: 600;
}

.free-route-ladder__drawing {
	max-height: 28rem;
	overflow-x: auto;
	overflow-y: auto;
	border: 1px solid var(--color-border);
	border-radius: var(--border-radius);
	background: var(--color-background-hover);
}

.free-route-ladder__svg {
	display: block;
	width: 100%;
	min-width: 42rem;
	height: auto;
	color: var(--color-main-text);
}

.free-route-ladder__svg text {
	fill: currentColor;
	font-family: inherit;
	font-size: 13px;
}

.free-route-ladder__rail,
.free-route-ladder__rung-bar,
.free-route-ladder__shaft {
	fill: none;
	stroke: currentColor;
	stroke-width: 2;
}

.free-route-ladder__rung.is-muted {
	color: var(--color-text-maxcontrast);
}

.free-route-ladder__token-mark {
	fill: var(--color-primary-element);
	stroke: var(--color-primary-element-text);
}

.free-route-ladder__arrow--handoff {
	color: var(--color-primary-element);
}

.free-route-ladder__arrow--wait {
	color: var(--color-warning);
}

.free-route-ladder__arrow text {
	font-size: 12px;
}

.free-route-ladder__alt {
	margin-top: 0.75rem;
	color: var(--color-main-text);
}

.free-route-ladder__alt ol,
.free-route-ladder__alt ul {
	margin: 0 0 0.75rem;
	padding-inline-start: 1.2rem;
}

@media (max-width: 599px) {
	.free-route-ladder__drawing {
		max-height: 16rem;
		overflow-x: auto;
		overflow-y: auto;
	}
}
</style>
