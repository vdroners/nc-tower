import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Vue from 'vue'
import HostInventoryPanels from '../components/HostInventoryPanels.vue'
import { get } from '../services/api.js'
import Ops from '../views/Ops.vue'

vi.mock('../services/api.js', () => ({
	get: vi.fn(),
	post: vi.fn(),
}))

vi.mock('../services/appstoreOcs.js', () => ({
	listAppUpdates: vi.fn(() => Promise.resolve({ available: false, appscount: 0 })),
}))

vi.mock('@nextcloud/dialogs', () => ({
	showError: vi.fn(),
	showSuccess: vi.fn(),
}))

const unreadable = { raw_present: false, degraded: null, arrays: [] }
const legacyUnreadable = { raw_present: false, degraded: false, arrays: [] }
const empty = { raw_present: true, degraded: false, arrays: [] }
const healthy = {
	raw_present: true,
	degraded: false,
	arrays: [{ name: 'md0', degraded: false, members: [{ name: 'sdc1', flag: 'S' }] }],
}
const mixed = {
	raw_present: true,
	degraded: true,
	arrays: [...healthy.arrays, { name: 'md1', degraded: true }],
}

let vm

function mount(component, props = {}) {
	const el = document.createElement('div')
	document.body.appendChild(el)
	vm = new Vue({ render: (h) => h(component, { props }) }).$mount(el)
	return vm.$el
}

beforeEach(() => {
	localStorage.clear()
})

afterEach(() => {
	vm?.$destroy()
	vm = undefined
	document.body.innerHTML = ''
})

describe('Host storage RAID status', () => {
	it.each([
		['unreadable', unreadable, 'unknown', 'warn', 'warn'],
		['older sidecar with unreadable status', legacyUnreadable, 'unknown', 'warn', 'warn'],
		['readable without arrays', empty, 'none', 'ok', 'ok'],
		['healthy with a spare', healthy, 'ok', 'ok', 'ok'],
		['degraded', mixed, 'degraded', 'crit', 'warn'],
	])('renders %s', async (label, raid, status, severity, chipSeverity) => {
		const root = mount(HostInventoryPanels, {
			capabilities: ['storage-topology'],
			storage: { ok: true, raid, lsblk: { blockdevices: [{ name: 'sda', type: 'disk' }] } },
		})
		const section = root.querySelector('[id="host.storage-topology"]')
		const toggle = section.querySelector('.nc-tower-section__toggle')
		if (toggle.getAttribute('aria-expanded') === 'false') {
			toggle.click()
			await Vue.nextTick()
		}
		const chip = section.querySelector('.nc-tower-section__body > .nc-tower-chip')
		expect(toggle.getAttribute('aria-expanded')).toBe('true')
		expect(section.getAttribute('data-severity')).toBe(severity)
		expect(chip.textContent.trim()).toBe(`RAID ${status}`)
		expect(chip.classList.contains(`nc-tower-chip--${chipSeverity}`)).toBe(true)
		expect(section.querySelector('.nc-tower-storage-disk').textContent).toContain('sda')
	})
})

describe('Ops RAID attention', () => {
	it.each([
		['unreadable', unreadable, 'RAID status unknown', 'Could not read /proc/mdstat'],
		['older sidecar with unreadable status', legacyUnreadable, 'RAID status unknown', 'Could not read /proc/mdstat'],
		['mixed', mixed, 'RAID array degraded', 'md1'],
		['readable without arrays', empty, null, null],
		['healthy with a spare', healthy, null, null],
	])('renders the attention result for %s', async (label, raid, title, detail) => {
		get.mockImplementation(async (path) => (path === '/tower/storage' ? { ok: true, raid } : {}))
		const root = mount(Ops)
		await vi.waitFor(() => expect(vm.$children[0].storageTopo.raid).toEqual(raid))
		await Vue.nextTick()
		const item = [...root.querySelectorAll('.nc-tower-attention__text')]
			.find((row) => row.querySelector('strong').textContent.includes('RAID'))
		expect(item?.querySelector('strong').textContent ?? null).toBe(title)
		expect(item?.querySelector('.nc-tower-attention__detail').textContent ?? null).toBe(detail)
	})
})
