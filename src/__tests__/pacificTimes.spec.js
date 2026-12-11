import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Vue from 'vue'

import { get } from '../services/api.js'
import { formatReset } from '../services/workboard.js'
import Home from '../views/Home.vue'
import Ops from '../views/Ops.vue'
import System from '../views/System.vue'

// The host checkout is America/Los_Angeles. These mounts have to prove the
// labels survive a browser that is not on Pacific time, including the
// half-hour zone whose local hours do not line up with epoch hours.
process.env.TZ = 'Asia/Kolkata'

vi.mock('../services/api.js', () => ({ get: vi.fn(), post: vi.fn() }))
vi.mock('../services/appstoreOcs.js', () => ({
	listAppUpdates: vi.fn(async () => ({ available: false, appscount: 0 })),
}))
vi.mock('@nextcloud/dialogs', () => ({ showError: vi.fn(), showSuccess: vi.fn() }))
vi.mock('@nextcloud/router', () => ({
	generateUrl: (url) => url,
	generateOcsUrl: (url) => url,
}))

const MIDNIGHT = Date.parse('2026-11-01T07:00:00Z') / 1000
const FIRST_ONE = Date.parse('2026-11-01T08:30:00Z') / 1000
const SECOND_ONE = Date.parse('2026-11-01T09:30:00Z') / 1000

const EXPECTED = [
	{ text: '2026-11-01 00:00:00 PDT', utc: '2026-11-01T07:00:00.000Z' },
	{ text: '2026-11-01 01:30:00 PDT', utc: '2026-11-01T08:30:00.000Z' },
	{ text: '2026-11-01 01:30:00 PST', utc: '2026-11-01T09:30:00.000Z' },
]

let vm

/**
 * @param {Element} root
 * @return {Array<{text: string, utc: string}>}
 */
function clocks(root) {
	return [...root.querySelectorAll('span[title]')].map((el) => ({
		text: el.textContent.trim(),
		utc: el.getAttribute('title'),
	}))
}

function mount(component) {
	const host = document.body.appendChild(document.createElement('div'))
	vm = new Vue({ render: (h) => h(component) }).$mount(host)
	return vm
}

beforeEach(() => {
	localStorage.clear()
	expect(Intl.DateTimeFormat().resolvedOptions().timeZone).toMatch(/Kolkata|Calcutta/)
	// Pacific midnight is 12:30 in India. A local-clock render would not say 00:00.
	expect(new Date(MIDNIGHT * 1000).getHours()).toBe(12)
})

afterEach(() => {
	vm?.$destroy()
	vm = undefined
	document.body.innerHTML = ''
})

describe('System and Ops incident times', () => {
	it('renders one Pacific clock for the same epochs, with UTC on the title', async () => {
		get.mockImplementation(async (path) => {
			if (path === '/ncadmin/sessions') {
				return {
					rows: [
						{ uid: 'a', name: 'midnight', type: 'desktop', last_activity: MIDNIGHT },
						{ uid: 'b', name: 'pdt', type: 'desktop', last_activity: FIRST_ONE },
						{ uid: 'c', name: 'pst', type: 'desktop', last_activity: SECOND_ONE },
					],
				}
			}
			if (path === '/ncadmin/bruteforce') {
				return { rows: [], total_24h: 0 }
			}
			return {}
		})
		const system = mount(System)
		await vi.waitFor(() => {
			const found = clocks(system.$el)
			expect(found).toEqual(expect.arrayContaining(EXPECTED))
		})
		const systemClocks = clocks(system.$el).filter((row) => EXPECTED.some((item) => item.utc === row.utc))
		expect(systemClocks).toEqual(EXPECTED)
		system.$destroy()
		document.body.innerHTML = ''
		vm = undefined

		get.mockImplementation(async (path) => {
			if (path === '/tower/jobs') {
				return {
					ok: true,
					jobs: [
						{ id: 'm', kind: 'backup', status: 'done', exit: 0, started: MIDNIGHT, target: 'Backup' },
						{ id: 'd', kind: 'backup', status: 'done', exit: 0, started: FIRST_ONE, target: 'Backup' },
						{ id: 's', kind: 'backup', status: 'done', exit: 0, started: SECOND_ONE, target: 'Backup' },
					],
				}
			}
			if (path === '/tower/ops-inbox') {
				return {
					backup: { name: 'nightly.tgz', mtime: MIDNIGHT, status: 'ok', summary: 'fresh' },
					critical_recent: [{ name: 'alert.json', monitor: 'disk', status: 'crit', mtime: SECOND_ONE }],
				}
			}
			if (path === '/tower/backup') {
				return {
					count: 3,
					items: [
						{ name: 'midnight.tgz', size: 1, mtime: MIDNIGHT },
						{ name: 'pdt.tgz', size: 1, mtime: FIRST_ONE },
						{ name: 'pst.tgz', size: 1, mtime: SECOND_ONE },
					],
				}
			}
			if (path === '/tower/docker/events') {
				return {
					events: [
						{ time: MIDNIGHT, Type: 'container', Action: 'start', Actor: { Attributes: { name: 'midnight' } } },
						{ time: FIRST_ONE, Type: 'container', Action: 'start', Actor: { Attributes: { name: 'pdt' } } },
						{ time: SECOND_ONE, Type: 'container', Action: 'die', Actor: { Attributes: { name: 'pst' } } },
					],
				}
			}
			return {}
		})
		const ops = mount(Ops)
		await vi.waitFor(() => {
			const found = clocks(ops.$el)
			expect(found.filter((row) => row.utc === EXPECTED[2].utc).length).toBeGreaterThan(0)
			expect(found).toEqual(expect.arrayContaining(EXPECTED))
		})
		const opsClocks = clocks(ops.$el)
		for (const item of EXPECTED) {
			const hits = opsClocks.filter((row) => row.utc === item.utc)
			expect(hits.length).toBeGreaterThan(0)
			expect(hits.every((row) => row.text === item.text)).toBe(true)
		}
		// The two 01:30 cells stay distinct: PDT is the earlier autumn hour.
		const pdt = opsClocks.find((row) => row.utc === EXPECTED[1].utc)
		const pst = opsClocks.find((row) => row.utc === EXPECTED[2].utc)
		expect(pdt.text).toBe('2026-11-01 01:30:00 PDT')
		expect(pst.text).toBe('2026-11-01 01:30:00 PST')
		expect(pdt.text).not.toBe(pst.text)
		// The ISO form stays on the title. The visible cell is the Pacific clock.
		expect(ops.$el.textContent).not.toContain('2026-11-01T08:30:00.000Z')
		for (const item of EXPECTED) {
			expect(systemClocks.find((row) => row.utc === item.utc).text)
				.toBe(opsClocks.find((row) => row.utc === item.utc).text)
		}
	})
})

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

