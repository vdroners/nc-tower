import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Vue from 'vue'
import { fetchBoard } from '../services/workboard.js'
import DispatchBoard from '../components/work/DispatchBoard.vue'
import Work from '../views/Work.vue'

vi.mock('../services/workboard.js', async () => {
	const actual = await vi.importActual('../services/workboard.js')
	return {
		...actual,
		fetchBoard: vi.fn(),
	}
})

const mounted = []
const NOW = Date.parse('2026-12-14T20:00:00Z')

/**
 * @param {number} agoMs
 * @return {number} epoch seconds
 */
function readAtAgo(agoMs) {
	return Math.floor((NOW - agoMs) / 1000)
}

/**
 * @param {object} [extra]
 * @return {object}
 */
function board(extra = {}) {
	return {
		schema: 1,
		generated_at: '2026-12-14T19:59:00Z',
		slots: { used: 1, max: 3 },
		claude: { five_hour: 0.2, seven_day: 0.4, resets: {} },
		needs_sarge: [],
		items: [],
		dispatch: {
			schema: 1,
			read_at: readAtAgo(60 * 1000),
			count: 2,
			slices: [
				{
					id: 'alpha',
					column: 'building',
					step: { name: 'build', round: 1, label: 'Build' },
					waiting: { kind: 'none', text: '' },
					priority: 'normal',
					branch: 'feat/alpha',
					free_rescue: null,
				},
				{
					id: 'beta',
					column: 'held',
					step: { name: 'fix', round: 2, label: 'Fix r2' },
					waiting: { kind: 'hold_manual', text: 'parked for review' },
					priority: 'front',
					branch: 'feat/beta',
					free_rescue: { id: 'ftq-beta', at: '2026-12-14 11:00:00', why: 'lane freed' },
				},
			],
		},
		...extra,
	}
}

/**
 * @param {object} props
 * @return {object}
 */
function mountBoard(props) {
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({
		render: (h) => h(DispatchBoard, { props }),
	}).$mount(el)
	mounted.push(vm)
	return vm
}

/**
 * @param {object} root
 * @param {string} name
 * @return {object|null}
 */
function findNamed(root, name) {
	if (root.$options && root.$options.name === name) {
		return root
	}
	for (const child of root.$children || []) {
		const found = findNamed(child, name)
		if (found) {
			return found
		}
	}
	return null
}

/**
 * @return {Promise<object>}
 */
async function mountWork() {
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({
		render: (h) => h(Work),
	}).$mount(el)
	mounted.push(vm)
	await vi.waitFor(() => {
		const work = findNamed(vm, 'Work')
		if (!work || work.loading) {
			throw new Error('still loading')
		}
	})
	return vm
}

