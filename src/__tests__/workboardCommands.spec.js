import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { afterEach, describe, expect, it, vi } from 'vitest'
import axios from '@nextcloud/axios'
import { generateUrl } from '@nextcloud/router'
import {
	BUILDER_OPTIONS,
	GRADE_SCALE,
	WORKBOARD_VERBS,
	commandStatus,
	deployPhrase,
	firstWaitingName,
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
	waitingCount,
} from '../services/workboardCommands.js'

vi.mock('@nextcloud/axios', () => ({
	default: {
		post: vi.fn(),
		get: vi.fn(),
	},
}))

vi.mock('@nextcloud/router', () => ({
	generateUrl: (url) => url,
}))

const UUID = '11111111-1111-4111-8111-111111111111'

/**
 * Read one Python double-quoted string. The opener index points at `"`.
 * @param {string} text
 * @param {number} open
 * @return {{value: string, next: number}|null}
 */
function readPythonString(text, open) {
	let value = ''
	let index = open + 1
	while (index < text.length) {
		const ch = text[index]
		if (ch === '\\') {
			value += text[index + 1] || ''
			index += 2
			continue
		}
		if (ch === '"') {
			return { value, next: index + 1 }
		}
		value += ch
		index += 1
	}
	return null
}

/**
 * Top-level keys of sidecar/workboard_command.py VERBS, in source order.
 * Compact one-line entries (`"ack_problem": {...}`) and multi-line entries
 * both count. Nested keys such as "class" sit deeper than 1 and are skipped.
 * @return {string[]}
 */
function allowlistFromPython() {
	const root = join(dirname(fileURLToPath(import.meta.url)), '../..')
	const text = readFileSync(join(root, 'sidecar/workboard_command.py'), 'utf8')
	const marker = 'VERBS: dict[str, dict[str, Any]] = {'
	const open = text.indexOf(marker)
	if (open < 0) {
		throw new Error('VERBS block not found')
	}
	const verbs = []
	let index = open + marker.length - 1
	let depth = 0
	while (index < text.length) {
		const ch = text[index]
		if (ch === '#') {
			const newline = text.indexOf('\n', index)
			index = newline < 0 ? text.length : newline + 1
			continue
		}
		if (ch === '"') {
			const parsed = readPythonString(text, index)
			if (!parsed) {
				break
			}
			let look = parsed.next
			while (look < text.length && /\s/.test(text[look])) {
				look += 1
			}
			if (depth === 1 && text[look] === ':' && /^[a-z_]+$/.test(parsed.value)) {
				verbs.push(parsed.value)
			}
			index = parsed.next
			continue
		}
		if (ch === '{') {
			depth += 1
		} else if (ch === '}') {
			depth -= 1
			if (depth === 0) {
				break
			}
		}
		index += 1
	}
	return verbs
}

