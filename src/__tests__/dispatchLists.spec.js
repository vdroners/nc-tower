import { describe, expect, it } from 'vitest'
import Vue from 'vue'
import NeedsSargeList from '../components/work/NeedsSargeList.vue'
import LandedList from '../components/work/LandedList.vue'
import AlertsList from '../components/work/AlertsList.vue'
import DispatchBoard from '../components/work/DispatchBoard.vue'

const NOW = Date.parse('2026-12-15T20:00:00Z')

function mountList(component, rows) {
	const el = document.createElement('div')
	return new Vue({ render: (h) => h(component, { props: { rows, nowMs: NOW } }) }).$mount(el)
}

function mountBoard(board) {
	const el = document.createElement('div')
	return new Vue({ render: (h) => h(DispatchBoard, { props: { board, nowMs: NOW } }) }).$mount(el)
}

// TFS-14 item shapes as the sidecar allowlist forwards them (sidecar/workboard.py _d_fill_*).
const GRANT = { id: 'grant:tower-19', kind: 'grant', slice: 'tower-19', branch: 'feat/tower-19', repo: 'nc-tower', since: '2026-12-15T19:55:00Z', detail: 'awaiting Sarge grant (ALLOW_SENSITIVE_LAND)' }
const LANDED = { slice: 'tower-18', outcome: 'landed', branch: 'feat/tower-18', repo: 'nc-tower', commit: '35f7dd49e644', ts: '2026-12-15T19:58:00Z', note: 'merged after r2' }
const ALERT = { id: 'failed:tower-17', kind: 'failed', severity: 'error', slice: 'tower-17', ts: '2026-12-15T18:00:00Z', text: 'Check <img id="injected" src="x"> before continuing' }

function reading(items) {
	return { read: true, items, count: items.length, truncated: false }
}
const NO_READING = { read: false, items: null }

describe('read-only dispatch lists (TFS-14 items)', () => {
	it('mounts one grant row: slice, detail, since and age, no Grant button', () => {
		const vm = mountList(NeedsSargeList, [GRANT])
		const text = vm.$el.textContent
		expect(text).toContain('tower-19')
		expect(text).toContain('awaiting Sarge grant (ALLOW_SENSITIVE_LAND)')
		expect(text).toContain('2026-12-15T19:55:00Z')
		expect(vm.$el.querySelector('[data-stale="false"]').textContent).toBe('5m old')
		expect(vm.$el.querySelector('[data-kind="grant"]')).not.toBeNull()
		expect(vm.$el.querySelector('button')).toBeNull()
		vm.$destroy()
	})

	it('mounts one landed history row: slice, outcome, branch, commit, ts, note, no Land button', () => {
		const vm = mountList(LandedList, [LANDED, { ...LANDED, slice: 'tower-ext', outcome: 'merged_external', commit: undefined, note: undefined }])
		const rows = vm.$el.querySelectorAll('li')
		expect(rows).toHaveLength(2)
		const first = rows[0].textContent
		for (const part of ['tower-18', 'landed', 'feat/tower-18', '35f7dd49e644', '2026-12-15T19:58:00Z', '2m old', 'merged after r2']) {
			expect(first).toContain(part)
		}
		expect(rows[1].textContent).toContain('merged outside the dispatcher')
		expect(vm.$el.querySelector('button')).toBeNull()
		vm.$destroy()
	})

	it('mounts alert text (with <) as a text node, with slice, ts and a stale mark, no buttons', () => {
		const vm = mountList(AlertsList, [ALERT])
		expect(vm.$el.textContent).toContain(ALERT.text)
		expect(vm.$el.textContent).toContain('tower-17')
		expect(vm.$el.textContent).toContain('2026-12-15T18:00:00Z')
		expect(vm.$el.querySelector('#injected')).toBeNull()
		expect(vm.$el.querySelector('img')).toBeNull()
		expect(vm.$el.querySelector('[data-severity="error"]')).not.toBeNull()
		expect(vm.$el.querySelector('[data-stale="true"]').textContent).toBe('stale — 2h old')
		expect(vm.$el.querySelector('button')).toBeNull()
		vm.$destroy()
	})

	it.each([
		[NeedsSargeList, { ...GRANT, since: 'after lunch' }, 'after lunch'],
		[LandedList, { ...LANDED, ts: 'yesterday-ish' }, 'yesterday-ish'],
		[AlertsList, { ...ALERT, ts: 'not a time' }, 'not a time'],
	])('shows an unparseable time as raw text with no age and no zero', (component, row, raw) => {
		const vm = mountList(component, [row])
		expect(vm.$el.textContent).toContain(raw)
		expect(vm.$el.querySelector('[data-stale]')).toBeNull()
		expect(vm.$el.textContent).not.toMatch(/\b0s old|\bold\b/)
		vm.$destroy()
	})

	it.each([
		[NeedsSargeList, 'Nothing is waiting on you.'],
		[LandedList, 'No landed rows in this reading.'],
		[AlertsList, 'No alerts.'],
	])('uses a distinct empty sentence', (component, sentence) => {
		const empty = mountList(component, [])
		expect(empty.$el.textContent).toContain(sentence)
		expect(empty.$el.textContent).not.toContain('no reading')
		empty.$destroy()
		const missing = mountList(component, null)
		expect(missing.$el.textContent).toContain('no reading')
		expect(missing.$el.textContent).not.toContain(sentence)
		missing.$destroy()
	})
})

