import { describe, it, expect, vi, beforeEach } from 'vitest'
import { get } from '../services/api.js'
import {
	STAGE_SECTION,
	fetchBoard,
	toRow,
	buildSections,
	headerInfo,
	boardBlocks,
	freetierInfo,
	checklistRowState,
	commitUrl,
} from '../services/workboard.js'

vi.mock('../services/api.js', () => ({
	get: vi.fn(),
}))

const GEN = '2026-11-29T13:45:00-08:00'
const GEN_MS = Date.parse(GEN)
const NOW = Date.parse('2026-11-30T12:00:00-08:00')
const DAY = 24 * 60 * 60 * 1000

/**
 * Plan §3.7 sample, plus a clock the header tests can move.
 *
 * @return {object}
 */
function sampleBoard() {
	return {
		schema: 1,
		generated_at: GEN,
		collector: '1.0.0',
		claude: {
			five_hour: 0.20,
			seven_day: 0.92,
			resets: { five_hour: '2026-11-29T18:00:00-08:00', seven_day: '2026-12-03T04:00:00-08:00' },
			age_s: 1800,
		},
		slots: { used: 2, max: 3 },
		queues: [{ id: 'fu-queue', paused: false, current: 'w5-fu-4-relabel-docs', remaining: 12 }],
		items: [{
			id: 'w5-signed-checklist-amend-void',
			builder: 'grok',
			builder_label: 'SuperGrok',
			model: 'grok-4.7',
			branch: 'fix/w5-signed-checklist-amend-void',
			stage: 'building',
			problem: null,
			percent: 33,
			percent_kind: 'verified',
			claimed_unverified: 1,
			now: 'Editing apps/nc_gcs/src/components/PreflightChecklist.vue',
			started_at: '2026-11-29T13:18:00-08:00',
			elapsed_s: 1620,
			last_activity_s: 12,
			queue: null,
			verdict: 'FIX NEEDED (1 blocker, 4 major)',
			usage: null,
			attempts: [
				{ kind: 'build', n: 1, status: 'ok', ended_at: '2026-11-29T11:30:00-08:00' },
				{ kind: 'gate', n: 1, verdict: 'FIX NEEDED' },
			],
			checklist: [{ label: 'F1 shared sign-keys helper', state: 'verified', commit: '2e28ceb6a' }],
		}],
	}
}

/**
 * @param {object} fields
 * @return {object}
 */
function item(fields) {
	return {
		id: 'job',
		stage: 'building',
		problem: null,
		claimed_unverified: 0,
		last_activity_s: 0,
		...fields,
	}
}

function ids(rows) {
	return rows.map((row) => row.id)
}

describe('fetchBoard', () => {
	beforeEach(() => {
		get.mockReset()
	})

	it('returns the body from GET /tower/workboard', async () => {
		const body = { schema: 1, items: [] }
		get.mockResolvedValue(body)
		await expect(fetchBoard()).resolves.toBe(body)
		expect(get).toHaveBeenCalledTimes(1)
		expect(get).toHaveBeenCalledWith('/tower/workboard')
	})

	it('lets a failed fetch reject', async () => {
		get.mockRejectedValue(new Error('down'))
		await expect(fetchBoard()).rejects.toThrow('down')
	})
})

describe('STAGE_SECTION', () => {
	it('maps every named stage and nothing else', () => {
		expect(STAGE_SECTION).toEqual({
			failed: 'problems',
			fix_needed: 'problems',
			stalled: 'problems',
			orphaned: 'problems',
			building: 'active',
			gate: 'active',
			verifying: 'active',
			merge_test: 'active',
			queued: 'queued',
			held: 'queued',
			merged: 'done',
			deployed: 'done',
		})
	})
})

