import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Vue from 'vue'
import App from '../App.vue'
import { fetchBoard } from '../services/workboard.js'

vi.mock('@nextcloud/router', () => ({
	generateUrl: (url) => url,
}))

vi.mock('../services/workboard.js', async () => {
	const actual = await vi.importActual('../services/workboard.js')
	return {
		...actual,
		fetchBoard: vi.fn(),
	}
})

/**
 * @param {string} name
 * @param {object} [extra]
 * @return {object}
 */
function viewStub(name, extra = {}) {
	return {
		name,
		render(h) {
			return h('div', { class: `${name.toLowerCase()}-stub` })
		},
		...extra,
	}
}

vi.mock('../views/Home.vue', () => ({ default: viewStub('Home') }))
vi.mock('../views/Ops.vue', () => ({ default: viewStub('Ops') }))
vi.mock('../views/Host.vue', () => ({ default: viewStub('Host') }))
vi.mock('../views/Apps.vue', () => ({ default: viewStub('Apps') }))
vi.mock('../views/System.vue', () => ({ default: viewStub('System') }))
vi.mock('../views/Users.vue', () => ({ default: viewStub('Users') }))
vi.mock('../views/Tools.vue', () => ({ default: viewStub('Tools') }))
vi.mock('../views/Work.vue', () => ({
	default: viewStub('Work', {
		mounted() {
			this.$emit('problem-count', 5)
		},
	}),
}))

const mounted = []

/**
 * @param {number} problems
 * @return {object}
 */
function board(problems) {
	const items = []
	for (let i = 0; i < problems; i++) {
		items.push({ id: `p${i}`, stage: 'failed', problem: 'rate limits' })
	}
	if (problems === 0) {
		items.push({ id: 'building', stage: 'building' })
	}
	return {
		schema: 1,
		generated_at: new Date().toISOString(),
		items,
	}
}

/**
 * @param {string} page
 * @return {Promise<object>}
 */
async function mountApp(page) {
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({
		render: (h) => h(App, { props: { page } }),
	}).$mount(el)
	mounted.push(vm)
	await Vue.nextTick()
	return vm
}

/**
 * @param {Element} root
 * @return {Element|null}
 */
function workTab(root) {
	return [...root.querySelectorAll('.nc-tower-nav__tab')].find((el) => el.textContent.includes('Work')) || null
}

describe('Work nav problem badge', () => {
	beforeEach(() => {
		fetchBoard.mockReset()
		fetchBoard.mockResolvedValue(board(0))
	})

	afterEach(() => {
		for (const vm of mounted) {
			vm.$destroy()
			if (vm.$el && vm.$el.remove) {
				vm.$el.remove()
			}
		}
		mounted.length = 0
		document.body.replaceChildren()
	})

	it('shows the problem count on Home so the badge can point at Work', async () => {
		fetchBoard.mockResolvedValue(board(2))
		const vm = await mountApp('home')
		await vi.waitFor(() => {
			const badge = workTab(vm.$el).querySelector('.nc-tower-nav__badge')
			expect(badge).toBeTruthy()
			expect(badge.textContent).toBe('2')
		})
		const tab = workTab(vm.$el)
		expect(tab.getAttribute('href')).toBe('/apps/nc_tower/work')
		expect(tab.getAttribute('aria-current')).toBeNull()
		expect(tab.querySelector('.nc-tower-nav__badge').getAttribute('aria-label')).toBe('2 problems')
		expect(fetchBoard).toHaveBeenCalled()
	})

	it('shows the problem count on Ops as well', async () => {
		fetchBoard.mockResolvedValue(board(1))
		const vm = await mountApp('ops')
		await vi.waitFor(() => {
			expect(workTab(vm.$el).querySelector('.nc-tower-nav__badge').textContent).toBe('1')
		})
		expect(workTab(vm.$el).getAttribute('aria-current')).toBeNull()
	})

	it('hides the badge when the board has no problems', async () => {
		fetchBoard.mockResolvedValue(board(0))
		const vm = await mountApp('home')
		await vi.waitFor(() => expect(fetchBoard).toHaveBeenCalled())
		await Vue.nextTick()
		expect(vm.$el.querySelector('.nc-tower-nav__badge')).toBeNull()
	})

	it('hides the badge when the board poll fails', async () => {
		fetchBoard.mockRejectedValue(new Error('board down'))
		const vm = await mountApp('home')
		await vi.waitFor(() => expect(fetchBoard).toHaveBeenCalled())
		await Vue.nextTick()
		expect(vm.$el.querySelector('.nc-tower-nav__badge')).toBeNull()
	})

	it('uses the count Work reports while that page is open, and does not poll again', async () => {
		const vm = await mountApp('work')
		await vi.waitFor(() => {
			expect(workTab(vm.$el).querySelector('.nc-tower-nav__badge').textContent).toBe('5')
		})
		expect(workTab(vm.$el).getAttribute('aria-current')).toBe('page')
		expect(fetchBoard).not.toHaveBeenCalled()
	})
})
