/**
 * Work-board controls. Each call only requests a command.
 *
 * Slice E's runner re-checks the allowlist and the live board before it
 * runs anything. This module never throws into the view: HTTP failures
 * come back as {state: 'error', reason}.
 *
 * WORKBOARD_VERBS is the same set as sidecar/workboard_command.py VERBS.
 * Nothing from "Never in the UI" is a verb (no merge, push, deploy
 * execution, gate skip, or Opus launch).
 */

import axios from '@nextcloud/axios'
import { generateUrl } from '@nextcloud/router'

const COMMAND_PATH = '/apps/nc_tower/tower/workboard/command'

/** Allowlist order matches sidecar/workboard_command.py. */
export const WORKBOARD_VERBS = Object.freeze([
	'ack_problem',
	'mark_grade',
	'answer_needs_sarge',
	'stop_job',
	'requeue_findings',
	'move_builder',
	'pushdeploy_pause',
	'pushdeploy_resume',
	'pushdeploy_run_now',
	'pushdeploy_clear_flag',
	'approve_overage',
	'revoke_overage',
	'shorten_overage',
])

/**
 * Grade letters the runner accepts. E is not on the allowlist (ABCDF).
 * @type {ReadonlyArray<string>}
 */
export const GRADE_SCALE = Object.freeze(['A', 'B', 'C', 'D', 'F'])

/** Move / requeue targets. Claude and Opus are not choices. */
export const BUILDER_OPTIONS = Object.freeze([
	Object.freeze({ id: 'grok', label: 'SuperGrok' }),
	Object.freeze({ id: 'cursor', label: 'Cursor' }),
	Object.freeze({ id: 'openclaw', label: 'OpenClaw' }),
])

const BUILDER_IDS = BUILDER_OPTIONS.map((row) => row.id)
const VERSION_RE = /^\d+\.\d+\.\d+$/
const STOP_STAGES = new Set(['building', 'gate', 'verifying', 'merge_test'])

export const HOLD_MS = 5000

/**
 * @return {string} uuid, accepted by the sidecar idempotency pattern
 */
export function newIdempotencyKey() {
	if (globalThis.crypto && typeof globalThis.crypto.randomUUID === 'function') {
		return globalThis.crypto.randomUUID()
	}
	const rand = Math.random().toString(16).slice(2, 14)
	return `k${Date.now().toString(16)}${rand}`
}

/**
 * @param {unknown} error axios rejection or anything else
 * @return {{state: 'error', reason: string}}
 */
function errorResult(error) {
	const response = error && typeof error === 'object' ? error.response : null
	const status = response && response.status
	if (status === 429) {
		return { state: 'error', reason: 'Too many requests, wait a minute' }
	}
	if (status === 403) {
		return { state: 'error', reason: 'Admin only' }
	}
	const data = response && response.data && typeof response.data === 'object' ? response.data : null
	const reason = (data && (data.reason || data.message || data.error))
		|| (error && error.message)
		|| 'request failed'
	return { state: 'error', reason: String(reason) }
}

/**
 * @param {object|null|undefined} data response body
 * @return {object}
 */
function statusFromBody(data) {
	if (!data || typeof data !== 'object') {
		return { state: 'error', reason: 'empty response' }
	}
	const state = typeof data.state === 'string' ? data.state : ''
	if (state === 'done' || state === 'refused' || state === 'pending' || state === 'unknown') {
		return {
			state,
			reason: typeof data.reason === 'string' ? data.reason : '',
			result: data.result && typeof data.result === 'object' ? data.result : null,
			ok: data.ok === true,
		}
	}
	if (data.ok === false) {
		const reason = data.reason || data.error || data.message || 'request failed'
		return { state: 'error', reason: String(reason) }
	}
	return { state: 'error', reason: 'empty response' }
}

/**
 * POST one command. The idempotency key is the caller's when the dialog
 * is retrying; otherwise a new key is minted for this call.
 *
 * @param {object} request
 * @param {string} request.verb
 * @param {object} [request.args]
 * @param {string} [request.confirmText]
 * @param {string} [request.reason]
 * @param {string} [request.note]
 * @param {string} [request.idempotencyKey]
 * @return {Promise<{id: string}|{state: 'error', reason: string}>}
 */
export async function requestCommand(request) {
	try {
		const body = request && typeof request === 'object' ? request : {}
		const verb = body.verb
		if (typeof verb !== 'string' || !WORKBOARD_VERBS.includes(verb)) {
			return { state: 'error', reason: 'unknown_verb' }
		}
		const key = typeof body.idempotencyKey === 'string' && body.idempotencyKey
			? body.idempotencyKey
			: newIdempotencyKey()
		const payload = {
			verb,
			args: body.args && typeof body.args === 'object' ? body.args : {},
			idempotency_key: key,
			confirm_text: typeof body.confirmText === 'string' ? body.confirmText : '',
		}
		if (typeof body.reason === 'string') {
			payload.reason = body.reason
		}
		if (typeof body.note === 'string') {
			payload.note = body.note
		}
		const response = await axios.post(generateUrl(COMMAND_PATH), payload)
		const data = response && response.data
		const id = data && (data.uuid || data.id)
		if (typeof id !== 'string' || !id) {
			return statusFromBody(data).state === 'error'
				? statusFromBody(data)
				: { state: 'error', reason: 'No command id' }
		}
		if (data.ok === false) {
			return statusFromBody(data)
		}
		return { id }
	} catch (error) {
		return errorResult(error)
	}
}

