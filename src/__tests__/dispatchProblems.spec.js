import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Vue from 'vue'
import DispatchBoard from '../components/work/DispatchBoard.vue'
import Work from '../views/Work.vue'
import { fetchBoard } from '../services/workboard.js'

vi.mock('../services/workboard.js', async () => {
	const actual = await vi.importActual('../services/workboard.js')
	return { ...actual, fetchBoard: vi.fn() }
})

const mounted = []
const NOW = Date.parse('2026-12-15T20:00:00Z')
const iso = (agoMs) => new Date(NOW - agoMs).toISOString()
const HOUR = 3600 * 1000

const sl = (id, column, extra = {}) => ({
	id, column, step: { name: 'build', label: 'Build' }, waiting: { kind: 'none', text: '' },
	priority: 'normal', branch: `feat/${id}`, free_rescue: null, ...extra,
})

const read = (items) => ({ read: true, items })

function mountBoard(dispatch, nowMs = NOW) {
	const el = document.createElement('div')
	document.body.appendChild(el)
	const board = dispatch === null ? {} : { dispatch: { read_at: Math.floor(NOW / 1000), ...dispatch } }
	const vm = new Vue({ render: (h) => h(DispatchBoard, { props: { board, nowMs } }) }).$mount(el)
	mounted.push(vm)
	return vm
}

const group = (vm, cause) => vm.$el.querySelector(`[data-cause="${cause}"]`)

afterEach(() => {
	for (const vm of mounted) {
		vm.$destroy()
		vm.$el.remove()
	}
	mounted.length = 0
})

