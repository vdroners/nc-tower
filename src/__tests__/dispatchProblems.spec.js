import { afterEach, describe, expect, it, vi } from 'vitest'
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

function mountBoard(dispatch) {
	const el = document.createElement('div')
	document.body.appendChild(el)
	const board = dispatch === null ? {} : { dispatch: { read_at: Math.floor(NOW / 1000), ...dispatch } }
	const vm = new Vue({ render: (h) => h(DispatchBoard, { props: { board, nowMs: NOW } }) }).$mount(el)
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
			alerts: [
				{ id: 'x1', kind: 'usage_stop', severity: 'warn', slice: 'u1', ts: iso(HOUR), text: 'usage stop hit' },
				{ id: 'x2', kind: 'info', slice: 'u2', ts: iso(HOUR), text: 'rate limit' },
				{ id: 'x3', kind: 'stalled', slice: 's1', ts: iso(HOUR), text: 'no progress' },
			],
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
			alerts: [{ id: 'x', kind: 'gate_fail', slice: 'h', ts: iso(HOUR), text: 'gate failed on lint' }],
		})
		expect(group(vm, 'gate fail').textContent).toContain('alert: gate failed on lint')
	})

	it('collapses a >24h alert and the button reveals it', async () => {
		const vm = mountBoard({
			slices: [sl('old', 'building'), sl('new', 'held')],
			alerts: [{ id: 'x', kind: 'stalled', slice: 'old', ts: iso(30 * HOUR), text: 'stalled' }],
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

	it('a problem with no timestamp stays open', () => {
		const vm = mountBoard({ slices: [sl('nt', 'building')], alerts: [{ id: 'x', kind: 'stalled', slice: 'nt', text: 'stalled' }] })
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
			alerts: [{ id: 'x', kind: 'stalled', slice: 'h', ts: iso(HOUR), text: markup }],
		})
		expect(vm.$el.querySelector('img')).toBeNull()
		expect(vm.$el.textContent).toContain(markup)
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