describe('section routing', () => {
	const stages = [
		['failed', 'problems'],
		['fix_needed', 'problems'],
		['stalled', 'problems'],
		['orphaned', 'problems'],
		['building', 'active'],
		['gate', 'active'],
		['verifying', 'active'],
		['merge_test', 'active'],
		['queued', 'queued'],
		['held', 'queued'],
		['merged', 'done'],
		['deployed', 'done'],
	]

	it.each(stages)('puts stage %s in %s', (stage, section) => {
		const board = {
			items: [item({ id: stage, stage, ended_at: new Date(NOW).toISOString() })],
		}
		const sections = buildSections(board, NOW)
		expect(ids(sections[section])).toEqual([stage])
		for (const name of ['problems', 'active', 'queued', 'done']) {
			if (name !== section) {
				expect(ids(sections[name])).toEqual([])
			}
		}
	})

	it('sends an unknown stage to active', () => {
		const sections = buildSections({ items: [item({ id: 'g', stage: 'grading' })] }, NOW)
		expect(ids(sections.active)).toEqual(['g'])
		expect(sections.active[0].stageLabel).toBe('Grading')
		expect(sections.active[0].stageClass).toBe('stage-grading')
	})

	it('pulls a non-null problem into problems unless the stage is done', () => {
		const board = {
			items: [
				item({ id: 'build-problem', stage: 'building', problem: 'no commits' }),
				item({ id: 'queued-problem', stage: 'queued', problem: '' }),
				item({ id: 'clean', stage: 'building', problem: null }),
				item({
					id: 'shipped-problem',
					stage: 'deployed',
					problem: 'version behind',
					ended_at: new Date(NOW).toISOString(),
				}),
			],
		}
		const sections = buildSections(board, NOW)
		expect(ids(sections.problems)).toEqual(['build-problem', 'queued-problem'])
		expect(ids(sections.active)).toEqual(['clean'])
		expect(ids(sections.queued)).toEqual([])
		expect(ids(sections.done)).toEqual(['shipped-problem'])
	})

	it('pulls claimed_unverified > 0 into problems unless the stage is done', () => {
		const board = {
			items: [
				item({ id: 'claimed-build', stage: 'building', claimed_unverified: 2 }),
				item({ id: 'zero', stage: 'gate', claimed_unverified: 0 }),
				item({ id: 'negative', stage: 'verifying', claimed_unverified: -1 }),
				item({
					id: 'claimed-merged',
					stage: 'merged',
					claimed_unverified: 4,
					ended_at: new Date(NOW).toISOString(),
				}),
			],
		}
		const sections = buildSections(board, NOW)
		expect(ids(sections.problems)).toEqual(['claimed-build'])
		expect(ids(sections.active)).toEqual(['zero', 'negative'])
		expect(ids(sections.done)).toEqual(['claimed-merged'])
	})

	it('routes the plan sample into problems because one checklist row is claimed', () => {
		const sections = buildSections(sampleBoard(), NOW)
		expect(ids(sections.problems)).toEqual(['w5-signed-checklist-amend-void'])
		expect(sections.active).toEqual([])
		const row = sections.problems[0]
		expect(row.title).toBe('W5 signed checklist amend void')
		expect(row.builderLine).toBe('SuperGrok · grok-4.7')
		expect(row.percent).toBe(33)
		expect(row.percentKind).toBe('verified')
		expect(row.claimedUnverified).toBe(1)
		expect(row.elapsedText).toBe('27 min')
		expect(row.now).toBe('Editing apps/nc_gcs/src/components/PreflightChecklist.vue')
		expect(row.verdict).toBe('FIX NEEDED (1 blocker, 4 major)')
		expect(row.branch).toBe('fix/w5-signed-checklist-amend-void')
		expect(row.stageLabel).toBe('Building')
		expect(row.stageClass).toBe('stage-building')
		expect(row.queueText).toBe('')
		expect(row.why).toBe('')
		expect(row.attempts).toEqual([
			{ kind: 'build', n: 1, status: 'ok', ended_at: '2026-11-29T11:30:00-08:00' },
			{ kind: 'gate', n: 1, verdict: 'FIX NEEDED' },
		])
		expect(row.checklist).toEqual([
			{ label: 'F1 shared sign-keys helper', state: 'verified', commit: '2e28ceb6a' },
		])
		expect(JSON.stringify(row)).not.toContain('<')
	})
})