describe('DispatchBoard problems', () => {
	it('groups each cause with its count, skips empty groups', () => {
		const vm = mountBoard({
			slices: [
				sl('a', 'building'),
				sl('u1', 'building'), sl('u2', 'building'),
				sl('n1', 'held', { waiting: { kind: 'no_commits', text: '' } }),
				sl('g1', 'fix', { waiting: { kind: 'gate', text: 'gate failed' } }),
				sl('s1', 'building'),
				sl('t1', 'held', { waiting: { kind: 'x', text: 'timed out' } }),
				sl('o1', 'held'),
			],
			alerts: read([
				{ id: 'x1', kind: 'usage_stop', severity: 'warn', slice: 'u1', ts: iso(HOUR), text: 'usage stop hit' },
				{ id: 'x2', kind: 'info', slice: 'u2', ts: iso(HOUR), text: 'rate limit' },
				{ id: 'x3', kind: 'stalled', slice: 's1', ts: iso(HOUR), text: 'no progress' },
			]),
		})
		const counts = {}
		for (const el of vm.$el.querySelectorAll('[data-cause]')) {
			counts[el.getAttribute('data-cause')] = el.querySelectorAll('[data-slice]').length
		}
		expect(counts).toEqual({ 'usage stop': 2, 'no commits': 1, 'gate fail': 1, stalled: 1, timeout: 1, other: 1 })
		expect([...vm.$el.querySelectorAll('[data-cause]')].map((e) => e.getAttribute('data-cause')))
			.toEqual(['usage stop', 'no commits', 'gate fail', 'stalled', 'timeout', 'other'])
		expect(vm.$el.querySelector('[data-slice="a"]').closest('[data-testid="dispatch-problems"]')).toBeNull()
		expect(vm.$el.querySelector('[data-testid="dispatch-older-toggle"]')).toBeNull()
	})

	it('shows a held slice with its alert text', () => {
		const vm = mountBoard({
			slices: [sl('h', 'held')],
			alerts: read([{ id: 'x', kind: 'gate_fail', slice: 'h', ts: iso(HOUR), text: 'gate failed on lint' }]),
		})
		expect(group(vm, 'gate fail').textContent).toContain('alert: gate failed on lint')
	})

	it('collapses a >24h alert and the button reveals it', async () => {
		const vm = mountBoard({
			slices: [sl('old', 'building'), sl('new', 'held')],
			alerts: read([{ id: 'x', kind: 'stalled', slice: 'old', ts: iso(30 * HOUR), text: 'stalled' }]),
		})
		const problems = vm.$el.querySelector('[data-testid="dispatch-problems"]')
		expect(problems.querySelector('[data-slice="old"]')).toBeNull()
		const btn = vm.$el.querySelector('[data-testid="dispatch-older-toggle"]')
		expect(btn.textContent).toContain('1 older')
		btn.click()
		await Vue.nextTick()
		expect(vm.$el.querySelector('[data-testid="dispatch-older"] [data-slice="old"]')).toBeTruthy()
		btn.click()
		await Vue.nextTick()
		expect(vm.$el.querySelector('[data-testid="dispatch-older"]')).toBeNull()
	})

	it('superseded goes to the collapsed list', () => {
		const vm = mountBoard({ slices: [sl('sup', 'held', { waiting: { kind: 'superseded', text: '' } })] })
		expect(vm.$el.querySelector('[data-testid="dispatch-older-toggle"]')).toBeTruthy()
		expect(group(vm, 'other')).toBeNull()
	})

	it.each([
		['hold_manual', 'not superseded'], ['hold_manual', 'this slice has not been superseded'],
		['hold_manual', 'retry if superseded'], ['hold_manual', 'superseded if the next job lands'],
		['hold_manual', 'superseded by r2 only if approved'], ['not_superseded', ''],
	])('keeps an untimestamped hold open for %s / %s', (kind, text) => {
		const vm = mountBoard({ slices: [sl('current', 'held', { waiting: { kind, text } })] })
		expect(vm.$el.querySelector('[data-cause="other"] [data-slice="current"]')).toBeTruthy()
		expect(vm.$el.querySelector('[data-testid="dispatch-older-toggle"]')).toBeNull()
	})

	it.each(['Superseded', 'Superseded by c2', 'This slice has been superseded.'])('collapses an explicit statement %j', async (text) => {
		const vm = mountBoard({ slices: [sl('prior', 'held', { waiting: { kind: 'hold_manual', text } })] })
		expect(group(vm, 'other')).toBeNull()
		vm.$el.querySelector('[data-testid="dispatch-older-toggle"]').click()
		await Vue.nextTick()
		expect(vm.$el.querySelector('[data-testid="dispatch-older"] [data-slice="prior"]')).toBeTruthy()
	})

	it('a problem with no timestamp stays open', () => {
		const vm = mountBoard({ slices: [sl('nt', 'building')], alerts: read([{ id: 'x', kind: 'stalled', slice: 'nt', text: 'stalled' }]) })
		expect(group(vm, 'stalled').querySelector('[data-slice="nt"]')).toBeTruthy()
		expect(vm.$el.querySelector('[data-testid="dispatch-older-toggle"]')).toBeNull()
	})

	it('no dispatch block: no reading, no Problems section or zeros', () => {
		const vm = mountBoard(null)
		expect(vm.$el.querySelector('[data-testid="dispatch-no-reading"]')).toBeTruthy()
		expect(vm.$el.querySelector('[data-testid="dispatch-problems"]')).toBeNull()
		expect(vm.$el.textContent).not.toContain('Problems')
	})

	it('alert text with an img string renders as text', () => {
		const markup = '<img src=x onerror=alert(1)>'
		const vm = mountBoard({
			slices: [sl('h', 'held')],
			alerts: read([{ id: 'x', kind: 'stalled', slice: 'h', ts: iso(HOUR), text: markup }]),
		})
		expect(vm.$el.querySelector('img')).toBeNull()
		expect(vm.$el.textContent).toContain(markup)
	})

	// Malformed or impossible times. The clock is far past every one of them, so
	// any that is rolled over or guessed at would collapse the problem.
	it.each([
		'2026-13-01 10:00:00', '2026-00-10 10:00:00', '2026-02-30 10:00:00', '2026-02-29 10:00:00',
		'2026-04-31T10:00:00Z', '2026-02-30T10:00:00-08:00', '2026-02-30', '2026-01-01 24:00:00',
		'2026-01-01 10:60:00', '2026-01-01 10:00:60', '2026-01-01T10:00:00+99:00', '0001-01-01 00:00:00',
		'lane 5', '2026-1-5 10:00', 'soon', '',
	])('an unusable time %j stays open in free_rescue.at and alert.ts', (bad) => {
		const later = Date.parse('2029-02-01T00:00:00Z')
		const inputs = [
			{ slices: [sl('h', 'held', { free_rescue: { id: 'r', at: bad } })] },
			{ slices: [sl('h', 'held')], alerts: read([{ kind: 'failed', slice: 'h', ts: bad, text: 'exit 1' }]) },
		]
		for (const input of inputs) {
			const vm = mountBoard(input, later)
			expect(group(vm, 'other').querySelector('[data-slice="h"]')).toBeTruthy()
			expect(vm.$el.querySelector('[data-testid="dispatch-older-toggle"]')).toBeNull()
		}
		const sup = mountBoard({
			slices: [sl('h', 'held', { free_rescue: { id: 'r', at: bad }, waiting: { kind: 'superseded', text: '' } })],
		}, later)
		expect(sup.$el.querySelector('[data-testid="dispatch-older-toggle"]')).toBeTruthy()
	})

	it.each(['free_rescue.at', 'alert.ts'])('keeps a hold open for a nonexistent Pacific time in %s', (field) => {
		const at = '2026-03-08 02:30:00'
		const input = field === 'free_rescue.at'
			? { slices: [sl('h', 'held', { free_rescue: { at } })] }
			: { slices: [sl('h', 'held')], alerts: read([{ kind: 'failed', slice: 'h', ts: at }]) }
		const vm = mountBoard(input, Date.parse('2026-03-09T10:00:00Z'))
		expect(vm.$el.querySelector('[data-cause="other"] [data-slice="h"]')).toBeTruthy()
		expect(vm.$el.querySelector('[data-testid="dispatch-older-toggle"]')).toBeNull()
	})

	it.each([
		['2026-03-08 01:59:59.500', '2026-03-09T09:59:59.500Z'],
		['2026-03-08 03:00:00', '2026-03-09T10:00:00Z'],
		['2026-03-08T02:30:00-08:00', '2026-03-09T10:30:00Z'],
	])('ages a valid time %s at its exact 24-hour boundary', (at, boundary) => {
		const slices = [sl('h', 'held', { free_rescue: { at } })]
		const cutoff = Date.parse(boundary)
		expect(group(mountBoard({ slices }, cutoff), 'other')).toBeTruthy()
		expect(mountBoard({ slices }, cutoff + 1).$el.querySelector('[data-testid="dispatch-older-toggle"]')).toBeTruthy()
	})

	it.each([
		'2028-02-29 10:00:00', '2028-02-29T10:00:00.123456-08:00', '2028-02-29T18:00:00Z', '2028-02-29T18:00Z', '2028-02-29T23:30:00+0530',
	])('a real time %j still collapses after 24h', (at) => {
		const slices = [sl('h', 'held', { free_rescue: { at } })]
		const cutoff = Date.parse('2028-03-01T18:00:00Z')
		expect(group(mountBoard({ slices }, cutoff), 'other')).toBeTruthy()
		expect(group(mountBoard({ slices }, cutoff + 1000), 'other')).toBeNull()
	})

	it.each([
		['gate', 'waiting on gate'], ['gate', 'failed to push'], ['hold_text', 'gate passed, failed to push'],
		['hold_text', 'retry if the gate fails'], ['hold_manual', 'install dependencies'],
		['hold_manual', 'has not stalled'], ['hold_manual', 'fix stall detector'],
		['hold_manual', 'raise the timeout to 30m'], ['hold_manual', "hasn't timed out"],
		['hold_manual', 'timeout: 30m configured'], ['hold_manual', 'gate fail threshold changed'],
		['hold_manual', 'configure gate fail'], ['gate_fail_threshold', ''],
		['hold_manual', 'settings: timeout'], ['hold_manual', 'rate limit: 10 per minute'],
		['hold_manual', 'waiting on overage approval'], ['hold_manual', 'add a rate limit to the API'],
		['usage_gate', 'waiting on paid usage'], ['hold_manual', 'no commits until Monday'],
	])('waiting %s / %s reports no failure: other', (kind, text) => {
		const vm = mountBoard({ slices: [sl('h', 'held', { waiting: { kind, text } })] })
		expect([...vm.$el.querySelectorAll('[data-cause]')].map((e) => e.getAttribute('data-cause'))).toEqual(['other'])
	})

	it.each([
		['timeout', 'timeout'], ['gate_fail', 'gate fail'], ['usage_stop', 'usage stop'],
		['no_commits', 'no commits'], ['stalled', 'stalled'],
	])('recognizes exact %s codes in waiting and alert kinds', (kind, cause) => {
		const vm = mountBoard({
			slices: [sl('wait', 'held', { waiting: { kind, text: '' } }), sl('alert', 'building')],
			alerts: read([{ kind, slice: 'alert', text: '' }]),
		})
		expect(group(vm, cause).querySelectorAll('[data-slice]')).toHaveLength(2)
	})

	it.each([
		['gate r2 failed on lint', 'gate fail'], ['gate verdict: FIX NEEDED', 'gate fail'], ['gate: FAIL', 'gate fail'], ['failed at the gate', 'gate fail'], ['gate failure on lint', 'gate fail'],
		['builder stalled for 20m', 'stalled'], ['stall detected', 'stalled'],
		['timeout after 45m', 'timeout'], ['exit 124: timeout', 'timeout'], ['build timed out', 'timeout'],
		['daily quota exceeded', 'usage stop'], ['hit the rate limit', 'usage stop'], ['rate-limited', 'usage stop'],
		['exit 0, no commits', 'no commits'], ['finished with no commits', 'no commits'],
	])('failed alert %j goes under %s', (text, cause) => {
		const vm = mountBoard({ slices: [sl('h', 'held')], alerts: read([{ kind: 'failed', slice: 'h', ts: iso(HOUR), text }]) })
		expect([...vm.$el.querySelectorAll('[data-cause]')].map((e) => e.getAttribute('data-cause'))).toEqual([cause])
	})

	it('an unread alerts list names no slice', () => {
		const vm = mountBoard({
			slices: [sl('a', 'building')],
			alerts: { read: false, items: null },
		})
		expect(vm.$el.querySelector('[data-testid="dispatch-problems"]')).toBeNull()
	})

	describe.each(['America/Los_Angeles', 'UTC', 'Asia/Kolkata'])('offsetless source times, viewer in %s', (zone) => {
		const before = process.env.TZ
		beforeEach(() => {
			process.env.TZ = zone
		})
		afterEach(() => {
			if (before === undefined) {
				delete process.env.TZ
			} else {
				process.env.TZ = before
			}
		})

		// 2026-12-15 10:00:00 Pacific (PST) is 18:00:00Z.
		const cutoff = Date.parse('2026-12-16T18:00:00Z')
		const inputs = {
			'free_rescue.at': { slices: [sl('h', 'held', { free_rescue: { at: '2026-12-15 10:00:00' } })] },
			'alert.ts': {
				slices: [sl('h', 'held')],
				alerts: read([{ kind: 'failed', slice: 'h', ts: '2026-12-15 10:00:00', text: 'timed out' }]),
			},
		}

		it.each(Object.keys(inputs))('%s collapses only after 24h', (field) => {
			const at = mountBoard(inputs[field], cutoff)
			expect(at.$el.querySelector('[data-cause] [data-slice="h"]')).toBeTruthy()
			expect(at.$el.querySelector('[data-testid="dispatch-older-toggle"]')).toBeNull()
			const past = mountBoard(inputs[field], cutoff + 1000)
			expect(past.$el.querySelector('[data-cause]')).toBeNull()
			expect(past.$el.querySelector('[data-testid="dispatch-older-toggle"]')).toBeTruthy()
		})
	})

	it('Work still exposes exactly one Pipeline tab', async () => {
		fetchBoard.mockResolvedValue({ schema: 1, items: [], needs_sarge: [], dispatch: { read_at: Math.floor(NOW / 1000), slices: [] } })
		const el = document.createElement('div')
		document.body.appendChild(el)
		const vm = new Vue({ render: (h) => h(Work) }).$mount(el)
		mounted.push(vm)
		await vi.waitFor(() => {
			if (!vm.$el.querySelector('[data-view="detail"]')) throw new Error('loading')
		})
		vm.$el.querySelector('[data-view="detail"]').click()
		await Vue.nextTick()
		const tabs = [...vm.$el.querySelectorAll('.nc-tower-work-tabs__btn')].map((e) => e.getAttribute('data-tab'))
		expect(tabs.filter((t) => t === 'pipeline')).toHaveLength(1)
		expect(tabs).toEqual(['queue', 'free', 'pipeline'])
		expect(vm.$el.textContent).not.toContain('Pipeline tab')
	})
})
