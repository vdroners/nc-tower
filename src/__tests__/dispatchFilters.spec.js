import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import Vue from 'vue'
import DispatchBoard from '../components/work/DispatchBoard.vue'
import { parseFilters, filtersToSearch, filterColumns, emptyFilters, toggleChip } from '../services/dispatchFilters.js'
import { dispatchBoard } from '../services/dispatchBoard.js'

const NOW = Date.parse('2026-12-14T20:00:00Z')

/**
 * @param {string} id
 * @param {string} column
 * @param {string} repo
 * @param {string} lane
 * @return {object}
 */
function slice(id, column, repo, lane) {
	return {
		id,
		column,
		step: { name: 'x', label: 'X' },
		waiting: { kind: 'none', text: '' },
		priority: 'normal',
		repo,
		branch: `feat/${id}`,
		free_rescue: null,
		queue_pos: { pos: 1, of: 1, lane },
	}
}

const BOARD = {
	dispatch: {
		read_at: Math.floor((NOW - 60 * 1000) / 1000),
		slices: [
			slice('a-one', 'building', 'nc-tower', 'sonnet'),
			slice('b-two', 'building', 'alfred', 'opus'),
			slice('c-three', 'review', 'nc-tower', 'opus'),
			slice('d-four', 'queued', 'webmin', 'sonnet'),
			slice('e-five', 'landed', 'nc-tower', 'sonnet'),
		],
	},
}

const mounted = []

/**
 * Mounts the real DispatchBoard in the document (same pattern as the
 * other Work specs; @vue/test-utils is not a dependency here).
 *
 * @param {object} [board]
 * @return {Vue}
 */
function mountBoard(board = BOARD) {
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({ render: (h) => h(DispatchBoard, { props: { board, nowMs: NOW } }) }).$mount(el)
	mounted.push(vm)
	return vm
}

/**
 * @param {Vue} vm
 * @param {string} selector
 * @return {Element|null}
 */
function q(vm, selector) {
	return vm.$el.querySelector(selector)
}

/**
 * @param {Vue} vm
 * @param {string} selector
 * @return {Promise<void>}
 */
async function click(vm, selector) {
	q(vm, selector).click()
	await Vue.nextTick()
}

/**
 * @param {Vue} vm
 * @return {string[]} slice ids on show
 */
function shown(vm) {
	return Array.from(vm.$el.querySelectorAll('article[data-slice]')).map((a) => a.getAttribute('data-slice')).sort()
}

beforeEach(() => {
	window.history.replaceState(null, '', '/?view=detail&tab=pipeline')
})

afterEach(() => {
	while (mounted.length) {
		const vm = mounted.pop()
		vm.$destroy()
		vm.$el.remove()
	}
})

describe('dispatchFilters service', () => {
	const columns = dispatchBoard(BOARD, NOW).columns

	it('ANDs two chips from different groups', () => {
		const f = { ...emptyFilters(), repo: ['nc-tower'], lane: ['opus'] }
		const ids = filterColumns(columns, f).flatMap((c) => c.cards.map((x) => x.id))
		expect(ids).toEqual(['c-three'])
	})

	it('ORs two repos in one group', () => {
		const f = { ...emptyFilters(), repo: ['alfred', 'webmin'] }
		const ids = filterColumns(columns, f).flatMap((c) => c.cards.map((x) => x.id)).sort()
		expect(ids).toEqual(['b-two', 'd-four'])
	})

	it('searches slice id and branch, case-insensitively', () => {
		const byId = filterColumns(columns, { ...emptyFilters(), q: 'THREE' })
		expect(byId.flatMap((c) => c.cards).map((x) => x.id)).toEqual(['c-three'])
		const byBranch = filterColumns(columns, { ...emptyFilters(), q: 'feat/d-' })
		expect(byBranch.flatMap((c) => c.cards).map((x) => x.id)).toEqual(['d-four'])
	})

	it('round-trips through the URL query and keeps other params', () => {
		const f = { repo: ['alfred', 'nc-tower'], column: ['building'], lane: ['opus'], q: 'two words' }
		const search = filtersToSearch('?view=detail&tab=pipeline', f)
		expect(search).toContain('view=detail')
		expect(parseFilters(search)).toEqual(f)
		expect(filtersToSearch(search, emptyFilters())).toBe('?view=detail&tab=pipeline')
	})

	it('toggleChip adds then removes a value', () => {
		const on = toggleChip(emptyFilters(), 'repo', 'alfred')
		expect(on.repo).toEqual(['alfred'])
		expect(toggleChip(on, 'repo', 'alfred').repo).toEqual([])
	})
})

