import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Vue from 'vue'
import Home from '../views/Home.vue'
import { fetchBoard } from '../services/workboard.js'

vi.mock('@nextcloud/axios', () => ({
	default: {
		get: vi.fn(),
		post: vi.fn(),
	},
}))

vi.mock('@nextcloud/router', () => ({
	generateUrl: (url) => url,
	generateOcsUrl: (url) => url,
}))

vi.mock('../services/workboard.js', async () => {
	const actual = await vi.importActual('../services/workboard.js')
	return {
		...actual,
		fetchBoard: vi.fn(),
	}
})

vi.mock('../components/TowerChart.vue', () => ({
	default: {
		name: 'TowerChart',
		render(h) {
			return h('div', { class: 'nc-tower-chart-stub' })
		},
	},
}))

vi.mock('../services/appstoreOcs.js', () => ({
	listAppUpdates: vi.fn().mockResolvedValue({
		available: false,
		apps: [],
		appscount: 0,
		message: 'offline',
	}),
}))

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

const mounted = []

/**
 * @param {object} [board] board body the poller resolves
 * @param {Error} [error] rejected poll instead
 * @return {Promise<object>}
 */
async function mountHome(board, error) {
	if (error) {
		fetchBoard.mockRejectedValue(error)
	} else {
		fetchBoard.mockResolvedValue(board)
	}
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({
		render: (h) => h(Home),
	}).$mount(el)
	mounted.push(vm)
	// The tile paints a placeholder before the poll resolves. Wait until Home
	// has stored a board or an error, then one more tick so the DOM matches.
	await vi.waitFor(() => {
		const home = findNamed(vm, 'Home')
		if (!home) {
			throw new Error('no home yet')
		}
		if (home.board == null && !home.boardError) {
			throw new Error('board still pending')
		}
		const tile = vm.$el.querySelector('.nc-tower-work-tile')
		if (!tile || !tile.textContent.trim()) {
			throw new Error('tile still empty')
		}
	})
	await Vue.nextTick()
	return vm
}

/**
 * @param {Element} root
 * @return {string}
 */
function tileText(root) {
	return root.querySelector('.nc-tower-work-tile').textContent
}

/**
 * @param {Element} root
 * @param {string} className
 * @return {Element|null}
 */
function dot(root, className) {
	// Scope to the tile. Home's verdict banner also paints an OK dot when the
	// host looks clear, and that must not count as a provider dot.
	return root.querySelector(`.nc-tower-work-tile .nc-tower-dot--${className}`)
}

/**
 * @param {Array<object>} extra extra board fields
 * @return {object}
 */
function board(extra = {}) {
	return {
		schema: 1,
		generated_at: new Date().toISOString(),
		slots: { used: 1, max: 2 },
		items: [],
		providers: [],
		...extra,
	}
}

