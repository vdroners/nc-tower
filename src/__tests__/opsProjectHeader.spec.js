import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Vue from 'vue'
import { get } from '../services/api.js'
import Ops from '../views/Ops.vue'

vi.mock('../services/api.js', () => ({
	get: vi.fn(() => Promise.resolve({})),
	post: vi.fn(() => Promise.resolve({})),
}))

vi.mock('../services/appstoreOcs.js', () => ({
	listAppUpdates: vi.fn(() => Promise.resolve({
		available: false,
		apps: [],
		appscount: 0,
	})),
}))

vi.mock('@nextcloud/dialogs', () => ({
	showError: vi.fn(),
	showSuccess: vi.fn(),
}))

const mounted = []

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
 * @param {Element} button
 * @param {string} key
 */
function keydown(button, key) {
	button.dispatchEvent(new KeyboardEvent('keydown', {
		key,
		bubbles: true,
		cancelable: true,
	}))
}

/**
 * @return {Promise<object>}
 */
async function mount() {
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({
		render: (h) => h(Ops),
	}).$mount(el)
	mounted.push(vm)
	await vi.waitFor(() => {
		const ops = findNamed(vm, 'Ops')
		const header = vm.$el.querySelector('.nc-tower-container-group__toggle')
		if (!ops || !header) {
			throw new Error('project header not rendered')
		}
	})
	await Vue.nextTick()
	return vm
}

describe('Ops project group header', () => {
	beforeEach(() => {
		localStorage.clear()
		get.mockImplementation((path) => {
			if (path === '/tower/containers') {
				return Promise.resolve({
					counts: { running: 1, exited: 0, total: 1 },
					containers: [{
						name: 'web',
						status: 'running',
						status_raw: 'Up',
						project: 'alpha',
						health: 'healthy',
						cpu: '1%',
						mem: '10MiB',
						ports: '',
					}],
				})
			}
			if (path === '/tower/stacks') {
				return Promise.resolve({
					stacks: [{ file: 'alpha/docker-compose.yml', dir: '/srv/alpha', services: ['web'] }],
				})
			}
			return Promise.resolve({})
		})
	})

	afterEach(() => {
		while (mounted.length) {
			const vm = mounted.pop()
			const ops = findNamed(vm, 'Ops')
			ops?.poller?.stop()
			vm.$destroy()
		}
		document.body.innerHTML = ''
	})

	it('is a button with an accessible name and toggles the group on Enter', async () => {
		const vm = await mount()
		const header = vm.$el.querySelector('.nc-tower-container-group__toggle')
		const body = vm.$el.querySelector('.nc-tower-container-group__body')
		const stack = vm.$el.querySelector('.nc-tower-container-group__stack')

		expect(header.tagName).toBe('BUTTON')
		expect(header.getAttribute('type')).toBe('button')
		expect(header.getAttribute('aria-label')).toBe('Collapse alpha')
		expect(header.getAttribute('aria-expanded')).toBe('true')
		expect(header.textContent).toContain('alpha')
		expect(stack).toBeTruthy()
		expect(header.contains(stack)).toBe(false)
		expect(body.style.display).not.toBe('none')

		keydown(header, 'Enter')
		await Vue.nextTick()
		expect(body.style.display).toBe('none')
		expect(header.getAttribute('aria-expanded')).toBe('false')
		expect(header.getAttribute('aria-label')).toBe('Expand alpha')

		keydown(header, 'Enter')
		await Vue.nextTick()
		expect(body.style.display).not.toBe('none')

		header.click()
		await Vue.nextTick()
		expect(body.style.display).toBe('none')

		keydown(header, ' ')
		await Vue.nextTick()
		expect(body.style.display).not.toBe('none')
	})

	it('renders the Stacks summary as pinned compose files', async () => {
		const vm = await mount()
		const section = vm.$el.querySelector('#ops\\.stacks')
		expect(section).toBeTruthy()
		expect(section.textContent).toContain('1 compose file(s) pinned')
		expect(section.textContent).not.toContain('pinned dirs')
	})
})