/**
 * @param {string} id command uuid
 * @return {Promise<object>} never rejects
 */
export async function commandStatus(id) {
	try {
		const url = generateUrl(`${COMMAND_PATH}/${encodeURIComponent(id)}`)
		const response = await axios.get(url)
		const data = response && response.data
		const status = statusFromBody(data)
		if (status.state !== 'error' && data.uuid !== id) {
			return { state: 'error', reason: 'Command status ID did not match' }
		}
		return status
	} catch (error) {
		return errorResult(error)
	}
}

/**
 * @param {number} ms
 * @return {Promise<void>}
 */
function delay(ms) {
	return new Promise((resolve) => {
		setTimeout(resolve, ms)
	})
}

/**
 * Poll until the runner reports done or refused, or the timeout elapses.
 *
 * @param {string} id
 * @param {{intervalMs?: number, timeoutMs?: number}} [options]
 * @return {Promise<object>}
 */
export async function pollCommand(id, options = {}) {
	const intervalMs = Number.isFinite(options.intervalMs) ? options.intervalMs : 2000
	const timeoutMs = Number.isFinite(options.timeoutMs) ? options.timeoutMs : 60000
	const started = Date.now()
	for (;;) {
		const status = await commandStatus(id)
		if (status.state === 'done' || status.state === 'refused' || status.state === 'error') {
			return status
		}
		if (Date.now() - started >= timeoutMs) {
			return { state: 'timeout', reason: 'Timed out' }
		}
		await delay(intervalMs)
	}
}

/**
 * @param {object|null|undefined} status poll or error result
 * @param {string} [verb]
 * @return {{state: string, text: string}}
 */
export function formatOutcome(status, verb) {
	if (!status || typeof status !== 'object') {
		return { state: 'error', text: 'request failed' }
	}
	if (status.state === 'error') {
		return { state: 'error', text: status.reason || 'request failed' }
	}
	if (status.state === 'timeout') {
		return { state: 'timeout', text: status.reason || 'Timed out' }
	}
	if (status.state === 'refused') {
		const reason = status.reason || 'refused'
		return { state: 'refused', text: `refused (${reason})` }
	}
	if (status.state === 'done') {
		let text = 'requested -> done'
		if (verb === 'answer_needs_sarge') {
			const result = status.result && typeof status.result === 'object' ? status.result : {}
			const who = result.by || result.answered_by || result.first || result.via || 'board'
			text = `${text} Answered first: ${who}`
		}
		return { state: 'done', text }
	}
	if (status.state === 'unknown') {
		return { state: 'unknown', text: status.reason ? `Status unknown (${status.reason})` : 'Status unknown' }
	}
	if (status.state === 'requested' || status.state === 'pending') {
		return { state: 'requested', text: 'requested' }
	}
	return { state: 'error', text: status.reason || 'request failed' }
}

/**
 * running: a live runner holds the lock. paused: stop file, no live runner.
 * no runner: nothing holds the lock and the queue is not paused.
 *
 * An explicit queue.state wins. Otherwise a live runner_alive flag is running
 * even when the stop file is already set (the current job is still finishing).
 *
 * @param {object|null|undefined} queue
 * @return {'running'|'paused'|'no runner'}
 */
export function queueControlState(queue) {
	if (!queue || typeof queue !== 'object') {
		return 'no runner'
	}
	const raw = typeof queue.state === 'string'
		? queue.state.trim().toLowerCase().replace(/_/g, ' ')
		: ''
	if (raw === 'running' || raw === 'paused' || raw === 'no runner') {
		return raw
	}
	if (queue.runner_alive === true) {
		return 'running'
	}
	if (queue.paused === true) {
		return 'paused'
	}
	if (queue.runner_alive === false) {
		return 'no runner'
	}
	if (typeof queue.current === 'string' && queue.current) {
		return 'running'
	}
	return 'no runner'
}

/**
 * @param {object|null|undefined} row
 * @return {boolean}
 */
export function rowStarted(row) {
	if (!row || typeof row !== 'object') {
		return false
	}
	const state = String(row.state || row.queue_state || '').toUpperCase()
	return state === 'STARTED'
}

/**
 * @param {object|null|undefined} row
 * @return {boolean} type security, OpenClaw must stay disabled
 */
export function rowSecurity(row) {
	if (!row || typeof row !== 'object') {
		return false
	}
	return String(row.type || '').toLowerCase() === 'security'
}

/**
 * @param {object|null|undefined} queue
 * @return {number}
 */
