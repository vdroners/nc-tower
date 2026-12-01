/**
 * The Work tab usage panel view-model.
 *
 * Deliberately dependency-free: it imports the view-model and the fixtures
 * only, never `vue` or a `.vue` file. A checkout that has not npm-installed
 * (the worktree rule, and this sandbox) can still run it, so the suite is
 * green in CI and offline instead of dying on `Cannot find module 'vue'`.
 * The SFC is guarded separately: its template must not grow a button, since
 * F already shipped every control the Work tab needs.
 *
 * The board payloads are the schema-1 shapes the sidecar allowlist passes
 * through (sidecar/workboard.py): providers with sidecar field names, a
 * ledger, and per-item cost roll-up keys. A field the board does not have
 * must stay "—" rather than becoming zero.
 */
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { ledgerInfo, providerRows, sliceRows, usagePanel } from '../services/workUsage.js'
import { board } from './workUsageFixtures.js'

// Vite rewrites `new URL(relative, import.meta.url)` into a dev-server URL.
// readFileSync then throws "The URL must be of scheme file" and the suite
// never collects. Resolve the real path the way workView.spec.js does.
const HERE = dirname(fileURLToPath(import.meta.url))
const PANEL = readFileSync(join(HERE, '../components/WorkUsagePanel.vue'), 'utf8')
const WORK = readFileSync(join(HERE, '../views/Work.vue'), 'utf8')

describe('usagePanel', () => {
	it('rolls up a full board: health strip, ledger, and $ to merge per slice', () => {
		const panel = usagePanel(board())
		expect(panel.providers).toHaveLength(4)
		expect(panel.providers.map((row) => row.id)).toEqual(['zai', 'gemini', 'nvidia', 'openrouter'])
		expect(panel.providers[0]).toMatchObject({
			runsText: '9/12 ok',
			rateLimitsText: '3 rate limits',
			timeoutsText: '1 timeout',
			lastSuccessText: 'last success 2026-11-30T13:40:00-08:00',
			backoffText: 'back-off now',
			emptyRepliesText: '2 empty replies',
			state: 'amber',
			level: 'warn',
		})
		expect(panel.providers[1].emptyRepliesText).toBeNull()
		expect(panel.providers[1].backoffText).toBeNull()
		// 0.60 is the slice that actually carries a figure; the total sums
		// only the slices with one, so an unmerged slice cannot inflate it.
		expect(panel.toMergeTotalText).toBe('$0.60')
		expect(panel.ledger.todayText).toBe('$1.85')
		expect(panel.ledger.weekText).toBe('$9.40')
		expect(panel.ledger.savedText).toBe('$4.50')
		expect(panel.slices).toHaveLength(2)
		expect(panel.slices[0]).toMatchObject({
			id: 'wb-c1-view',
			toMergeText: '$0.60',
			perPassedText: '$0.20',
			effortText: '2 builds · 1 gate · 1 rerun · 1 merge test',
		})
		expect(panel.slices[1].effortText).toBeNull()
		// No $ to merge yet for the queued slice: honest em dash, not $0.00.
		expect(panel.slices[1].toMergeText).toBe('—')
		expect(panel.slices[1].perPassedText).toBe('$0.15')
		expect(panel.any).toBe(true)
	})

	it('says the saved total is partial when token totals are incomplete', () => {
		const panel = usagePanel(board({ ledger: { today_usd: 2.0, saved_usd: 1.0, partial: true } }))
		expect(panel.ledger.partial).toBe(true)
		expect(panel.ledger.savedText).toBe('partial')
		expect(panel.ledger.savedText).not.toBe('$1.00')
	})

	it('keeps an honest empty state when the board carries no usage data', () => {
		const panel = usagePanel(board({ providers: [], ledger: null, items: [] }))
		expect(panel.any).toBe(false)
		expect(panel.hasProviders).toBe(false)
		expect(panel.hasSlices).toBe(false)
		expect(panel.hasLedger).toBe(false)
		expect(panel.toMergeTotalText).toBe('—')
	})

	it('reads back-off now and omits empty replies when that count is absent', () => {
		const rows = providerRows({
			providers: [
				{ id: 'gemini', runs: 8, ok: 8, backoff_now: true },
				{ id: 'nvidia', runs: 4, ok: 4, backoff_now: false },
			],
		})
		expect(rows[0]).toMatchObject({
			state: 'amber',
			backoffText: 'back-off now',
			emptyRepliesText: null,
		})
		expect(rows[1].backoffText).toBeNull()
		expect(rows[1].state).toBe('green')
		expect(providerRows({ providers: [{ id: 'zai', runs: 1, ok: 1, empty_replies: 0 }] })[0].emptyRepliesText).toBeNull()
	})

	it('keeps a slice that has roll-up counts but no dollar yet', () => {
		const rows = sliceRows({
			items: [{ id: 'a', title: 'A', builds: 1, gates: 0, reruns: 0 }],
		})
		expect(rows).toHaveLength(1)
		expect(rows[0]).toMatchObject({
			toMergeText: '—',
			perPassedText: '—',
			costText: '—',
			effortText: '1 build · 0 gates · 0 reruns',
		})
	})

	it('shows unknown, never zero, for a provider with no counts', () => {
		const rows = providerRows({ providers: [{ id: 'zai', last_success: '2026-11-30T12:00:00-08:00' }] })
		expect(rows).toHaveLength(1)
		expect(rows[0]).toMatchObject({
			state: 'unknown',
			level: 'idle',
			runsText: '—',
			runs: null,
			rateLimitsText: null,
		})
	})

	it('drops junk rows and non-numeric counts instead of inventing figures', () => {
		expect(providerRows({ providers: ['nope', { runs: 4 }] })).toHaveLength(0)
		expect(sliceRows({ items: [{ id: 'a', title: 'A', to_merge_usd: '1.5' }] })).toMatchObject([
			{ toMergeText: '$1.50' },
		])
		expect(ledgerInfo({ ledger: { week_usd: null } }).weekText).toBe('—')
		expect(usagePanel(null).any).toBe(false)
	})

	it('reads a board-level roll-up map keyed by item id', () => {
		const rows = sliceRows({
			items: [{ id: 'a', title: 'A' }],
			rollup: { a: { to_merge_usd: 2.5, usd_per_verified_item: 0.5 } },
		})
		expect(rows).toHaveLength(1)
		expect(rows[0]).toMatchObject({
			id: 'a',
			title: 'A',
			toMergeText: '$2.50',
			perPassedText: '$0.50',
		})
	})
})

