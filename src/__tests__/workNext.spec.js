import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Vue from 'vue'
import { fetchBoard } from '../services/workboard.js'
import Work from '../views/Work.vue'

vi.mock('../services/workboard.js', async () => {
	const actual = await vi.importActual('../services/workboard.js')
	return {
		...actual,
		fetchBoard: vi.fn(),
	}
})

const mounted = []

/**
 * @param {object} [extra]
 * @return {object}
 */
function board(extra = {}) {
	return {
		schema: 1,
		generated_at: '2026-12-03T18:00:00Z',
		slots: { used: 1, max: 3 },
		claude: { five_hour: 0.2, seven_day: 0.4, resets: {} },
		needs_sarge: [],
		items: [],
		...extra,
	}
}

/**
 * Waiting rows for ftq and jobadvance, plus a retired FU queues[] entry
 * that the page must ignore (r2 ruling).
 *
 * @return {object}
 */
function waitingBoard() {
	return board({
		queues: [{
			id: 'fu-queue',
			paused: true,
			runner_alive: false,
			current: 'SHOULD-NOT-SHOW',
			remaining: 9,
			rows: [
				{ id: 'fu-row', title: 'FU drag row', state: 'queued' },
			],
		}],
		freetier: {
			queue: {
				counts: { pending: 4, building: 1, held: 2 },
				next: [
					{
						id: 'usage-job',
						title: 'Checklist amend',
						state: 'usage_stop',
						window: 'Claude p1 5 h window',
						resets_at: '11:40 AM',
						position: 1,
					},
					{
						id: 'pos-job',
						title: 'Third in line',
						state: 'pending',
						position: 3,
					},
					{ id: 'later-a', title: 'Later one', state: 'pending', position: 6 },
					{ id: 'later-b', title: 'Later two', state: 'pending', position: 7 },
					{ id: 'later-c', title: 'Later three', state: 'pending', position: 8 },
					{ id: 'fu-queue', title: 'Leaked FU row', state: 'pending', position: 9 },
				],
			},
		},
		pipeline: {
			items: [
				{
					id: 'held-job',
					title: 'Needs a prompt',
					status: 'held',
					reason: 'needs a prompt',
					position: 2,
				},
				{ id: 'ja-4', title: 'Advance four', status: 'queued', position: 4 },
				{ id: 'ja-5', title: 'Advance five', status: 'queued', position: 5 },
				{ id: 'done-job', title: 'Already merged', status: 'merged', position: 1 },
			],
			in_flight: [{
				id: 'chain-1',
				kind: 'review',
				builder: 'codex',
				model: 'gpt-5.1',
				next: 'merge-test',
			}],
			held: [{ id: 'held-extra', title: 'Flagged hold', reason: 'waiting on Alfred' }],
		},
	})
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
async function mount() {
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

describe('Work next up and queue tab', () => {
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

	it('shows why waiting for a usage stop, a hold, and a queue position', async () => {
		fetchBoard.mockResolvedValue(waitingBoard())
		const vm = await mount()
		const next = vm.$el.querySelector('.nc-tower-work-next')
		expect(next).toBeTruthy()
		expect(next.textContent).toContain('why waiting: usage stop — waiting for Claude p1 5 h window, resets 11:40 AM')
		expect(next.textContent).toContain('why waiting: held — needs a prompt')
		expect(next.textContent).toContain('why waiting: queue position 3')
		expect(next.textContent).not.toContain('Leaked FU row')
		expect(next.textContent).not.toContain('FU drag row')
		expect(next.textContent).not.toContain('SHOULD-NOT-SHOW')
		expect(next.textContent).not.toContain('Already merged')
		const names = [...next.querySelectorAll('.nc-tower-work-next__name')].map((el) => el.textContent)
		expect(names).toEqual([
			'Checklist amend',
			'Needs a prompt',
			'Third in line',
			'Advance four',
			'Advance five',
		])
	})

	it('opens the Queue tab from +n more and ignores a FU queues[] entry', async () => {
		fetchBoard.mockResolvedValue(waitingBoard())
		const vm = await mount()
		expect(vm.$el.querySelector('[data-tab-panel="queue"]')).toBeNull()
		expect(vm.$el.querySelector('[data-verb="fu_queue_pause"]')).toBeNull()
		expect(vm.$el.querySelector('[data-verb="fu_queue_resume"]')).toBeNull()
		expect(vm.$el.querySelector('[data-verb="reorder_queue"]')).toBeNull()
		expect(vm.$el.textContent).not.toContain('Start runner')
		expect(vm.$el.textContent).not.toContain('Save order')
		const more = vm.$el.querySelector('.nc-tower-work-more')
		expect(more.textContent).toBe('+3 more')
		more.click()
		await Vue.nextTick()
		const panel = vm.$el.querySelector('[data-tab-panel="queue"]')
		expect(panel).toBeTruthy()
		expect(panel.getAttribute('hidden')).toBeNull()
		expect(window.location.search).toContain('tab=queue')
		expect(panel.textContent).toContain('pending 4')
		expect(panel.textContent).toContain('building 1')
		expect(panel.textContent).toContain('held 2')
		expect(panel.textContent).toContain('Advance four')
		expect(panel.textContent).toContain('review · codex · gpt-5.1 · next merge-test')
		expect(panel.textContent).toContain('why waiting: held — needs a prompt')
		expect(panel.textContent).toContain('why waiting: held — waiting on Alfred')
		expect(panel.textContent).not.toContain('SHOULD-NOT-SHOW')
		expect(panel.textContent).not.toContain('FU drag row')
		expect(panel.textContent).not.toContain('Leaked FU row')
		expect(panel.textContent).not.toContain('Already merged')
		expect(panel.querySelector('[data-verb="fu_queue_pause"]')).toBeNull()
		expect(vm.$el.textContent).not.toContain('Start runner')
		expect(vm.$el.textContent).not.toContain('Save order')
	})

	it('says the queue is not reported when those blocks are absent', async () => {
		fetchBoard.mockResolvedValue(board({
			queues: [{ id: 'fu-queue', paused: true, current: 'SHOULD-NOT-SHOW', remaining: 4 }],
		}))
		const vm = await mount()
		const next = vm.$el.querySelector('.nc-tower-work-next')
		expect(next.textContent).toContain('Not reported yet')
		expect(next.textContent).not.toContain('SHOULD-NOT-SHOW')
		expect(next.querySelector('.nc-tower-work-more')).toBeNull()
		expect(vm.$el.textContent).not.toContain('FU queue:')
		vm.$el.querySelector('[data-view="detail"]').click()
		await Vue.nextTick()
		vm.$el.querySelector('[data-tab="queue"]').click()
		await Vue.nextTick()
		const panel = vm.$el.querySelector('[data-tab-panel="queue"]')
		expect(panel.textContent).toContain('Not reported yet')
		expect(panel.textContent).not.toContain('pending 0')
		expect(panel.textContent).not.toContain('SHOULD-NOT-SHOW')
	})

	it('renders a waiting reason as text when it looks like markup', async () => {
		const markup = '<img id="next-markup" src="x" alt="next">'
		fetchBoard.mockResolvedValue(board({
			freetier: {
				queue: {
					counts: { pending: 1 },
					next: [{ id: 'markup-job', title: markup, state: 'pending', reason: markup, position: 1 }],
				},
			},
		}))
		const vm = await mount()
		const next = vm.$el.querySelector('.nc-tower-work-next')
		expect(vm.$el.querySelector('#next-markup')).toBeNull()
		expect(next.textContent).toContain(markup)
		expect(next.querySelector('.nc-tower-work-next__why').innerHTML).toContain('&lt;img')
		expect(next.querySelector('img')).toBeNull()
	})

	it('opens the Queue tab from the tab query', async () => {
		window.history.replaceState(null, '', '/apps/nc_tower/work?view=detail&tab=queue')
		fetchBoard.mockResolvedValue(waitingBoard())
		const vm = await mount()
		const panel = vm.$el.querySelector('[data-tab-panel="queue"]')
		expect(panel).toBeTruthy()
		expect(panel.textContent).toContain('jobadvance')
		expect(vm.$el.querySelector('.nc-tower-work-next')).toBeNull()
	})
})
