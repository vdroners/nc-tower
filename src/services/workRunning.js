/**
 * Running now view-model (WP-U2).
 *
 * Turns schema-1 board items into compact cards: title, model chip, lane or
 * account chip, a four-step ribbon, elapsed time, attempt and ladder text and
 * the reviewer family. Every field may be absent (old collector, partial
 * write); an absent field hides its part and is never shown as a fake zero.
 * Every string is plain text for interpolation. This module builds no HTML.
 */

import { toRow } from './workboard.js'

export const STEPS = Object.freeze(['Build', 'Review', 'Merge test', 'Merged'])

/** Stage -> index of the lit step. */
const STAGE_STEP = Object.freeze({
	building: 0,
	gate: 1,
	verifying: 1,
	merge_test: 2,
	merged: 3,
	deployed: 3,
})

/** Stages that count as "running now". `stalled` is a running item that went quiet. */
const RUNNING_STAGES = ['building', 'gate', 'verifying', 'merge_test', 'stalled']

/** An active item silent for this long is shown as stalled. */
export const STALL_AFTER_S = 15 * 60

export const TITLE_MAX = 60

const FREE_RE = /free/i

/**
 * @param {unknown} value
 * @return {string}
 */
function str(value) {
	return typeof value === 'string' ? value.trim() : ''
}

/**
 * @param {unknown} value
 * @return {number|null}
 */
function num(value) {
	if (typeof value !== 'number' && (typeof value !== 'string' || !value.trim())) {
		return null
	}
	const n = Number(value)
	return Number.isFinite(n) ? n : null
}

/**
 * Lane or account chip. Claude profiles come from the profile field first,
 * then from the account label; free lanes from the account or the OpenClaw builder.
 *
 * @param {object} item
 * @return {{kind: string, label: string}}
 */
export function laneChip(item) {
	const account = str(item.account).toLowerCase()
	const builder = str(item.builder).toLowerCase()
	if (item.profile === 'p1' || account === 'claude p1') {
		return { kind: 'p1', label: 'Claude p1' }
	}
	if (item.profile === 'p2' || account === 'claude p2') {
		return { kind: 'p2', label: 'Claude p2' }
	}
	if (account === 'codex' || builder === 'codex') {
		return { kind: 'codex', label: 'Codex' }
	}
	if (account === 'cursor' || builder === 'cursor') {
		return { kind: 'cursor', label: 'Cursor' }
	}
	if (account === 'supergrok' || builder === 'grok') {
		return { kind: 'supergrok', label: 'SuperGrok' }
	}
	if (FREE_RE.test(account) || builder === 'openclaw') {
		return { kind: 'free', label: 'Free lane' }
	}
	const label = str(item.builder_label) || str(item.account) || str(item.builder)
	return label ? { kind: 'other', label } : { kind: 'unknown', label: '' }
}

/**
 * @param {string} model
 * @return {string} last path segment, so `nvidia-trial/z-ai/glm-5.3-flash` reads `glm-5.3-flash`
 */
function shortModel(model) {
	const parts = model.split('/').filter(Boolean)
	return parts.length ? parts[parts.length - 1] : model
}

/**
 * @param {string} text
 * @return {string}
 */
export function truncateTitle(text) {
	return text.length > TITLE_MAX ? text.slice(0, TITLE_MAX - 1).trimEnd() + '…' : text
}

/**
 * Which step is lit. A stalled item keeps the step it stalled in, read from
 * its newest attempt (a reviewer run id carries `-rev-`).
 *
 * @param {object} item
 * @return {number}
 */
export function stepIndex(item) {
	const stage = str(item.stage)
	if (stage !== 'stalled' && Object.prototype.hasOwnProperty.call(STAGE_STEP, stage)) {
		return STAGE_STEP[stage]
	}
	const attempts = Array.isArray(item.attempts) ? item.attempts : []
	const last = attempts.length ? attempts[attempts.length - 1] : null
	if (last && /-rev-|review/i.test(str(last.run_id) + ' ' + str(last.kind))) {
		return 1
	}
	return 0
}

/**
 * @param {object} item
 * @return {{stalled: boolean, minutes: number|null}}
 */
function stallInfo(item) {
	const quiet = num(item.last_activity_s)
	const stalledStage = str(item.stage) === 'stalled'
	if (stalledStage || (quiet != null && quiet >= STALL_AFTER_S)) {
		return { stalled: true, minutes: quiet == null || quiet < 0 ? null : Math.floor(quiet / 60) }
	}
	return { stalled: false, minutes: null }
}

/**
 * "attempt 2 · after rate limit" or "attempt 2 · step-up". The ladder step is
 * shown only when the collector reports `ladder_step`; it is never guessed.
 *
 * @param {object} item
 * @return {string}
 */
function attemptText(item) {
	const attempts = Array.isArray(item.attempts) ? item.attempts.filter((a) => a && typeof a === 'object') : []
	if (attempts.length < 2) {
		return ''
	}
	const parts = [`attempt ${attempts.length}`]
	const step = str(item.ladder_step).toLowerCase()
	if (step === 'step-up' || step === 'step_up') {
		parts.push('step-up')
	} else if (step === 'same-tier' || step === 'same_tier') {
		parts.push('same tier')
	} else {
		const prev = attempts[attempts.length - 2]
		const why = str(prev.reason).replace(/_/g, ' ')
		if (why) {
			parts.push(`after ${why}`)
		}
	}
	return parts.join(' · ')
}

/**
 * @param {object} item raw board item
 * @return {object} one card
 */
export function runningCard(item) {
	const row = toRow(item)
	const step = stepIndex(item)
	const stall = stallInfo(item)
	const model = str(item.model)
	const chip = laneChip(item)
	const reviewer = step === 1 ? (str(item.builder_label) || str(item.family)) : ''
	return {
		id: row.id,
		title: truncateTitle(row.title),
		fullTitle: row.title,
		model: model ? shortModel(model) : '',
		fullModel: model,
		chip,
		step,
		steps: STEPS.map((label, i) => ({
			label,
			state: i < step ? 'done' : (i === step ? (stall.stalled ? 'stalled' : 'current') : 'todo'),
		})),
		stalled: stall.stalled,
		stallText: stall.stalled
			? (stall.minutes == null ? 'stalled, no recent output' : `no output for ${stall.minutes} min`)
			: '',
		elapsed: item.elapsed_s == null ? '' : row.elapsedText,
		attemptText: attemptText(item),
		reviewer: reviewer ? `reviewing: ${reviewer}` : '',
		now: row.now,
	}
}

/**
 * @param {object|null} board raw board
 * @return {{cards: object[], next: string}}
 */
export function runningNow(board) {
	const src = board && typeof board === 'object' ? board : {}
	const items = Array.isArray(src.items) ? src.items : []
	const running = items.filter((it) => it && typeof it === 'object' && RUNNING_STAGES.includes(str(it.stage)))
	running.sort((a, b) => (num(b.elapsed_s) || 0) - (num(a.elapsed_s) || 0))
	return { cards: running.map(runningCard), next: nextJob(src) }
}

/**
 * Title of the first queued job across the queues, or an empty string.
 *
 * @param {object} board
 * @return {string}
 */
export function nextJob(board) {
	const queues = Array.isArray(board.queues) ? board.queues : []
	for (const queue of queues) {
		const rows = queue && Array.isArray(queue.rows) ? queue.rows : []
		const hit = rows.find((r) => r && str(r.state).toLowerCase() === 'queued')
		if (hit) {
			return str(hit.title) || str(hit.id)
		}
	}
	return ''
}