describe('DispatchBoard with filters (mount)', () => {
	it('shows every slice with no chips selected', () => {
		const w = mountBoard()
		expect(shown(w)).toEqual(['a-one', 'b-two', 'c-three', 'd-four', 'e-five'])
		expect(q(w, '[data-testid="filter-clear"]')).toBeNull()
	})

	it('changes the board list when a chip is clicked, ANDs groups, ORs repos', async () => {
		const w = mountBoard()
		await click(w, '[data-group="repo"] [data-chip="nc-tower"]')
		expect(shown(w)).toEqual(['a-one', 'c-three', 'e-five'])
		expect(window.location.search).toContain('repo=nc-tower')
		expect(window.location.search).toContain('tab=pipeline')

		await click(w, '[data-group="lane"] [data-chip="opus"]')
		expect(shown(w)).toEqual(['c-three'])

		await click(w, '[data-group="lane"] [data-chip="opus"]')
		await click(w, '[data-group="repo"] [data-chip="alfred"]')
		expect(shown(w)).toEqual(['a-one', 'b-two', 'c-three', 'e-five'])
		expect(q(w, '[data-testid="filter-shown"]').textContent.trim()).toBe('showing 4 of 5')
	})

	it('filters on the column chip and the text search', async () => {
		const w = mountBoard()
		await click(w, '[data-group="column"] [data-chip="building"]')
		expect(shown(w)).toEqual(['a-one', 'b-two'])
		const input = q(w, '[data-testid="filter-q"]')
		input.value = 'b-t'
		input.dispatchEvent(new Event('input'))
		await Vue.nextTick()
		expect(shown(w)).toEqual(['b-two'])
		expect(window.location.search).toContain('q=b-t')
	})

	it('reopens the same chips from the query on reload', () => {
		window.history.replaceState(null, '', '/?view=detail&tab=pipeline&repo=alfred&repo=webmin&col=queued')
		const w = mountBoard()
		expect(shown(w)).toEqual(['d-four'])
		const active = Array.from(w.$el.querySelectorAll('.is-active')).map((b) => b.getAttribute('data-chip')).sort()
		expect(active).toEqual(['alfred', 'queued', 'webmin'])
	})

	it('clear restores every slice and cleans the URL', async () => {
		window.history.replaceState(null, '', '/?view=detail&tab=pipeline&repo=alfred&q=zzz')
		const w = mountBoard()
		expect(shown(w)).toEqual([])
		await click(w, '[data-testid="filter-clear"]')
		expect(shown(w)).toEqual(['a-one', 'b-two', 'c-three', 'd-four', 'e-five'])
		expect(window.location.search).toBe('?view=detail&tab=pipeline')
	})

	it('keeps a chip from an old URL visible with count 0 so it can be cleared', () => {
		window.history.replaceState(null, '', '/?repo=gone')
		const w = mountBoard()
		expect(q(w, '[data-chip="gone"]').textContent.trim()).toBe('gone (0)')
	})

	it('reloads a repo name with a comma as one chip', async () => {
		const slices = [slice('a-one', 'building', 'tower,tools', 'opus'), slice('b-two', 'building', 'tower', 'opus')]
		const board = { dispatch: { ...BOARD.dispatch, slices } }
		await click(mountBoard(board), '[data-group="repo"] [data-chip="tower,tools"]')
		const w = mountBoard(board)
		expect(shown(w)).toEqual(['a-one'])
		const active = Array.from(w.$el.querySelectorAll('.is-active')).map((b) => b.getAttribute('data-chip'))
		expect(active).toEqual(['tower,tools'])
	})

	it('reloads every selection when more than 20 chips are on', async () => {
		const repos = Array.from({ length: 25 }, (_, i) => `repo-${String(i).padStart(2, '0')}`)
		const slices = repos.map((repo, i) => slice(`s-${i}`, 'building', repo, 'opus'))
		const board = { dispatch: { ...BOARD.dispatch, slices } }
		const first = mountBoard(board)
		for (const repo of repos) {
			await click(first, `[data-group="repo"] [data-chip="${repo}"]`)
		}
		const w = mountBoard(board)
		expect(w.$el.querySelectorAll('[data-group="repo"] .is-active')).toHaveLength(25)
		expect(shown(w)).toHaveLength(25)
	})

	it('shows "no reading", not 0, for a saved chip when no card has that field', async () => {
		window.history.replaceState(null, '', '/?lane=sonnet')
		const slices = BOARD.dispatch.slices.map(({ queue_pos: _, ...rest }) => rest)
		const w = mountBoard({ dispatch: { ...BOARD.dispatch, slices } })
		const group = q(w, '[data-group="lane"]')
		expect(group.textContent).toContain('no reading')
		expect(q(w, '[data-chip="sonnet"]').textContent.trim()).toBe('sonnet')
		await click(w, '[data-chip="sonnet"]')
		expect(shown(w)).toHaveLength(5)
		expect(window.location.search).toBe('')
		expect(group.textContent).toContain('no reading')
	})

	it.each([
		['lane', 'lane', 'sonnet', 'opus', (card) => ({ ...card, queue_pos: null })],
		['repo', 'repo', 'webmin', 'nc-tower', (card) => ({ ...card, repo: '' })],
	])('marks %s counts incomplete when only some cards have a reading', async (key, param, saved, known, strip) => {
		window.history.replaceState(null, '', `/?${param}=${saved}`)
		const slices = [
			slice('a-one', 'building', 'nc-tower', 'opus'),
			strip(slice('b-two', 'building', 'nc-tower', 'opus')),
		]
		const w = mountBoard({ dispatch: { ...BOARD.dispatch, slices } })
		const group = q(w, `[data-group="${key}"]`)
		const text = (value) => group.querySelector(`[data-chip="${value}"]`).textContent.trim()
		expect(text(saved)).toBe(`${saved} (0+)`)
		expect(text(known)).toBe(`${known} (1+)`)
		expect(group.textContent).toContain('1 with no reading')
		await click(w, `[data-chip="${saved}"]`)
		expect(shown(w)).toEqual(['a-one', 'b-two'])
		expect(window.location.search).toBe('')
		expect(text(known)).toBe(`${known} (1+)`)
	})

	it('shows no filters and "no reading" when the board has no snapshot', () => {
		const w = mountBoard({})
		expect(q(w, '[data-testid="dispatch-no-reading"]')).not.toBeNull()
		expect(q(w, '.nc-tower-dispatch-filters')).toBeNull()
	})
})