describe('ordering', () => {
	it('orders problems by severity, then oldest activity first', () => {
		const board = {
			items: [
				item({ id: 'orphaned-recent', stage: 'orphaned', last_activity_s: 10 }),
				item({ id: 'failed-old', stage: 'failed', last_activity_s: 100 }),
				item({ id: 'failed-same-a', stage: 'failed', last_activity_s: 5 }),
				item({ id: 'failed-same-b', stage: 'failed', last_activity_s: 5 }),
				item({ id: 'stalled', stage: 'stalled', last_activity_s: 1000 }),
				item({ id: 'fix', stage: 'fix_needed', last_activity_s: 9 }),
				item({ id: 'problem-field', stage: 'building', problem: 'no commits', last_activity_s: 50 }),
				item({ id: 'claimed-old', stage: 'gate', claimed_unverified: 1, last_activity_s: 80 }),
				item({ id: 'claimed-new', stage: 'building', claimed_unverified: 1, last_activity_s: 1 }),
				item({ id: 'failed-unknown', stage: 'failed', last_activity_s: null }),
			],
		}
		const sections = buildSections(board, NOW)
		expect(ids(sections.problems)).toEqual([
			'failed-old',
			'orphaned-recent',
			'failed-same-a',
			'failed-same-b',
			'failed-unknown',
			'stalled',
			'fix',
			'problem-field',
			'claimed-old',
			'claimed-new',
		])
		expect(sections.active).toEqual([])
	})

	it('orders active by oldest activity, null ages last', () => {
		const board = {
			items: [
				item({ id: 'gate', stage: 'gate', last_activity_s: 10 }),
				item({ id: 'merge', stage: 'merge_test', last_activity_s: 100 }),
				item({ id: 'verify', stage: 'verifying', last_activity_s: null }),
				item({ id: 'build', stage: 'building', last_activity_s: 30 }),
			],
		}
		expect(ids(buildSections(board, NOW).active)).toEqual(['merge', 'build', 'gate', 'verify'])
	})

	it('orders queued by position and leaves a null position last', () => {
		const board = {
			items: [
				item({ id: 'third', stage: 'queued', queue: '3' }),
				item({ id: 'first', stage: 'held', queue: '#1 in OpenClaw FU queue' }),
				item({ id: 'unknown', stage: 'queued', queue: null }),
				item({ id: 'tenth', stage: 'queued', queue: '10' }),
				item({ id: 'junk', stage: 'held', queue: 'after the break' }),
			],
		}
		expect(ids(buildSections(board, NOW).queued)).toEqual([
			'first', 'third', 'tenth', 'unknown', 'junk',
		])
	})

	it('keeps done rows from the last 24 h, newest first', () => {
		const iso = (ms) => new Date(ms).toISOString()
		const board = {
			items: [
				item({ id: 'hour', stage: 'merged', ended_at: iso(NOW - 60 * 60 * 1000) }),
				item({ id: 'old', stage: 'deployed', ended_at: iso(NOW - 25 * 60 * 60 * 1000) }),
				item({ id: 'day', stage: 'merged', ended_at: iso(NOW - DAY) }),
				item({ id: 'just-over', stage: 'deployed', ended_at: iso(NOW - DAY - 1000) }),
				item({ id: 'unknown', stage: 'merged' }),
				item({ id: 'yesterday', stage: 'deployed', ended_at: iso(NOW - 23 * 60 * 60 * 1000) }),
			],
		}
		expect(ids(buildSections(board, NOW).done)).toEqual([
			'hour', 'yesterday', 'day', 'unknown',
		])
	})

	it('uses the newest attempt end, then started_at plus elapsed_s', () => {
		const iso = (ms) => new Date(ms).toISOString()
		const board = {
			items: [
				item({
					id: 'attempt-wins',
					stage: 'merged',
					started_at: iso(NOW - 30 * 60 * 60 * 1000),
					elapsed_s: 3600,
					attempts: [
						{ kind: 'build', ended_at: iso(NOW - 30 * DAY) },
						{ kind: 'merge', ended_at: iso(NOW - 60 * 60 * 1000) },
					],
				}),
				item({
					id: 'from-elapsed',
					stage: 'deployed',
					started_at: iso(NOW - 3 * 60 * 60 * 1000),
					elapsed_s: 3600,
				}),
				item({
					id: 'elapsed-too-old',
					stage: 'merged',
					started_at: iso(NOW - 30 * 60 * 60 * 1000),
					elapsed_s: 3600,
				}),
			],
		}
		expect(ids(buildSections(board, NOW).done)).toEqual(['attempt-wins', 'from-elapsed'])
	})
})

