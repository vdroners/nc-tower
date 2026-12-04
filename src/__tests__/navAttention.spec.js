import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Vue from 'vue'
import App from '../App.vue'
import { get } from '../services/api.js'
import { fetchBoard } from '../services/workboard.js'

vi.mock('@nextcloud/axios', () => ({ default: { post: vi.fn(), get: vi.fn() } }))
vi.mock('@nextcloud/router', () => ({ generateUrl: (url) => url }))
vi.mock('@nextcloud/dialogs', () => ({ showError: vi.fn(), showSuccess: vi.fn() }))
vi.mock('../services/api.js', () => ({
	get: vi.fn(),
	post: vi.fn(() => Promise.resolve({})),
}))
vi.mock('../services/appstoreOcs.js', () => ({
	listAppUpdates: vi.fn(() => Promise.resolve({ available: false, apps: [], appscount: 0 })),
}))
vi.mock('../services/workboard.js', async () => {
	const actual = await vi.importActual('../services/workboard.js')
	return { ...actual, fetchBoard: vi.fn() }
})

/**
 * @param {string} name
 * @return {object}
 */
function stub(name) {
	return { name, render: (h) => h('div', { class: `${name.toLowerCase()}-stub` }) }
}
// Work and Ops stay real: the badges are fed by their events.
vi.mock('../views/Home.vue', () => ({ default: stub('Home') }))
vi.mock('../views/Host.vue', () => ({ default: stub('Host') }))
vi.mock('../views/Apps.vue', () => ({ default: stub('Apps') }))
vi.mock('../views/System.vue', () => ({ default: stub('System') }))
vi.mock('../views/Users.vue', () => ({ default: stub('Users') }))
vi.mock('../views/Tools.vue', () => ({ default: stub('Tools') }))

const mounted = []
const ASK = { id: 'q1', type: 'ask', question: 'Rerun FU-1 or hold?', options: ['hold', 'rerun'], rec: 'rerun' }

/**
 * @param {Array<object>} asks
 * @return {object}
 */
function board(asks) {
	return { schema: 1, generated_at: new Date().toISOString(), slots: { used: 1, max: 3 }, items: [], needs_sarge: asks }
}

/**
 * Feed bodies by path; anything not listed answers an empty clean body.
 *
 * @param {object} byPath
 */
function feeds(byPath) {
	get.mockImplementation((path) => {
		if (byPath[path] instanceof Error) {
			return Promise.reject(byPath[path])
		}
		return Promise.resolve(byPath[path] || {})
	})
}

/**
 * @param {string} page
 * @return {Promise<Vue>}
 */
async function mountApp(page) {
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({ render: (h) => h(App, { props: { page } }) }).$mount(el)
	mounted.push(vm)
	await Vue.nextTick()
	return vm
}

/**
 * @param {Vue} vm
 * @param {string} label
 * @return {Element}
 */
function tab(vm, label) {
	return [...vm.$el.querySelectorAll('.nc-tower-nav__tab')].find((el) => el.textContent.includes(label))
}

describe('Needs Sarge nav item on the Work page', () => {
	beforeEach(() => {
		fetchBoard.mockReset()
		get.mockReset()
		feeds({})
	})

	afterEach(() => {
		for (const vm of mounted) {
			vm.$destroy()
			vm.$el.remove()
		}
		mounted.length = 0
		document.body.replaceChildren()
	})

	it('shows the count from the Work board while page is work, with one board poll', async () => {
		fetchBoard.mockResolvedValue(board([ASK, { ...ASK, id: 'q2', question: 'Second?' }]))
		const vm = await mountApp('work')
		await vi.waitFor(() => {
			const badge = tab(vm, 'Work').querySelector('.nc-tower-nav__sarge')
			expect(badge).toBeTruthy()
			expect(badge.textContent).toBe('2')
			expect(badge.getAttribute('aria-label')).toBe('2 need Sarge')
		})
		// The page's own Needs you / Needs Sarge section agrees with the badge,
		// and App did not poll the board a second time.
		expect(vm.$el.querySelector('.nc-tower-work')).toBeTruthy()
		expect(fetchBoard).toHaveBeenCalledTimes(1)
	})

	it('stays hidden with no Needs Sarge questions and keeps the problem-count contract', async () => {
		fetchBoard.mockResolvedValue(board([]))
		const vm = await mountApp('work')
		await vi.waitFor(() => expect(vm.$el.querySelector('.nc-tower-work-queue-controls, .nc-tower-work')).toBeTruthy())
		await vi.waitFor(() => expect(fetchBoard).toHaveBeenCalled())
		await Vue.nextTick()
		expect(vm.$el.querySelector('.nc-tower-nav__sarge')).toBeNull()
	})

	it('shows ? when the Work page cannot read the board', async () => {
		fetchBoard.mockRejectedValue(new Error('down'))
		const vm = await mountApp('work')
		await vi.waitFor(() => {
			expect(tab(vm, 'Work').querySelector('.nc-tower-nav__sarge--unknown')).toBeTruthy()
		})
	})
})

