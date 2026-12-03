// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Vue from 'vue'
import { get, post } from '../services/api.js'
import Ops from '../views/Ops.vue'

vi.mock('../services/api.js', () => ({ get: vi.fn(), post: vi.fn() }))
vi.mock('../services/appstoreOcs.js', () => ({ listAppUpdates: vi.fn(async () => ({})) }))
vi.mock('@nextcloud/dialogs', () => ({ showError: vi.fn(), showSuccess: vi.fn() }))

const backup = {
	id: '20261203-123456-backup-aabbcc',
	kind: 'backup',
	status: 'running',
	exit: null,
	started: 1796297074,
	target: 'Backup',
}
let vm
let jobs
let statusError

function mount() {
	const host = document.body.appendChild(document.createElement('div'))
	vm = new Vue({ render: (h) => h(Ops) }).$mount(host)
}

function button(root, label) {
	return [...root.querySelectorAll('button')].find((el) => el.textContent.trim() === label)
}

beforeEach(() => {
	localStorage.clear()
	jobs = []
	statusError = null
	get.mockImplementation(async (path) => {
		if (path === '/tower/jobs') {
			if (statusError) throw statusError
			return { ok: true, jobs }
		}
		return {}
	})
	post.mockImplementation(async () => {
		jobs = [backup]
		return { ok: true, ...backup }
	})
})

afterEach(() => {
	vm?.$destroy()
	document.body.innerHTML = ''
})

describe.each([1280, 1024])('Ops jobs at %i px', (width) => {
	it('shows an accepted backup as running, survives a status outage, and observes completion', async () => {
		window.innerWidth = width
		mount()

		button(vm.$el, 'Run backup now').click()
		await Vue.nextTick()
		expect(post).not.toHaveBeenCalled()
		const confirm = [...document.querySelectorAll('button')]
			.find((el) => el.textContent.trim() === 'Run backup')
		expect(confirm).toBeTruthy()
		confirm.click()
		await vi.waitFor(() => {
			expect(post).toHaveBeenCalledWith('/tower/backup/run', {})
			expect(document.getElementById('ops.jobs')?.textContent ?? '').toContain('Running')
		})

		statusError = new Error('fixture status outage')
		button(vm.$el, 'Refresh all').click()
		await vi.waitFor(() => {
			const text = document.getElementById('ops.jobs').textContent
			expect(text).toContain('fixture status outage')
			expect(text).toContain('Running')
			expect(text).not.toContain('Failed')
		})

		statusError = null
		jobs = [{ ...backup, status: 'done', exit: 0 }]
		button(vm.$el, 'Refresh all').click()
		await vi.waitFor(() => expect(document.getElementById('ops.jobs').textContent).toContain('Finished'))
		expect(post).toHaveBeenCalledTimes(1)
	})

	it('shows persisted failures after opening Ops without resubmitting work', async () => {
		window.innerWidth = width
		jobs = [{ ...backup, status: 'failed', exit: 5 }]
		mount()

		await vi.waitFor(() => {
			expect(document.getElementById('ops.jobs')?.textContent ?? '').toContain('Failed (exit 5)')
		})
		expect(post).not.toHaveBeenCalled()
	})
})