describe('needs_sarge', () => {
	it('hides answered and withdrawn asks and puts the recommended option first', () => {
		const board = {
			items: [],
			needs_sarge: [
				{
					id: 'q1',
					item: 'w5-fu-1',
					question: 'Rerun FU-1?',
					options: ['hold', 'rerun', 'move'],
					rec: 'rerun',
					asked_at: '2026-11-29T13:20:00-08:00',
					source: 'chat',
				},
				{
					id: 'q2',
					question: 'Deploy?',
					options: ['approve'],
					answer: 'approve',
					answered_at: '2026-11-29T13:30:00-08:00',
				},
				{ id: 'q3', type: 'ask', question: 'Withdraw me?', options: ['yes'] },
				{ id: 'q3', type: 'withdraw', reason: 'stale' },
				{ id: 'q4', question: 'Answered in chat', answer: '' },
				{ id: 'q5', type: 'ask', question: 'Index rec', options: ['a', 'b', 'c'], rec: 2 },
				{ id: 'q6', question: 'Flagged withdrawn', options: ['leave'], withdrawn: true },
				{ id: 'q7', question: 'Source withdraw', options: ['leave'], source: 'withdraw' },
				{ id: 'q8', type: 'ask', question: 'Open second', options: ['stay', 'go'], rec: 'stay' },
			],
		}
		const rows = buildSections(board, NOW).needsSarge
		expect(rows.map((row) => row.id)).toEqual(['q1', 'q5', 'q8'])
		expect(rows[0]).toEqual({
			id: 'q1',
			item: 'w5-fu-1',
			question: 'Rerun FU-1?',
			options: ['rerun', 'hold', 'move'],
			rec: 'rerun',
			askedAt: '2026-11-29T13:20:00-08:00',
			source: 'chat',
		})
		expect(rows[1].options).toEqual(['c', 'a', 'b'])
		expect(rows[1].rec).toBe('c')
		expect(rows[2].options).toEqual(['stay', 'go'])
		expect(rows[2].rec).toBe('stay')
	})

	it('ignores a missing or garbage needs_sarge list', () => {
		expect(buildSections({ items: [] }, NOW).needsSarge).toEqual([])
		expect(buildSections({ needs_sarge: { not: 'a list' } }, NOW).needsSarge).toEqual([])
		expect(buildSections({ needs_sarge: [null, 'x', 3] }, NOW).needsSarge).toEqual([])
	})
})

describe('toRow', () => {
	it('humanises a missing title and skips a missing model', () => {
		const row = toRow({
			id: 'w5-signed-checklist-amend-void',
			stage: 'building',
			builder_label: 'SuperGrok',
			elapsed_s: null,
		})
		expect(row.title).toBe('W5 signed checklist amend void')
		expect(row.builderLine).toBe('SuperGrok')
		expect(row.elapsedText).toBe('—')
		expect(row.percent).toBeNull()
		expect(row.percentKind).toBe('est')
		expect(row.claimedUnverified).toBe(0)
	})

	it('uses the board title and formats an hour-and-minute elapsed time', () => {
		const row = toRow({
			id: 'ncsim-multi-a',
			title: 'NC Sim multi-vehicle infra (slice A)',
			why: 'Sarge asked for a second SITL.',
			stage: 'merge_test',
			model: 'grok-4.7',
			elapsed_s: 3960,
			percent: 90,
			percent_kind: 'est',
			queue: '#3 in OpenClaw FU queue',
		})
		expect(row.title).toBe('NC Sim multi-vehicle infra (slice A)')
		expect(row.why).toBe('Sarge asked for a second SITL.')
		expect(row.builderLine).toBe('grok-4.7')
		expect(row.elapsedText).toBe('1 h 6 min')
		expect(row.stageLabel).toBe('Merge test')
		expect(row.stageClass).toBe('stage-merge-test')
		expect(row.percentKind).toBe('est')
		expect(row.queueText).toBe('#3 in OpenClaw FU queue')
	})

	it('drops unknown attempt and checklist fields', () => {
		const row = toRow({
			id: 'x',
			stage: 'building',
			attempts: [{ kind: 'build', n: 1, prompt: 'do not show', status: 'ok' }, null],
			checklist: [{ label: 'F1', state: 'pending', secret: 'nope' }, 'nope'],
		})
		expect(row.attempts).toEqual([{ kind: 'build', n: 1, status: 'ok' }])
		expect(row.checklist).toEqual([{ label: 'F1', state: 'pending' }])
		expect(Object.keys(row)).toEqual([
			'id', 'title', 'why', 'stageLabel', 'stageClass', 'builderLine', 'branch',
			'percent', 'percentKind', 'claimedUnverified', 'now', 'elapsedText',
			'verdict', 'queueText', 'attempts', 'checklist',
		])
	})

	it('does not throw on a null item', () => {
		const row = toRow(null)
		expect(row.title).toBe('')
		expect(row.elapsedText).toBe('—')
		expect(row.attempts).toEqual([])
		expect(row.checklist).toEqual([])
	})
})