describe('WorkUsagePanel.vue', () => {
	it('renders the strip, the ledger, and the slice table', () => {
		expect(PANEL).toContain('nc-tower-work-provider')
		expect(PANEL).toContain('$ to merge'.replace('$ ', ''))
		expect(PANEL).toContain('provider.emptyRepliesText')
		expect(PANEL).toContain('slice.effortText')
		expect(PANEL).toMatch(/panel\.ledger\.(todayText|weekText|savedText)/)
		expect(PANEL).toMatch(/panel\.slices/)
	})

	it('adds no buttons, so F keeps owning the Work tab controls', () => {
		const template = PANEL.split('<script>')[0]
		expect(template).not.toMatch(/<button/i)
		expect(template).not.toMatch(/(@|v-on:)click/)
	})

	it('stacks slices on a phone so the Work tab stays free of a data table', () => {
		const template = PANEL.split('<script>')[0]
		expect(template).toMatch(/v-if="phone && panel\.hasSlices"/)
		expect(template).toContain('nc-tower-work-usage__cards')
		const phoneBlock = template.split('v-else-if="panel.hasSlices"')[0]
		expect(phoneBlock).not.toMatch(/<table/i)
	})
})

describe('Work.vue usage placement', () => {
	it('puts the usage panel above the OpenClaw queue lane', () => {
		const usageAt = WORK.indexOf('<WorkUsagePanel')
		const laneAt = WORK.indexOf('nc-tower-work-queue-controls')
		expect(usageAt).toBeGreaterThan(-1)
		expect(laneAt).toBeGreaterThan(-1)
		expect(usageAt).toBeLessThan(laneAt)
		expect(WORK).toContain('<WorkUsagePanel :board="sourceBoard" :phone="phone" />')
	})
})