const CRIT_SOURCES = {
	SMART: { '/tower/smart': { disks: [{ device: '/dev/sda', health: 'FAIL', model: 'X' }] } },
	GPU: { '/tower/gpu': { gpus: [{ name: 'RTX', temp_c: 95 }] } },
	RAID: { '/tower/storage': { raid: { raw_present: true, degraded: true, arrays: [{ name: 'md0', degraded: true }] } } },
	certificate: { '/tower/posture': { certs: [{ name: 'tower', host: 'tower.lan', days_left: -2 }] } },
	'kernel log': { '/tower/kernel-log': { tags_seen: ['mce'] } },
	'setup check': { '/ncadmin/setupchecks': { error_count: 2 } },
}

describe('Ops CRIT nav badge covers the whole attention dataset', () => {
	beforeEach(() => {
		fetchBoard.mockReset()
		fetchBoard.mockResolvedValue(board([]))
		get.mockReset()
		feeds({})
	})

	afterEach(() => {
		for (const vm of mounted) {
			vm.$destroy()
			vm.$el.remove()
		}
		mounted.length = 0
		document.body.replaceChildren()
	})

	for (const [name, bodies] of Object.entries(CRIT_SOURCES)) {
		it(`counts a ${name} CRIT with inbox, containers and host clean`, async () => {
			feeds(bodies)
			const vm = await mountApp('home')
			await vi.waitFor(() => {
				const badge = tab(vm, 'Ops').querySelector('.nc-tower-nav__crit')
				expect(badge).toBeTruthy()
				expect(badge.textContent).toBe('1')
			})
		})
	}

	it('keeps the count when one feed is unreadable', async () => {
		feeds({ ...CRIT_SOURCES.SMART, '/ncadmin/shares': new Error('403') })
		const vm = await mountApp('home')
		await vi.waitFor(() => expect(tab(vm, 'Ops').querySelector('.nc-tower-nav__crit').textContent).toBe('1'))
	})

	it('stays at zero with no CRIT anywhere', async () => {
		const vm = await mountApp('home')
		await vi.waitFor(() => expect(get).toHaveBeenCalledWith('/tower/smart', undefined))
		await new Promise((resolve) => setTimeout(resolve, 20))
		await Vue.nextTick()
		expect(tab(vm, 'Ops').querySelector('.nc-tower-nav__crit')).toBeNull()
	})

	it('shows ? when a feed is unreadable and nothing CRIT was found', async () => {
		feeds({ '/tower/smart': new Error('502') })
		const vm = await mountApp('home')
		await vi.waitFor(() => expect(tab(vm, 'Ops').querySelector('.nc-tower-nav__crit--unknown')).toBeTruthy())
	})

	it('on the Ops page the badge comes from the Ops verdict (no second feed poll)', async () => {
		feeds(CRIT_SOURCES.SMART)
		const vm = await mountApp('ops')
		await vi.waitFor(() => {
			expect(tab(vm, 'Ops').querySelector('.nc-tower-nav__crit').textContent).toBe('1')
		})
		const smartCalls = get.mock.calls.filter(([path]) => path === '/tower/smart')
		expect(smartCalls).toHaveLength(1)
	})

	it('on the Ops page a clean verdict shows no badge', async () => {
		const vm = await mountApp('ops')
		await vi.waitFor(() => expect(get).toHaveBeenCalledWith('/tower/smart', undefined))
		await new Promise((resolve) => setTimeout(resolve, 20))
		await Vue.nextTick()
		expect(tab(vm, 'Ops').querySelector('.nc-tower-nav__crit')).toBeNull()
	})
})