describe('headerInfo', () => {
	function withUsage(sevenDay, extra = {}) {
		return {
			generated_at: GEN,
			slots: { used: 2, max: 3 },
			claude: {
				five_hour: 0.20,
				seven_day: sevenDay,
				resets: { seven_day: '2026-12-03T04:00:00-08:00' },
				age_s: 1800,
			},
			queues: [{ id: 'fu-queue', paused: true, current: 'X', remaining: 3, runner_alive: true }],
			items: [
				item({ id: 'bad', stage: 'failed' }),
				item({ id: 'claimed', stage: 'building', claimed_unverified: 1 }),
				item({ id: 'ok', stage: 'building' }),
			],
			...extra,
		}
	}

	it('is fresh at 119 s and stale at 121 s', () => {
		const board = withUsage(0.20)
		const fresh = headerInfo(board, GEN_MS + 119 * 1000)
		const stale = headerInfo(board, GEN_MS + 121 * 1000)
		const boundary = headerInfo(board, GEN_MS + 120 * 1000)
		expect(fresh.stale).toBe(false)
		expect(fresh.dataAgeS).toBe(119)
		expect(stale.stale).toBe(true)
		expect(stale.dataAgeS).toBe(121)
		expect(boundary.stale).toBe(false)
		expect(boundary.dataAgeS).toBe(120)
	})

	it('is stale when generated_at is missing or unreadable', () => {
		expect(headerInfo({ schema: 1 }, NOW).stale).toBe(true)
		expect(headerInfo({ schema: 1 }, NOW).dataAgeS).toBeNull()
		expect(headerInfo({ generated_at: 'yesterday' }, NOW).stale).toBe(true)
	})

	it.each([
		[0.84, 'ok'],
		[0.85, 'amber'],
		[0.97, 'amber'],
		[0.98, 'red'],
	])('sets the weekly level for %s to %s', (sevenDay, level) => {
		const info = headerInfo(withUsage(sevenDay), GEN_MS)
		expect(info.claude.level).toBe(level)
		expect(info.claude.sevenDay).toBe(sevenDay)
		expect(info.claude.fiveHour).toBe(0.20)
	})

	it('levels from the weekly value, not the five-hour value', () => {
		const board = withUsage(0.10)
		board.claude.five_hour = 0.99
		expect(headerInfo(board, GEN_MS).claude.level).toBe('ok')
	})

	it('fills slots, reset, age, queue chips and the problem count', () => {
		const info = headerInfo(withUsage(0.92), GEN_MS)
		expect(info.slotsText).toBe('2/3')
		expect(info.claude.resetText).toBe('Thu 4:00 AM PT')
		expect(info.claude.ageText).toBe('30 min')
		expect(info.queueChips).toEqual(['FU queue: 3 left · running X · paused'])
		expect(info.problemCount).toBe(2)
	})

	it('names a dead runner and falls back to the five-hour reset', () => {
		const board = {
			generated_at: GEN,
			claude: {
				five_hour: 0.5,
				seven_day: null,
				resets: { five_hour: '2026-11-29T18:05:00-08:00' },
				age_s: null,
			},
			queues: [{ id: 'fu-queue', paused: false, current: null, remaining: 0, runner_alive: false }],
		}
		const info = headerInfo(board, GEN_MS)
		expect(info.claude.level).toBeNull()
		expect(info.claude.ageText).toBe('—')
		expect(info.claude.resetText).toBe('Sun 6:05 PM PT')
		expect(info.queueChips).toEqual(['FU queue: 0 left · no runner'])
		expect(info.slotsText).toBe('—')
	})

	it('reads the schema from the sidecar {ok, data} wrapper', () => {
		const wrapped = { ok: true, data: sampleBoard(), age_s: 5, stale: false }
		const info = headerInfo(wrapped, GEN_MS + 10 * 1000)
		expect(info.slotsText).toBe('2/3')
		expect(info.dataAgeS).toBe(10)
		expect(info.stale).toBe(false)
		expect(info.problemCount).toBe(1)
		expect(ids(buildSections(wrapped, NOW).problems)).toEqual(['w5-signed-checklist-amend-void'])
	})

	/**
	 * One lane row. enabled defaults on. trial defaults off.
	 *
	 * @param {string} id
	 * @param {string} status
	 * @param {object} [extra]
	 * @return {object}
	 */
	function lane(id, status, extra = {}) {
		return {
			id,
			status,
			enabled: true,
			trial: false,
			...extra,
		}
	}

	it('reads a full freetier object into header chips', () => {
		const lanes = []
		for (let i = 0; i < 8; i++) {
			lanes.push(lane(`b${i}`, i === 0 ? 'Building' : 'building'))
		}
		for (let i = 0; i < 3; i++) {
			lanes.push(lane(`r${i}`, i === 0 ? ' Reviewing ' : 'reviewing'))
		}
		lanes.push(lane('idle-a', 'idle'))
		lanes.push(lane('idle-b', 'idle'))
		lanes.push(lane('flint', 'idle', { trial: true }))
		lanes.push(lane('old', 'disabled', { trial: true, enabled: false }))
		lanes.push(null)
		lanes.push('nope')
		const freetier = {
			or_remaining: 808,
			or_limit: 1000,
			or_floor: 100,
			paid_slots: 9,
			paid_max: 9,
			cooldowns: [
				{ id: 'nvidia', remaining_s: 240 },
				{ id: 'gemini', remaining_s: 1 },
				{ id: 'openrouter', remaining_s: 0 },
				{ id: 'zai', remaining_s: -5 },
				{ id: 'blank' },
				null,
			],
			lanes,
		}
		const board = withUsage(0.92, { freetier })
		const snapshot = JSON.parse(JSON.stringify(board))
		const info = headerInfo(board, GEN_MS)
		expect(info.orRemaining).toBe(808)
		expect(info.orLimit).toBe(1000)
		expect(info.orText).toBe('OR 808/1000')
		expect(info.cooldownCount).toBe(2)
		expect(info.trialCount).toBe(1)
		expect(info.laneBusy).toBe(11)
		expect(info.laneTotal).toBe(14)
		expect(info.freeLine).toBe('Free 11/14 busy · OR 808/1000')
		expect(info.slotsText).toBe('2/3')
		expect(freetierInfo(board)).toEqual({
			orRemaining: 808,
			orLimit: 1000,
			orText: 'OR 808/1000',
			cooldownCount: 2,
			trialCount: 1,
			laneBusy: 11,
			laneTotal: 14,
			freeLine: 'Free 11/14 busy · OR 808/1000',
		})
		expect(board).toEqual(snapshot)
	})

	it('leaves free-tier chips empty when freetier is missing', () => {
		const info = headerInfo(withUsage(0.20), GEN_MS)
		expect(info.orRemaining).toBeNull()
		expect(info.orLimit).toBeNull()
		expect(info.orText).toBe('OR —')
		expect(info.cooldownCount).toBe(0)
		expect(info.trialCount).toBe(0)
		expect(info.laneBusy).toBe(0)
		expect(info.laneTotal).toBe(0)
		expect(info.freeLine).toBe('Free — · OR —')
		expect(info.slotsText).toBe('2/3')
		expect(() => headerInfo({ schema: 1, freetier: null }, NOW)).not.toThrow()
		expect(() => headerInfo({ schema: 1, freetier: 'nope' }, NOW)).not.toThrow()
		expect(() => headerInfo({ schema: 1, freetier: [] }, NOW)).not.toThrow()
		expect(headerInfo({ schema: 1, freetier: null }, NOW).freeLine).toBe('Free — · OR —')
	})

	it('does not count a cooldown whose remaining_s is 0', () => {
		const board = {
			schema: 1,
			generated_at: GEN,
			freetier: {
				or_remaining: 10,
				or_limit: 1000,
				cooldowns: [
					{ id: 'nvidia', remaining_s: 0 },
					{ id: 'gemini', remaining_s: 0 },
					{ id: 'zai', remaining_s: -3 },
					{ id: 'blank' },
					{ id: 'ok', remaining_s: 5 },
				],
				lanes: [
					lane('a', 'building'),
					lane('b', 'cooldown', { trial: true }),
					lane('c', 'disabled', { trial: true, enabled: false }),
				],
			},
		}
		const info = headerInfo(board, GEN_MS)
		expect(info.cooldownCount).toBe(1)
		expect(info.laneBusy).toBe(1)
		expect(info.laneTotal).toBe(2)
		expect(info.trialCount).toBe(1)
		expect(info.orText).toBe('OR 10/1000')
		expect(info.freeLine).toBe('Free 1/2 busy · OR 10/1000')
	})

	it('does not invent paid slots from freetier', () => {
		const withSlots = {
			schema: 1,
			generated_at: GEN,
			slots: { used: 0, max: 3 },
			freetier: { paid_slots: 4, paid_max: 9, or_remaining: 808, or_limit: 1000 },
		}
		expect(headerInfo(withSlots, GEN_MS).slotsText).toBe('0/3')
		expect(headerInfo(withSlots, GEN_MS).orText).toBe('OR 808/1000')
		const noSlots = {
			schema: 1,
			generated_at: GEN,
			freetier: { paid_slots: 1, paid_max: 3, or_remaining: 1, or_limit: 2, lanes: [] },
		}
		expect(headerInfo(noSlots, GEN_MS).slotsText).toBe('—')
		expect(headerInfo(noSlots, GEN_MS).freeLine).toBe('Free 0/0 busy · OR 1/2')
	})

	it('uses a dash chip when only one OpenRouter number is present', () => {
		const info = headerInfo({
			schema: 1,
			generated_at: GEN,
			freetier: {
				or_remaining: 808,
				cooldowns: 'nope',
				lanes: [{ id: 'a', enabled: true, status: 'reviewing' }],
			},
		}, GEN_MS)
		expect(info.orRemaining).toBe(808)
		expect(info.orLimit).toBeNull()
		expect(info.orText).toBe('OR —')
		expect(info.cooldownCount).toBe(0)
		expect(info.laneBusy).toBe(1)
		expect(info.laneTotal).toBe(1)
		expect(info.freeLine).toBe('Free 1/1 busy · OR —')
		const junk = headerInfo({
			schema: 1,
			freetier: { or_remaining: true, or_limit: false, lanes: { id: 'not-a-list' } },
		}, NOW)
		expect(junk.orRemaining).toBeNull()
		expect(junk.orLimit).toBeNull()
		expect(junk.freeLine).toBe('Free 0/0 busy · OR —')
	})
})