describe('Home work board tile', () => {
	beforeEach(() => {
		fetchBoard.mockReset()
	})

	afterEach(() => {
		// restoreAllMocks would wipe listAppUpdates, and a later render then
		// throws in the updates card and leaves the tile on its placeholder.
		for (const vm of mounted) {
			vm.$destroy()
			if (vm.$el && vm.$el.remove) {
				vm.$el.remove()
			}
		}
		mounted.length = 0
		document.body.replaceChildren()
	})

	it('renders a healthy board with no problems and a green provider dot', async () => {
		const vm = await mountHome(board({
			items: [{ id: 'a', stage: 'building' }, { id: 'b', stage: 'merged' }],
			providers: [{ id: 'nvidia-trial', runs: 4, ok: 4 }],
		}))
		const text = tileText(vm.$el)
		expect(text).toContain('No')
		expect(text).toContain('problems')
		expect(text).toContain('nothing queued for action')
		expect(text).toContain('nvidia-trial')
		expect(vm.$el.querySelector('.nc-tower-work-tile__free')).toBeNull()
		expect(dot(vm.$el, 'ok')).toBeTruthy()
		expect(vm.$el.querySelector('.nc-tower-work-tile__body').getAttribute('href'))
			.toBe('/apps/nc_tower/work')
		expect(fetchBoard).toHaveBeenCalled()
	})

	it('groups problems by reason with a count instead of repeated warnings', async () => {
		const vm = await mountHome(board({
			items: [
				{ id: 'p1', stage: 'failed', reason: 'rate limits' },
				{ id: 'p2', stage: 'failed', reason: 'rate limits' },
				{ id: 'p3', stage: 'failed', reason: 'rate limits' },
				{ id: 'p4', stage: 'stalled', reason: 'stalled' },
			],
		}))
		const text = tileText(vm.$el)
		expect(text).toContain('4')
		expect(text).toContain('problems')
		// One line per distinct reason, carrying its count — not one per item.
		const reasons = [...vm.$el.querySelectorAll('.nc-tower-work-tile__reason')]
		expect(reasons).toHaveLength(2)
		expect(reasons[0].textContent).toBe('3 × rate limits')
		expect(reasons[1].textContent).toBe('1 × stalled')
	})

	it('counts open Needs Sarge entries on schema 1 boards carrying the list', async () => {
		const vm = await mountHome(board({
			items: [{ id: 'failed-build', stage: 'failed', reason: 'Unrelated failure' }],
			needs_sarge: [
				{ id: 'dead', severity: 'error', text: 'The free-tier queue daemon is down.' },
				{ id: 'ask', type: 'ask', question: 'Hold the next build?' },
				{ id: 'closed', type: 'ask', question: 'Resolved question' },
				{ id: 'closed', type: 'answer', answer: 'Yes' },
			],
		}))
		expect(tileText(vm.$el)).toContain('2 problems')
		expect(tileText(vm.$el)).toContain('The free-tier queue daemon is down.')
		expect(tileText(vm.$el)).toContain('Hold the next build?')
		expect(tileText(vm.$el)).not.toContain('Unrelated failure')
		expect(tileText(vm.$el)).not.toContain('Resolved question')
	})

	it('paints the worst provider dot amber, and red below the floor', async () => {
		const vm = await mountHome(board({
			providers: [
				{ id: 'nvidia-trial', runs: 2, ok: 2 },
				{ id: 'stepfun-ai', runs: 10, ok: 1 },
				{ id: 'particle-ai', runs: 2, ok: 1 },
			],
		}))
		expect(dot(vm.$el, 'crit')).toBeTruthy()
		// tile-level dot is also the worst one
		expect(vm.$el.querySelector('.nc-tower-work-tile__count .nc-tower-dot--crit')).toBeTruthy()
		expect(dot(vm.$el, 'warn')).toBeTruthy()
		expect(dot(vm.$el, 'ok')).toBeTruthy()
		expect(dot(vm.$el, 'idle')).toBeNull()
	})

	it('paints a backing-off provider amber even when its ok ratio is red', async () => {
		const vm = await mountHome(board({
			providers: [{ id: 'nvidia-trial', runs: 10, ok: 0, backoff_s: 30 }],
		}))
		expect(dot(vm.$el, 'warn')).toBeTruthy()
		expect(dot(vm.$el, 'crit')).toBeNull()
		expect(vm.$el.querySelector('.nc-tower-work-tile__provider').getAttribute('title'))
			.toContain('backing off')
	})

	it('marks a provider with no successful runs red and one with no runs neutral', async () => {
		const vm = await mountHome(board({
			providers: [
				{ id: 'empty-provider', runs: 0, ok: 0 },
				{ id: 'dead-provider', runs: 5, ok: 0 },
			],
		}))
		// Rows are alphabetical, so dead-provider leads empty-provider.
		const labels = [...vm.$el.querySelectorAll('.nc-tower-work-tile__provider')]
			.map((el) => el.getAttribute('title'))
		expect(labels[0]).toContain('dead-provider 0/5 ok')
		expect(labels[1]).toContain('empty-provider no runs yet')
		expect(dot(vm.$el, 'idle')).toBeTruthy()
		// dead-provider is red, so nothing on the tile reads healthy.
		expect(dot(vm.$el, 'ok')).toBeNull()
	})

	it('keeps rendering a clear error state when the sidecar has no data yet', async () => {
		const vm = await mountHome({ ok: false, error: 'no_data', reason: 'the collector has not written workboard.json yet' })
		const text = tileText(vm.$el)
		// The sidecar reason travels with the payload, so pass it through.
		expect(text).toContain('Work board: the collector has not written workboard.json yet')
		expect(text).toContain('Open the Work tab')
		expect(dot(vm.$el, 'ok')).toBeNull()
		expect(vm.$el.querySelector('.nc-tower-work-tile__body')).toBeNull()
		// Home's own heading and the cards still render — no crash.
		expect(vm.$el.textContent).toContain('Work board')
		expect(vm.$el.querySelectorAll('.nc-tower-card').length).toBeGreaterThan(0)
	})

	it('keeps rendering when the poll rejects outright', async () => {
		const vm = await mountHome(null, new Error('sidecar_unavailable (HTTP 502)'))
		expect(tileText(vm.$el)).toContain('sidecar_unavailable (HTTP 502)')
		expect(vm.$el.querySelector('.nc-tower-work-tile__empty')).toBeTruthy()
	})

	it('marks the sidecar down banner without a second error card', async () => {
		const vm = await mountHome(null, Object.assign(new Error('sidecar_unavailable'), {
			status: 502,
			data: { error: 'sidecar_unavailable' },
		}))
		expect(vm.$el.textContent).toContain('NC Tower sidecar is not answering')
		expect(tileText(vm.$el)).toContain('sidecar_unavailable')
	})

	it('reads the board through the sidecar {ok, data} wrapper', async () => {
		const vm = await mountHome({
			ok: true,
			data: {
				schema: 1,
				generated_at: new Date().toISOString(),
				items: [{ id: 'p1', stage: 'failed', reason: 'rate limits' }],
				// 1 of 3 ok is 33% — amber.
				providers: [{ id: 'nvidia-trial', runs: 3, ok: 1 }],
				freetier: {
					or_remaining: 12,
					or_limit: 1000,
					lanes: [{ id: 'grok', status: 'reviewing' }],
				},
			},
		})
		expect(tileText(vm.$el)).toContain('1 × rate limits')
		expect(dot(vm.$el, 'warn')).toBeTruthy()
		expect(vm.$el.querySelector('.nc-tower-work-tile__free').textContent)
			.toBe('free lanes 1 busy · OR 12 left')
	})

	it('shows free lanes busy and OpenRouter calls left when freetier is present', async () => {
		const vm = await mountHome(board({
			freetier: {
				or_remaining: 808,
				or_limit: 1000,
				lanes: [
					{ id: 'grok', status: 'building', enabled: true },
					{ id: 'claude', status: 'idle', enabled: true },
				],
			},
		}))
		const hint = vm.$el.querySelector('.nc-tower-work-tile__free')
		expect(hint).toBeTruthy()
		expect(hint.textContent).toBe('free lanes 1 busy · OR 808 left')
		expect(hint.classList.contains('nc-tower-muted')).toBe(true)
		expect(vm.$el.querySelector('.nc-tower-work-tile__body')).toBeTruthy()
	})

	it('shows a reported zero instead of hiding a live freetier block', async () => {
		const vm = await mountHome(board({
			freetier: {
				or_remaining: 0,
				or_limit: 1000,
				lanes: [{ id: 'grok', status: 'idle', enabled: true }],
			},
		}))
		expect(vm.$el.querySelector('.nc-tower-work-tile__free').textContent)
			.toBe('free lanes 0 busy · OR 0 left')
	})

	it('omits the free-lane hint when freetier is missing and still renders the tile', async () => {
		const vm = await mountHome(board({
			items: [{ id: 'p1', stage: 'failed', reason: 'rate limits' }],
		}))
		expect(vm.$el.querySelector('.nc-tower-work-tile__free')).toBeNull()
		expect(tileText(vm.$el)).not.toContain('free lanes')
		expect(tileText(vm.$el)).toContain('1 × rate limits')
		expect(vm.$el.querySelector('.nc-tower-work-tile')).toBeTruthy()
		expect(vm.$el.querySelector('.nc-tower-work-tile__body')).toBeTruthy()
	})

	it('omits the free-lane hint when freetier is null', async () => {
		const vm = await mountHome(board({ freetier: null }))
		expect(vm.$el.querySelector('.nc-tower-work-tile__free')).toBeNull()
		expect(tileText(vm.$el)).toContain('No')
		expect(tileText(vm.$el)).toContain('problems')
		expect(vm.$el.querySelector('.nc-tower-work-tile__body')).toBeTruthy()
	})
})