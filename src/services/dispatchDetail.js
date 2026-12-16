/**
 * Read-only view-model for one dispatch slice (TFS-18).
 *
 * This only formats text already present in the snapshot. It never infers a
 * successful review or grant, and missing checklist data stays "no reading".
 */

import { parseReadAt, formatAge, STALE_AFTER_MS } from './dispatchBoard.js'

const object = (value) => value != null && typeof value === 'object' && !Array.isArray(value)
const text = (value) => typeof value === 'string' ? value.trim() : ''
const NO_READING = 'no reading'

function list(value) {
	const rows = Array.isArray(value) ? value : (value == null ? [] : [value])
	return rows.map((row) => object(row) ? text(row.name) || text(row.label) || text(row.id) : text(row)).filter(Boolean)
}

function namedList(value) {
	const rows = list(value)
	return { names: rows, reading: value != null, empty: rows.length === 0 }
}

function status(value) {
	if (typeof value === 'string') return text(value) || NO_READING
	if (typeof value === 'boolean') return value ? 'complete' : 'missing'
	if (object(value)) return text(value.status) || text(value.state) || text(value.text) || NO_READING
	return NO_READING
}

function rounds(raw) {
	const failed = Array.isArray(raw.failed_rounds) ? raw.failed_rounds : [raw.failed_round ?? raw.failedRound]
	return failed.filter((round) => Number.isFinite(round)).map((round) => Math.trunc(round))
}

function stepRows(raw) {
	let source = Array.isArray(raw.steps) ? raw.steps : (Array.isArray(raw.step_history) ? raw.step_history : [])
	if (!source.length && object(raw.step)) source = [raw.step]
	return source.filter(object).map((step, index) => {
		const round = Number.isFinite(step.round) ? Math.trunc(step.round) : null
		const name = text(step.label) || text(step.name) || `Step ${index + 1}`
		const states = []
		const stepFailed = step.failed === true || ['failed', 'failure'].includes(status(step.status || step.state))
		if (stepFailed) states.push('failed')
		const namedCurrent = object(raw.step) && text(raw.step.name) && text(raw.step.name) === text(step.name)
		const current = step.current === true || ['current', 'active'].includes(status(step.status || step.state))
			|| (round != null && round === Math.trunc(raw.round) && (!object(raw.step) || namedCurrent))
		if (current) states.push('current')
		return {
			key: `${name}-${round == null ? index : round}-${index}`,
			name,
			round,
			roundLabel: round == null ? NO_READING : `Round ${round}`,
			states,
			stateLabel: states.length ? states.join(' · ') : '',
			failed: stepFailed,
			current,
		}
	})
}

/**
 * @param {*} raw one dispatch slice
 * @param {*} readAt snapshot read_at (ISO string or epoch)
 * @param {number|null} nowMs injectable clock (epoch ms)
 * @return {object} text-only detail view-model
 */
export function dispatchDetail(raw, readAt = null, nowMs = null) {
	const slice = object(raw) ? raw : {}
	const chain = object(slice.chain) ? slice.chain : {}
	const upstream = namedList(slice.upstream ?? chain.upstream)
	const downstream = namedList(slice.downstream ?? chain.downstream)
	const land = object(slice.land) ? slice.land : {}
	const missingValue = slice.missing_items ?? slice.missing ?? land.missing_items ?? land.missing ?? land.requires
	const missing = list(missingValue)
	const readAtMs = parseReadAt(readAt)
	const ageMs = readAtMs == null ? null : Math.max(0, (nowMs ?? Date.now()) - readAtMs)
	const failedRounds = [...new Set(rounds(slice))]
	return {
		ageText: readAtMs == null ? 'no reading' : formatAge(ageMs),
		stale: ageMs != null && ageMs > STALE_AFTER_MS,
		failedRounds,
		failedRoundsLabel: failedRounds.map((round) => `Round ${round} failed`).join(', '),
		id: text(slice.id) || 'Slice detail',
		steps: stepRows(slice),
		stepsReading: Array.isArray(slice.steps) || Array.isArray(slice.step_history) || object(slice.step),
		upstream,
		downstream,
		checklist: [
			{ id: 'review', label: 'Review', value: status(slice.review ?? land.review) },
			{ id: 'cross-family', label: 'Cross-family', value: status(slice.cross_family ?? land.cross_family ?? land.crossFamily) },
			{ id: 'grant', label: 'Grant', value: status(slice.grant ?? land.grant) },
			{ id: 'missing', label: 'Missing items', value: missingValue == null || (missing.length === 0 && !(Array.isArray(missingValue) && missingValue.length === 0)) ? NO_READING : (missing.length ? missing.join(', ') : 'none') },
		],
	}
}