describe('checklistRowState', () => {
	it('is done only when verified and the commit is a full hash', () => {
		expect(checklistRowState({ state: 'verified', commit: '2e28ceb6a' })).toBe('done')
		expect(checklistRowState({ state: 'VERIFIED', commit: 'abc1234' })).toBe('done')
		expect(checklistRowState({ state: 'done', commit: 'a'.repeat(40) })).toBe('done')
	})

	it('is claimed when the row is done without a verified commit', () => {
		expect(checklistRowState({ state: 'verified', commit: null })).toBe('claimed')
		expect(checklistRowState({ state: 'verified', commit: 'ABC1234' })).toBe('claimed')
		expect(checklistRowState({ state: 'verified', commit: 'abc123' })).toBe('claimed')
		expect(checklistRowState({ state: 'done', commit: '' })).toBe('claimed')
		expect(checklistRowState({ state: 'claimed', commit: 'abcdef0' })).toBe('claimed')
		expect(checklistRowState({ state: 'claimed_unverified', commit: 'abc1234' })).toBe('claimed')
	})

	it('passes pending and dropped through', () => {
		expect(checklistRowState({ state: 'pending' })).toBe('pending')
		expect(checklistRowState({ state: 'dropped', commit: 'abc1234' })).toBe('dropped')
		expect(checklistRowState(null)).toBe('pending')
		expect(checklistRowState({})).toBe('pending')
	})
})