export function waitingCount(queue) {
	if (!queue || typeof queue !== 'object') {
		return 0
	}
	if (Array.isArray(queue.rows)) {
		return queue.rows.filter((row) => row && typeof row === 'object' && !rowStarted(row)).length
	}
	if (Number.isFinite(Number(queue.waiting))) {
		return Number(queue.waiting)
	}
	if (Number.isFinite(Number(queue.remaining))) {
		return Number(queue.remaining)
	}
	return 0
}

/**
 * @param {object|null|undefined} queue
 * @return {string}
 */
export function firstWaitingName(queue) {
	if (!queue || typeof queue !== 'object') {
		return ''
	}
	if (typeof queue.first === 'string' && queue.first.trim()) {
		return queue.first.trim()
	}
	if (Array.isArray(queue.rows)) {
		const row = queue.rows.find((item) => item && typeof item === 'object' && !rowStarted(item))
		if (row) {
			const title = typeof row.title === 'string' ? row.title.trim() : ''
			if (title) {
				return title
			}
			return row.id == null ? '' : String(row.id).trim()
		}
	}
	return ''
}

/**
 * Resume always starts a new runner. The sentence must not say "resume".
 *
 * @param {object|null|undefined} queue
 * @return {string}
 */
export function resumeMessage(queue) {
	const count = waitingCount(queue)
	const first = firstWaitingName(queue) || 'the next row'
	return `Starts a new runner for ${count} waiting rows (${first} first)`
}

/**
 * @param {object|null|undefined} queue
 * @return {string}
 */
export function pauseMessage(queue) {
	const current = queue && typeof queue.current === 'string' && queue.current
		? queue.current
		: 'the current job'
	return `Pause after ${current} finishes? Nothing running is stopped.`
}

/**
 * @param {Array<string>} oldIds
 * @param {Array<string>} newIds
 * @return {Array<string>} one "old -> new" line per position
 */
export function orderLines(oldIds, newIds) {
	const before = Array.isArray(oldIds) ? oldIds : []
	const after = Array.isArray(newIds) ? newIds : []
	const count = Math.max(before.length, after.length)
	const lines = []
	for (let index = 0; index < count; index++) {
		lines.push(`${before[index] || '—'} -> ${after[index] || '—'}`)
	}
	return lines
}

/**
 * Usage text the board already carries for this builder. Empty when absent.
 *
 * @param {object|null|undefined} board
 * @param {string} builderId
 * @return {string}
 */
export function targetUsageText(board, builderId) {
	if (!board || typeof board !== 'object') {
		return ''
	}
	const bags = [board.usage, board.builder_usage]
	for (const bag of bags) {
		if (!bag || typeof bag !== 'object') {
			continue
		}
		const text = bag[builderId]
		if (typeof text === 'string' && text) {
			return text
		}
	}
	return ''
}

/**
 * @param {object|null|undefined} item
 * @return {'grok'|'cursor'|'openclaw'}
 */
export function builderIdOf(item) {
	const raw = item && typeof item.builder === 'string' ? item.builder.trim().toLowerCase() : ''
	if (BUILDER_IDS.includes(raw)) {
		return raw
	}
	const label = item && typeof item.builder_label === 'string' ? item.builder_label.trim().toLowerCase() : ''
	if (label === 'cursor') {
		return 'cursor'
	}
	if (label === 'openclaw') {
		return 'openclaw'
	}
	return 'grok'
}

/**
 * @param {object|null|undefined} item
 * @return {string} semver or ''
 */
export function deployVersion(item) {
	const value = item && typeof item === 'object' ? (item.version || item.deploy_version) : ''
	return typeof value === 'string' && VERSION_RE.test(value) ? value : ''
}

/**
 * @param {string} version
 * @return {string}
 */
export function deployPhrase(version) {
	return `DEPLOY ${version}`
}

/**
 * @param {string} stage
 * @return {boolean}
 */
export function canStopStage(stage) {
	return STOP_STAGES.has(stage)
}

/**
 * Move the waiting id onto the target index. STARTed ids are ignored.
 *
 * @param {Array<string>} ids
 * @param {string} fromId
 * @param {string} toId
 * @return {Array<string>}
 */
export function moveWaitingId(ids, fromId, toId) {
	const next = Array.isArray(ids) ? ids.slice() : []
	if (!fromId || !toId || fromId === toId) {
		return next
	}
	const from = next.indexOf(fromId)
	const to = next.indexOf(toId)
	if (from < 0 || to < 0) {
		return next
	}
	next.splice(from, 1)
	next.splice(to, 0, fromId)
	return next
}

/**
 * @param {Array<string>} ids
 * @param {string} id
 * @param {number} delta
 * @return {Array<string>}
 */
export function stepWaitingId(ids, id, delta) {
	const next = Array.isArray(ids) ? ids.slice() : []
	const index = next.indexOf(id)
	const target = index + delta
	if (index < 0 || target < 0 || target >= next.length) {
		return next
	}
	const [row] = next.splice(index, 1)
	next.splice(target, 0, row)
	return next
}