describe('workboardCommands', () => {
	afterEach(() => {
		vi.useRealTimers()
		vi.clearAllMocks()
	})

	it('uses the same verb list as the runner allowlist, and nothing that must stay out of the UI', () => {
		expect([...WORKBOARD_VERBS]).toEqual(allowlistFromPython())
		const banned = ['merge', 'push', 'deploy', 'skip_gate', 'launch_opus', 'edit_prompt', 'restart_service']
		for (const name of banned) {
			expect(WORKBOARD_VERBS).not.toContain(name)
		}
		const retired = ['fu_queue_pause', 'fu_queue_resume', 'reorder_queue', 'approve_deploy']
		for (const name of retired) {
			expect(WORKBOARD_VERBS).not.toContain(name)
		}
		expect(GRADE_SCALE).toEqual(['A', 'B', 'C', 'D', 'F'])
		expect(BUILDER_OPTIONS.map((row) => row.id)).toEqual(['grok', 'cursor', 'openclaw'])
	})

	it('posts a command and returns the id', async () => {
		axios.post.mockResolvedValue({ data: { ok: true, uuid: UUID, state: 'pending' } })
		const result = await requestCommand({
			verb: 'ack_problem',
			args: { item: 'prob-1' },
			confirmText: 'ack',
			idempotencyKey: 'key-1',
		})
		expect(result).toEqual({ id: UUID })
		expect(generateUrl).toBeTypeOf('function')
		expect(axios.post).toHaveBeenCalledWith(
			'/apps/nc_tower/tower/workboard/command',
			{
				verb: 'ack_problem',
				args: { item: 'prob-1' },
				idempotency_key: 'key-1',
				confirm_text: 'ack',
			},
		)
	})

	it('mints a new idempotency key per call and reuses the one the dialog passes', async () => {
		axios.post.mockResolvedValue({ data: { ok: true, uuid: UUID } })
		await requestCommand({ verb: 'ack_problem', args: { item: 'a' } })
		await requestCommand({ verb: 'ack_problem', args: { item: 'a' } })
		const minted = axios.post.mock.calls.map((call) => call[1].idempotency_key)
		expect(minted[0]).not.toBe(minted[1])
		expect(minted[0]).toMatch(/^[0-9a-f-]{36}$/)

		await requestCommand({ verb: 'stop_job', args: { item: 'a' }, idempotencyKey: 'same-key', reason: 'stuck' })
		await requestCommand({ verb: 'stop_job', args: { item: 'a' }, idempotencyKey: 'same-key', reason: 'stuck' })
		const reused = axios.post.mock.calls.slice(2).map((call) => call[1].idempotency_key)
		expect(reused).toEqual(['same-key', 'same-key'])
		expect(newIdempotencyKey()).not.toBe(newIdempotencyKey())
	})

	it('turns 429 and 403 into reasons and never throws', async () => {
		axios.post.mockRejectedValueOnce({ response: { status: 429, data: { error: 'rate_limited' } } })
		await expect(requestCommand({ verb: 'ack_problem', args: { item: 'a' } })).resolves.toEqual({
			state: 'error',
			reason: 'Too many requests, wait a minute',
		})

		axios.post.mockRejectedValueOnce({ response: { status: 403, data: { message: 'administrator access required' } } })
		await expect(requestCommand({ verb: 'ack_problem', args: { item: 'a' } })).resolves.toEqual({
			state: 'error',
			reason: 'Admin only',
		})

		axios.post.mockRejectedValueOnce('down')
		await expect(requestCommand({ verb: 'ack_problem', args: { item: 'a' } })).resolves.toMatchObject({
			state: 'error',
		})

		await expect(requestCommand({ verb: 'merge', args: {} })).resolves.toEqual({
			state: 'error',
			reason: 'unknown_verb',
		})
		expect(axios.post).toHaveBeenCalledTimes(3)
	})

	it('reads command status and polls until done, refused, or timeout', async () => {
		axios.get.mockResolvedValueOnce({
			data: { ok: false, state: 'refused', reason: 'stale_board', uuid: UUID },
		})
		await expect(commandStatus(UUID)).resolves.toMatchObject({
			state: 'refused',
			reason: 'stale_board',
		})
		expect(axios.get).toHaveBeenCalledWith(`/apps/nc_tower/tower/workboard/command/${UUID}`)

		axios.get.mockRejectedValueOnce({ response: { status: 403, data: {} } })
		await expect(commandStatus(UUID)).resolves.toEqual({ state: 'error', reason: 'Admin only' })

		vi.useFakeTimers()
		const states = ['pending', 'pending', 'done']
		axios.get.mockImplementation(async () => {
			const state = states.shift() || 'done'
			return { data: { ok: true, state, uuid: UUID, result: { by: 'sarge' } } }
		})
		const done = pollCommand(UUID, { intervalMs: 2000, timeoutMs: 20000 })
		await vi.advanceTimersByTimeAsync(0)
		await vi.advanceTimersByTimeAsync(2000)
		await vi.advanceTimersByTimeAsync(2000)
		await expect(done).resolves.toMatchObject({ state: 'done', result: { by: 'sarge' } })

		axios.get.mockImplementation(async () => ({ data: { ok: true, state: 'pending', uuid: UUID } }))
		const timed = pollCommand(UUID, { intervalMs: 2000, timeoutMs: 5000 })
		await vi.advanceTimersByTimeAsync(2000)
		await vi.advanceTimersByTimeAsync(2000)
		await vi.advanceTimersByTimeAsync(2000)
		await expect(timed).resolves.toEqual({ state: 'timeout', reason: 'Timed out' })
	})

	it('formats outcomes and resume copy without saying resume', () => {
		expect(formatOutcome({ state: 'done' }, 'stop_job')).toEqual({
			state: 'done',
			text: 'requested -> done',
		})
		expect(formatOutcome({ state: 'refused', reason: 'stale_board' }, 'stop_job').text).toBe('refused (stale_board)')
		expect(formatOutcome({ state: 'done', result: { by: 'sarge' } }, 'answer_needs_sarge').text)
			.toBe('requested -> done Answered first: sarge')
		expect(formatOutcome({ state: 'error', reason: 'Admin only' }).text).toBe('Admin only')

		expect(queueControlState({ state: 'running', paused: true })).toBe('running')
		expect(queueControlState({ runner_alive: true, paused: true })).toBe('running')
		expect(queueControlState({ state: 'paused', runner_alive: false })).toBe('paused')
		expect(queueControlState({ state: 'no runner' })).toBe('no runner')
		expect(queueControlState({ runner_alive: false, paused: false })).toBe('no runner')

		const paused = { state: 'paused', waiting: 8, first: 'A3', remaining: 8 }
		expect(resumeMessage(paused)).toBe('Starts a new runner for 8 waiting rows (A3 first)')
		expect(resumeMessage(paused).toLowerCase()).not.toContain('resume')
		expect(waitingCount(paused)).toBe(8)
		expect(firstWaitingName(paused)).toBe('A3')
		expect(pauseMessage({ current: 'FU-4' })).toBe('Pause after FU-4 finishes? Nothing running is stopped.')

		expect(rowStarted({ state: 'STARTED' })).toBe(true)
		expect(rowStarted({ state: 'queued' })).toBe(false)
		expect(rowSecurity({ type: 'security' })).toBe(true)
		expect(rowSecurity({ type: 'build' })).toBe(false)
		expect(orderLines(['beta', 'gamma'], ['gamma', 'beta'])).toEqual(['beta -> gamma', 'gamma -> beta'])
		expect(moveWaitingId(['beta', 'gamma'], 'gamma', 'beta')).toEqual(['gamma', 'beta'])
		expect(moveWaitingId(['beta', 'gamma'], 'STARTED', 'beta')).toEqual(['beta', 'gamma'])
		expect(stepWaitingId(['beta', 'gamma'], 'gamma', -1)).toEqual(['gamma', 'beta'])
		expect(targetUsageText({ usage: { cursor: 'Cursor tokens 191k' } }, 'cursor')).toBe('Cursor tokens 191k')
		expect(deployPhrase('5.0.97')).toBe('DEPLOY 5.0.97')
	})

	it('names the first waiting row and falls back when that name is absent', () => {
		expect(firstWaitingName(null)).toBe('')
		expect(firstWaitingName({ remaining: 4 })).toBe('')
		expect(resumeMessage({ remaining: 4 })).toBe('Starts a new runner for 4 waiting rows (the next row first)')

		const rows = {
			rows: [
				{ id: 'live', title: 'Already running', state: 'STARTED' },
				{ id: 'next', title: ' Write the brief ' },
				{ id: 'later', title: 'Later row' },
			],
		}
		expect(firstWaitingName(rows)).toBe('Write the brief')
		expect(resumeMessage(rows)).toBe('Starts a new runner for 2 waiting rows (Write the brief first)')
		expect(resumeMessage(rows)).not.toContain('the next row')

		expect(firstWaitingName({
			rows: [{ id: 'only-id', title: '  ', state: 'queued' }],
		})).toBe('only-id')
		expect(firstWaitingName({ first: '  ', rows: [{ id: 'q', title: 'From rows' }] })).toBe('From rows')
		expect(resumeMessage({ first: ' Named first ', waiting: 3 }))
			.toBe('Starts a new runner for 3 waiting rows (Named first first)')
	})
})