describe('commitUrl', () => {
	it('builds a vdroners commit url for a full hash and a safe repo', () => {
		expect(commitUrl('2e28ceb6a', 'nc-tower')).toBe(
			'https://github.com/vdroners/nc-tower/commit/2e28ceb6a',
		)
		expect(commitUrl('a'.repeat(40), 'NC_GCS.repo')).toBe(
			`https://github.com/vdroners/NC_GCS.repo/commit/${'a'.repeat(40)}`,
		)
		expect(commitUrl('abc1234', 'nc-tower')).toBe(
			'https://github.com/vdroners/nc-tower/commit/abc1234',
		)
	})

	it.each([
		['ABC1234', 'nc-tower'],
		['abc123', 'nc-tower'],
		['a'.repeat(41), 'nc-tower'],
		['abc1234;rm', 'nc-tower'],
		['abc1234', 'nc tower'],
		['abc1234', 'foo/bar'],
		['abc1234', 'nc-tower;rm'],
		['abc1234', ''],
		['abc1234', '../nc-tower'],
		[' abc1234', 'nc-tower'],
	])('rejects %s in %s', (hash, repo) => {
		expect(commitUrl(hash, repo)).toBeNull()
	})

	it('rejects non-strings', () => {
		expect(commitUrl(0xabc1234, 'nc-tower')).toBeNull()
		expect(commitUrl('abc1234', null)).toBeNull()
	})
})