describe('DispatchBoard feeds the lists from board.dispatch', () => {
	const slices = [{ id: 'tower-18', column: 'landed', branch: 'feat/tower-18' }]

	it('renders board.dispatch.needs_sarge / landed / alerts, not the top-level needs_sarge array', () => {
		const vm = mountBoard({
			needs_sarge: [{ id: 'old-1', question: 'Old top-level ask', asked_at: '2026-12-15T19:00:00Z' }],
			dispatch: {
				read: true,
				read_at: Math.floor(NOW / 1000) - 60,
				slices,
				needs_sarge: reading([GRANT]),
				landed: reading([LANDED]),
				alerts: reading([ALERT]),
			},
		})
		const needs = vm.$el.querySelector('.nc-tower-needs-sarge-list').textContent
		const landed = vm.$el.querySelector('.nc-tower-landed-list').textContent
		const alerts = vm.$el.querySelector('.nc-tower-alerts-list')
		expect(needs).toContain('awaiting Sarge grant')
		expect(needs).toContain('5m old')
		expect(landed).toContain('35f7dd49e644')
		expect(landed).toContain('merged after r2')
		expect(alerts.textContent).toContain(ALERT.text)
		expect(alerts.querySelector('img')).toBeNull()
		expect(alerts.querySelector('[data-stale="true"]').textContent).toContain('stale')
		expect(vm.$el.textContent).not.toContain('Old top-level ask')
		expect(vm.$el.querySelector('.nc-tower-dispatch-board__lists button')).toBeNull()
		vm.$destroy()
	})

	it('each list stands on its own read flag: null read shows "no reading" for that list only', () => {
		const vm = mountBoard({
			needs_sarge: [],
			dispatch: { read: true, read_at: Math.floor(NOW / 1000), slices, needs_sarge: NO_READING, landed: reading([LANDED]), alerts: { read: true, items: null } },
		})
		const lists = vm.$el.querySelector('.nc-tower-dispatch-board__lists')
		expect(lists.querySelector('.nc-tower-needs-sarge-list').textContent).toContain('no reading')
		expect(lists.querySelector('.nc-tower-needs-sarge-list').textContent).not.toContain('Nothing is waiting on you.')
		expect(lists.querySelector('.nc-tower-alerts-list').textContent).toContain('no reading')
		expect(lists.querySelector('.nc-tower-alerts-list').textContent).not.toContain('No alerts.')
		expect(lists.querySelector('.nc-tower-landed-list').textContent).toContain('tower-18')
		expect(lists.querySelector('.nc-tower-landed-list').textContent).not.toContain('no reading')
		vm.$destroy()
	})

	it('an empty read shows each list\'s own empty sentence', () => {
		const vm = mountBoard({
			dispatch: { read: true, read_at: Math.floor(NOW / 1000), slices: [], needs_sarge: reading([]), landed: reading([]), alerts: reading([]) },
		})
		const lists = vm.$el.querySelector('.nc-tower-dispatch-board__lists').textContent
		expect(lists).toContain('Nothing is waiting on you.')
		expect(lists).toContain('No landed rows in this reading.')
		expect(lists).toContain('No alerts.')
		expect(lists).not.toContain('no reading')
		vm.$destroy()
	})

	it('an empty top-level needs_sarge array is not an alerts reading: no dispatch lists = "no reading" x3', () => {
		for (const board of [{}, { needs_sarge: [] }, { needs_sarge: [], dispatch: { read: true, slices: [] } }]) {
			const vm = mountBoard(board)
			const lists = vm.$el.querySelector('.nc-tower-dispatch-board__lists').textContent
			expect(lists).not.toContain('Nothing is waiting on you.')
			expect(lists).not.toContain('No alerts.')
			expect(lists).not.toContain('No landed rows')
			expect(lists.match(/no reading/g)).toHaveLength(3)
			vm.$destroy()
		}
	})

	it('reads board.data.dispatch when the board is wrapped', () => {
		const vm = mountBoard({ data: { dispatch: { read: true, slices: [], alerts: reading([ALERT]) } } })
		expect(vm.$el.querySelector('.nc-tower-alerts-list').textContent).toContain('tower-17')
		vm.$destroy()
	})
})