describe('DispatchBoard', () => {
	beforeEach(() => {
		localStorage.clear()
		window.history.replaceState(null, '', '/apps/nc_tower/work')
		fetchBoard.mockReset()
		fetchBoard.mockResolvedValue(board())
	})

	afterEach(() => {
		window.history.replaceState(null, '', '/apps/nc_tower/work')
		for (const vm of mounted) {
			vm.$destroy()
			if (vm.$el && vm.$el.remove) {
				vm.$el.remove()
			}
		}
		mounted.length = 0
		document.body.replaceChildren()
	})

	it('mounts two cards in different columns, one rescued, with no button', () => {
		const vm = mountBoard({ board: board(), nowMs: NOW })
		const columns = vm.$el.querySelectorAll('.nc-tower-dispatch-board__column')
		expect(columns.length).toBe(7)
		const building = vm.$el.querySelector('section[data-column="building"]')
		const held = vm.$el.querySelector('section[data-column="held"]')
		expect(building.querySelector('[data-slice="alpha"]')).toBeTruthy()
		expect(building.textContent).toContain('Build')
		expect(held.querySelector('[data-slice="beta"]')).toBeTruthy()
		expect(held.textContent).toContain('Fix r2')
		expect(held.textContent).toContain('waiting: parked for review')
		expect(held.textContent).toContain('priority: front')
		const rescue = held.querySelector('[data-rescued="true"]')
		expect(rescue).toBeTruthy()
		expect(rescue.textContent).toContain('rescued')
		expect(rescue.textContent).toContain('lane freed')
		expect(building.querySelector('[data-rescued]')).toBeNull()
	expect(vm.$el.querySelector('.nc-tower-slice-card button, .nc-tower-dispatch-board__columns button')).toBeNull() // TFS-17: filter chips are view toggles, not card actions
		expect(vm.$el.querySelector('[data-testid="dispatch-no-reading"]')).toBeNull()
		expect(vm.$el.textContent).toContain('snapshot 1m old')
		expect(vm.$el.textContent).not.toContain('Not on this page yet')
	})

	it('labels an 11-minute-old snapshot stale with its age', () => {
		const stale = board()
		stale.dispatch.read_at = readAtAgo(11 * 60 * 1000)
		const vm = mountBoard({ board: stale, nowMs: NOW })
		const snapshot = vm.$el.querySelector('.nc-tower-dispatch-board__snapshot')
		expect(snapshot.getAttribute('data-stale')).toBe('true')
		expect(snapshot.textContent).toContain('stale')
		expect(snapshot.textContent).toContain('11m old')
	})

	it('uses the real clock when no nowMs prop is passed: an hour-old snapshot is stale, not "0s old"', () => {
		const old = board()
		old.dispatch.read_at = Math.floor((Date.now() - 60 * 60 * 1000) / 1000)
		const vm = mountBoard({ board: old })
		const snapshot = vm.$el.querySelector('.nc-tower-dispatch-board__snapshot')
		expect(snapshot.getAttribute('data-stale')).toBe('true')
		expect(snapshot.textContent).toContain('stale')
		expect(snapshot.textContent).toContain('1h old')
		expect(snapshot.textContent).not.toContain('0s old')
	})

	it('shows no reading when there is no dispatch block', () => {
		const bare = board()
		delete bare.dispatch
		const vm = mountBoard({ board: bare, nowMs: NOW })
		expect(vm.$el.querySelector('[data-testid="dispatch-no-reading"]').textContent).toContain('no reading')
		expect(vm.$el.querySelector('[data-slice]')).toBeNull()
		expect(vm.$el.querySelectorAll('.nc-tower-dispatch-board__column').length).toBe(7)
		const nullSlices = mountBoard({ board: board({ dispatch: { read_at: readAtAgo(1000), slices: null } }), nowMs: NOW })
		expect(nullSlices.$el.querySelector('[data-testid="dispatch-no-reading"]').textContent).toContain('no reading')
	})

	it('renders card text with < as text, never as HTML', () => {
		const markup = '<img id="slice-markup" src="x" alt="slice">'
		const evil = board()
		evil.dispatch.slices = [{
			id: 'evil',
			column: 'queued',
			step: { name: 'build', round: 1, label: markup },
			waiting: { kind: 'dep', text: markup },
			priority: markup,
			branch: markup,
		}]
		const vm = mountBoard({ board: evil, nowMs: NOW })
		expect(vm.$el.querySelector('#slice-markup')).toBeNull()
		expect(vm.$el.querySelector('img')).toBeNull()
		expect(vm.$el.textContent).toContain(markup)
		expect(vm.$el.querySelector('.nc-tower-slice-card').innerHTML).toContain('&lt;img')
	})

	it('opens this tab from a non-ship row and Ship still shows the placeholder', async () => {
		fetchBoard.mockResolvedValue(board({
			triage: {
				flags: [
					{ id: 'stop-1', kind: 'stop', reason: 'STOP file is up' },
					{ id: 'alert-1', kind: 'alert', reason: 'plain alert row' },
				],
			},
			needs_sarge: [{ id: 'ask-1', question: 'Ship it?', options: ['yes'], asked_at: '1:00 PM PT' }],
		}))
		const vm = await mountWork()
		vm.$el.querySelector('[data-view="detail"]').click()
		await Vue.nextTick()
		const tabs = [...vm.$el.querySelectorAll('.nc-tower-work-tabs__btn')].map((el) => el.getAttribute('data-tab'))
		expect(tabs).toEqual(['queue', 'free', 'pipeline'])
		const work = findNamed(vm, 'Work')
		work.openDetail({ kind: 'alert' })
		await Vue.nextTick()
		expect(vm.$el.querySelector('.nc-tower-dispatch-board')).toBeTruthy()
		expect(vm.$el.querySelector('[data-slice="alpha"]')).toBeTruthy()
		expect(window.location.search).toContain('tab=pipeline')
		work.openDetail({ kind: 'stop' })
		await Vue.nextTick()
		expect(vm.$el.querySelector('.nc-tower-work-detail-placeholder')).toBeTruthy()
		expect(vm.$el.querySelector('.nc-tower-work-detail-placeholder').textContent).toContain('Not on this page yet')
		expect(window.location.search).toContain('tab=ship')
		work.openDetail({ kind: 'pushdeploy' })
		await Vue.nextTick()
		expect(vm.$el.querySelector('.nc-tower-work-detail-placeholder')).toBeTruthy()
	})
})