describe('garbage boards', () => {
	const empty = {
		needsSarge: [],
		problems: [],
		active: [],
		queued: [],
		done: [],
	}

	it.each([null, undefined, 'garbage', 3, true, [], { items: null }, { items: 'nope', needs_sarge: 1 }])(
		'returns empty sections for %j',
		(board) => {
			expect(buildSections(board, NOW)).toEqual(empty)
		},
	)

	it('skips junk items and does not throw', () => {
		const board = {
			items: [null, 1, 'x', item({ id: 'real', stage: 'queued', queue: '2' })],
			needs_sarge: null,
			extra: { html: '<script>' },
		}
		const sections = buildSections(board, NOW)
		expect(ids(sections.queued)).toEqual(['real'])
		expect(sections.problems).toEqual([])
	})

	it('does not mutate the board', () => {
		const board = sampleBoard()
		const snapshot = JSON.parse(JSON.stringify(board))
		buildSections(board, NOW)
		headerInfo(board, GEN_MS)
		expect(board).toEqual(snapshot)
	})

	it('gives a stale empty header for a null board', () => {
		expect(headerInfo(null, NOW)).toEqual({
			slotsText: '—',
			claude: {
				fiveHour: null,
				sevenDay: null,
				resetText: '—',
				ageText: '—',
				level: null,
			},
			dataAgeS: null,
			stale: true,
			queueChips: [],
			problemCount: 0,
			orRemaining: null,
			orLimit: null,
			orText: 'OR —',
			cooldownCount: 0,
			trialCount: 0,
			laneBusy: 0,
			laneTotal: 0,
			freeLine: 'Free — · OR —',
		})
		expect(() => headerInfo('nope', NOW)).not.toThrow()
		expect(headerInfo(undefined).stale).toBe(true)
	})
})

describe('TU blocks', () => {
	const routes = [{ id: 'claude', state: 'unknown' }]
	const grades = [{ id: 'glm53', grade: 'U' }]
	const held = { batches: [{ id: 'alf28' }], ungrouped: [], as_of: '2026-11-30 14:55:00 PT' }
	const reasons = [{ cause: 'rate_limit', count: 1 }]
	const cost = { label: 'CLI-reported, not cash', routes: {}, uncosted_runs: 0 }

	it('omits blocks that are absent', () => {
		expect(boardBlocks({ schema: 1, items: [] })).toEqual({})
		expect(boardBlocks(null)).toEqual({})
		const info = headerInfo({ schema: 1, slots: { used: 1, max: 3 } }, NOW)
		expect(info.slotsText).toBe('1/3')
		expect(info.routes).toBeUndefined()
		expect(info.grades).toBeUndefined()
		expect(info.held_batches).toBeUndefined()
		expect(info.reason_groups).toBeUndefined()
		expect(info.cli_cost).toBeUndefined()
	})

	it('copies present blocks and leaves the board unchanged', () => {
		const board = { schema: 1, routes, grades, held_batches: held, reason_groups: reasons, cli_cost: cost }
		const snapshot = JSON.parse(JSON.stringify(board))
		expect(boardBlocks(board)).toEqual({
			routes, grades, held_batches: held, reason_groups: reasons, cli_cost: cost,
		})
		const info = headerInfo(board, NOW)
		expect(info.routes).toEqual(routes)
		expect(info.grades).toEqual(grades)
		expect(info.held_batches).toEqual(held)
		expect(info.reason_groups).toEqual(reasons)
		expect(info.cli_cost).toEqual(cost)
		expect(info.slotsText).toBe('—')
		expect(board).toEqual(snapshot)
	})

	it('drops a block whose type is wrong', () => {
		const board = {
			schema: 1,
			routes: 'nope',
			grades: { id: 'glm53' },
			held_batches: [],
			reason_groups: { cause: 'rate_limit' },
			cli_cost: [],
		}
		expect(boardBlocks(board)).toEqual({})
		expect(headerInfo(board, NOW).routes).toBeUndefined()
	})

	it('unwraps an API envelope and does not treat the envelope as the board', () => {
		const data = { routes, grades: [] }
		const wrapped = { ok: true, data }
		expect(boardBlocks(wrapped)).toEqual({ routes, grades: [] })
		expect(wrapped.data).toBe(data)
		expect(boardBlocks({ ok: true, schema: 1, data: { routes } }).routes).toBeUndefined()
	})
})
