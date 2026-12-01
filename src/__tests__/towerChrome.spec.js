import { afterEach, describe, expect, it, vi } from 'vitest'
import Vue from 'vue'
import App from '../App.vue'
import TempStrip from '../components/TempStrip.vue'
import WorkControlDialog from '../components/WorkControlDialog.vue'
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
 * @return {object}
 */
function viewStub(name) {
	return {
		name,
		render(h) {
			return h('div', { class: `${name.toLowerCase()}-stub` })
		},
	}
}

vi.mock('../views/Home.vue', () => ({ default: viewStub('Home') }))
vi.mock('../views/Ops.vue', () => ({ default: viewStub('Ops') }))
vi.mock('../views/Host.vue', () => ({ default: viewStub('Host') }))
vi.mock('../views/Apps.vue', () => ({ default: viewStub('Apps') }))
vi.mock('../views/System.vue', () => ({ default: viewStub('System') }))
vi.mock('../views/Users.vue', () => ({ default: viewStub('Users') }))
vi.mock('../views/Tools.vue', () => ({ default: viewStub('Tools') }))
vi.mock('../views/Work.vue', () => ({ default: viewStub('Work') }))

const mounted = []

/**
 * @param {object} component
 * @param {object} [props]
 * @return {object}
 */
function mount(component, props = {}) {
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({
		render: (h) => h(component, { props }),
	}).$mount(el)
	mounted.push(vm)
	return vm
}

/**
 * @param {Element} root
 * @param {string} label
 * @return {Element|null}
 */
function tab(root, label) {
	return [...root.querySelectorAll('.nc-tower-nav__tab')].find((el) => el.textContent.includes(label)) || null
}

/**
 * @param {string} name
 * @param {string} value
 */
function setToken(name, value) {
	document.documentElement.style.setProperty(name, value)
}

describe('Tower chrome tokens', () => {
	afterEach(() => {
		for (const vm of mounted) {
			vm.$destroy()
			if (vm.$el && vm.$el.remove) {
				vm.$el.remove()
			}
		}
		mounted.length = 0
		document.documentElement.removeAttribute('style')
		document.body.replaceChildren()
	})

	it('gives Work a clipboard icon and leaves Ops on activity', () => {
		fetchBoard.mockResolvedValue({ schema: 1, items: [] })
		const vm = mount(App, { page: 'home' })
		const workIcon = tab(vm.$el, 'Work').querySelector('.nc-tower-icon')
		const opsIcon = tab(vm.$el, 'Ops').querySelector('.nc-tower-icon')
		expect(workIcon.innerHTML).toContain('M9 5h-2a2 2 0 0 0 -2 2v12')
		expect(workIcon.innerHTML).not.toContain('M3 12h4l3 8')
		expect(opsIcon.innerHTML).toContain('M3 12h4l3 8')
	})

	it('paints status chips with the primary element text token', () => {
		setToken('--color-primary-element-text', 'rgb(10, 20, 30)')
		setToken('--color-success', 'rgb(1, 2, 3)')
		setToken('--color-warning', 'rgb(4, 5, 6)')
		setToken('--color-error', 'rgb(7, 8, 9)')
		mount(App, { page: 'home' })
		for (const name of ['ok', 'warn', 'crit']) {
			const chip = document.createElement('span')
			chip.className = `nc-tower-chip--${name}`
			document.body.appendChild(chip)
			expect(getComputedStyle(chip).color).toBe('rgb(10, 20, 30)')
		}
	})

	it('paints a cool temperature bar from the success token, not a raw green', () => {
		setToken('--color-success', 'rgb(11, 22, 33)')
		setToken('--color-primary-element-text', 'rgb(9, 9, 9)')
		const vm = mount(TempStrip, {
			sensors: [{ chip: 'k10temp', label: 'Tccd1', celsius: 42 }],
		})
		const fill = vm.$el.querySelector('.nc-tower-temp-strip__fill')
		expect(fill.className).toContain('nc-tower-temp-strip__fill--ok')
		expect(getComputedStyle(fill).backgroundColor).toBe('rgb(11, 22, 33)')
	})

	it('falls back to the primary element text token when success is unset', () => {
		document.documentElement.style.removeProperty('--color-success')
		setToken('--color-primary-element-text', 'rgb(12, 13, 14)')
		const vm = mount(TempStrip, {
			sensors: [{ chip: 'k10temp', label: 'Tccd1', celsius: 42 }],
		})
		const fill = vm.$el.querySelector('.nc-tower-temp-strip__fill')
		expect(getComputedStyle(fill).backgroundColor).toBe('rgb(12, 13, 14)')
	})

	it('paints the work dialog scrim with the box shadow token', async () => {
		setToken('--color-box-shadow', 'rgb(21, 22, 23)')
		const vm = mount(WorkControlDialog, {
			open: true,
			kind: 'pause',
			title: 'Pause FU queue',
			confirmLabel: 'Pause',
		})
		await Vue.nextTick()
		const mask = vm.$el.classList.contains('modal-mask')
			? vm.$el
			: vm.$el.querySelector('.modal-mask')
		expect(mask).toBeTruthy()
		expect(mask.classList.contains('nc-tower-work-dialog')).toBe(true)
		expect(getComputedStyle(mask).backgroundColor).toBe('rgb(21, 22, 23)')
	})
})
