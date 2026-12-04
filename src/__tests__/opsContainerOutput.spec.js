import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Vue from 'vue'
import { get } from '../services/api.js'
import Ops from '../views/Ops.vue'

vi.mock('../services/api.js', () => ({
	get: vi.fn(),
	post: vi.fn(),
}))

vi.mock('../services/appstoreOcs.js', () => ({
	listAppUpdates: vi.fn().mockResolvedValue({ available: false, apps: [], appscount: 0 }),
}))

vi.mock('@nextcloud/dialogs', () => ({
	showError: vi.fn(),
	showSuccess: vi.fn(),
}))

// Keep Ops and OutputDialog mounted while bypassing popover positioning and focus trapping.
vi.mock('@nextcloud/vue/dist/Components/NcActions.js', () => ({
	default: {
		render(h) {
			return h('div', this.$slots.default)
		},
	},
}))

vi.mock('@nextcloud/vue/dist/Components/NcDialog.js', () => ({
	default: {
		props: ['open', 'name'],
		render(h) {
			if (!this.open) {
				return null
			}
			return h('section', { attrs: { role: 'dialog', 'aria-label': this.name } }, [
				h('button', { on: { click: () => this.$emit('update:open', false) } }, 'Close'),
				...this.$slots.default,
			])
		},
	},
}))

const containers = ['web', 'worker'].map((name) => ({
	name,
	project: 'test',
	status: 'running',
	status_raw: 'Up',
	loggable: true,
}))
const requests = []
let vm

async function mount() {
	const el = document.createElement('div')
	document.body.appendChild(el)
	vm = new Vue({ render: (h) => h(Ops) }).$mount(el)
	await Vue.nextTick()
	await Vue.nextTick()
}

function output() {
	return document.querySelector('.nc-tower-output__body')
}

async function openLogs(name) {
	vm.$el.querySelector(`button[aria-label="Logs for ${name}"]`).click()
	await Vue.nextTick()
}

async function openInspect(name) {
	const row = vm.$el.querySelector(`button[aria-label="Logs for ${name}"]`).closest('tr')
	const inspect = [...row.querySelectorAll('button')].find((button) => button.textContent.trim() === 'Inspect')
	inspect.click()
	await Vue.nextTick()
}

async function reply(request, data) {
	request.resolve(data)
	await new Promise((resolve) => setTimeout(resolve, 0))
}

async function fail(request, message) {
	request.reject(new Error(message))
	await new Promise((resolve) => setTimeout(resolve, 0))
}

describe('Ops container output', () => {
	beforeEach(() => {
		localStorage.clear()
		requests.length = 0
		get.mockImplementation((path, params) => {
			if (path === '/tower/containers') {
				return Promise.resolve({ containers })
			}
			if (path === '/tower/docker/volumes') {
				return params?.name
					? new Promise((resolve, reject) => requests.push({ path, resolve, reject }))
					: Promise.resolve({ volumes: [{ Name: 'test-data' }] })
			}
			if (/^\/tower\/containers\/[^/]+\/(logs|inspect)$/.test(path)) {
				return new Promise((resolve, reject) => requests.push({ path, resolve, reject }))
			}
			return Promise.resolve({})
		})
	})

	afterEach(() => {
		vm?.$destroy()
		vm = null
		document.body.innerHTML = ''
		vi.useRealTimers()
	})

	it('keeps a late log result out of another container’s dialog', async () => {
		await mount()
		await openLogs('web')
		await openLogs('worker')
		expect(requests.map(({ path }) => path)).toEqual([
			'/tower/containers/web/logs',
			'/tower/containers/worker/logs',
		])

		await reply(requests[0], { logs: 'web log line' })
		expect(output().textContent).toBe('Loading…')

		await reply(requests[1], { logs: 'worker log line' })
		expect(output().textContent).toBe('worker log line')
	})

	it('keeps a late inspect error out of a log dialog and shows the current error', async () => {
		await mount()
		await openInspect('web')
		await openLogs('worker')
		expect(requests.map(({ path }) => path)).toEqual([
			'/tower/containers/web/inspect',
			'/tower/containers/worker/logs',
		])

		await fail(requests[1], 'worker logs unavailable')
		expect(output().textContent).toBe('worker logs unavailable')
		await fail(requests[0], 'web inspect unavailable')
		expect(output().textContent).toBe('worker logs unavailable')
	})

	it('keeps a late inspect result out of a reopened dialog for the same container', async () => {
		await mount()
		await openInspect('web')
		output().closest('[role=dialog]').querySelector('button').click()
		await Vue.nextTick()
		expect(output()).toBeNull()
		await openInspect('web')
		expect(requests.map(({ path }) => path)).toEqual([
			'/tower/containers/web/inspect',
			'/tower/containers/web/inspect',
		])

		await reply(requests[1], { inspect: [{ Config: { Image: 'current-image' } }] })
		expect(output().textContent).toContain('Image: current-image')
		await reply(requests[0], { inspect: [{ Config: { Image: 'old-image' } }] })
		expect(output().textContent).toContain('Image: current-image')
	})

	it('keeps a late volume inspect result out of container logs', async () => {
		await mount()
		const volumeRow = [...vm.$el.querySelectorAll('tr')].find((row) => row.cells[0]?.textContent.trim() === 'test-data')
		volumeRow.querySelector('button').click()
		await openLogs('worker')
		expect(get).toHaveBeenCalledWith('/tower/docker/volumes', { name: 'test-data' })

		await reply(requests[1], { logs: 'worker log line' })
		await reply(requests[0], { inspect: { Name: 'test-data' } })
		expect(output().textContent).toBe('worker log line')
	})

	it('keeps a pending follow response out of inspect and stops polling logs', async () => {
		vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
		await mount()
		await openLogs('web')
		await reply(requests[0], { logs: 'initial logs' })

		document.querySelector('.nc-tower-output__bar input').click()
		await Vue.nextTick()
		await vi.advanceTimersByTimeAsync(2000)
		await openInspect('worker')
		expect(requests.map(({ path }) => path)).toEqual([
			'/tower/containers/web/logs',
			'/tower/containers/web/logs',
			'/tower/containers/worker/inspect',
		])

		await reply(requests[2], { inspect: [{ Config: { Image: 'worker-image' } }] })
		await reply(requests[1], { logs: 'late follow logs' })
		expect(output().textContent).toContain('Image: worker-image')
		await vi.advanceTimersByTimeAsync(2000)
		expect(requests).toHaveLength(3)
	})
})