describe('Home alert hours', () => {
	it('buckets Pacific midnight and both autumn hours while the browser is in India', async () => {
		const early = new Date('2026-11-01T08:10:00Z')
		const late = new Date('2026-11-01T08:50:00Z')
		// Same Pacific hour, two different India hours. A local floor would split them.
		expect(early.getHours()).not.toBe(late.getHours())

		const now = vi.spyOn(Date, 'now').mockReturnValue(Date.parse('2026-11-01T12:00:00Z'))
		get.mockImplementation(async (path) => {
			if (String(path).startsWith('/tower/ops-timeline')) {
				return {
					events: [
						{ ts: Date.parse('2026-10-31T12:30:00Z') / 1000, status: 'warn' },
						{ ts: Date.parse('2026-11-01T06:20:00Z') / 1000, status: 'warn' },
						{ ts: Date.parse('2026-11-01T07:10:00Z') / 1000, status: 'critical' },
						{ ts: early.getTime() / 1000, status: 'warn' },
						{ ts: late.getTime() / 1000, status: 'warn' },
						{ ts: Date.parse('2026-11-01T09:10:00Z') / 1000, status: 'crit' },
					],
				}
			}
			if (path === '/tower/workboard') {
				return { schema: 1, generated_at: '2026-11-01T12:00:00.000Z', items: [], slots: { used: 0, max: 1 } }
			}
			return {}
		})

		const root = mount(Home)
		await vi.waitFor(() => {
			const home = findNamed(root, 'Home')
			const warnings = home.timelineDatasets[0].data.reduce((sum, count) => sum + count, 0)
			expect(warnings).toBe(3)
		})

		const home = findNamed(root, 'Home')
		const labels = home.timelineLabels
		const warnings = home.timelineDatasets[0].data
		const critical = home.timelineDatasets[1].data
		const evening = labels.indexOf('10-31 23:00 PDT')
		const midnight = labels.indexOf('11-01 00:00 PDT')
		const firstOne = labels.indexOf('11-01 01:00 PDT')
		const secondOne = labels.indexOf('11-01 01:00 PST')

		expect(labels).toHaveLength(24)
		expect(labels[0]).toBe('10-31 06:00 PDT')
		expect(labels[23]).toBe('11-01 04:00 PST')
		expect(midnight).toBe(evening + 1)
		expect(firstOne).toBe(midnight + 1)
		expect(secondOne).toBe(firstOne + 1)
		expect(warnings[evening]).toBe(1)
		expect(critical[midnight]).toBe(1)
		expect(warnings[firstOne]).toBe(2)
		expect(critical[secondOne]).toBe(1)
		expect(critical.reduce((sum, count) => sum + count, 0)).toBe(2)

		const chart = findNamed(root, 'TowerChart')
		expect(chart).not.toBeNull()
		expect(chart.labels).toEqual(labels)
		expect(root.$el.querySelector('canvas').getAttribute('aria-label')).toBe('Ops alerts by hour')
		expect(labels.filter((label) => label.endsWith('PDT') || label.endsWith('PST')).length).toBe(24)
		now.mockRestore()
	})

	it('keeps ALF-28 Work source timestamps on their own helper', () => {
		expect(formatReset('2026-12-03T04:00:00-08:00')).toBe('Thu 4:00 AM PT')
		expect(formatReset('2026-11-29 18:05')).toBe('2026-11-29 18:05')
	})
})
