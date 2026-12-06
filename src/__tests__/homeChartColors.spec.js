import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Vue from 'vue'
import TowerChart from '../components/TowerChart.vue'

// A chart.js stand-in that records what the component asked it to draw. The
// wrapper calls Chart.register while its module is still being imported, which
// is before this file's body runs. vi.hoisted is the only block that runs
// early enough for that register call to find a function.
const { charts, instances, recorder } = vi.hoisted(() => {
	const charts = []
	const instances = []

	function recorder(canvas, config) {
		// The real Chart takes (canvas, config); only the config concerns us here.
		const instance = {
			config,
			destroyed: false,
			destroy() {
				this.destroyed = true
			},
		}
		charts.push(instance.config)
		instances.push(instance)
		return instance
	}
	recorder.register = () => {}
	return { charts, instances, recorder }
})

vi.mock('chart.js', () => ({
	Chart: recorder,
	LineController: {},
	BarController: {},
	LineElement: {},
	BarElement: {},
	PointElement: {},
	LinearScale: {},
	CategoryScale: {},
	TimeScale: {},
	Tooltip: {},
	Legend: {},
	Filler: {},
}))

// The adapter only patches the time scale; the recording Chart never touches it.
vi.mock('chartjs-adapter-date-fns', () => ({}))

const mounted = []

/** Light and dark palettes, as Nextcloud ships them. */
const THEMES = [
	{
		name: 'light',
		vars: {
			'--color-primary-element': '#0082c9',
			'--color-text-maxcontrast': '#6b6b6b',
			'--color-border': '#dbdbdb',
			'--color-warning': '#a66600',
			'--color-error': '#b4271f',
		},
	},
	{
		name: 'dark',
		vars: {
			'--color-primary-element': '#0090d4',
			'--color-text-maxcontrast': '#a0a0a0',
			'--color-border': '#3b3b3b',
			'--color-warning': '#fcdf70',
			'--color-error': '#ff7a7a',
		},
	},
]

/**
 * @param {string} name theme name
 * @param {object} vars custom properties for that theme
 * @return {void}
 */
function applyTheme(name, vars) {
	const root = document.documentElement
	for (const key of ['--color-primary-element', '--color-text-maxcontrast', '--color-border',
		'--color-warning', '--color-error']) {
		root.style.removeProperty(key)
	}
	Object.entries(vars).forEach(([key, value]) => root.style.setProperty(key, value))
	root.setAttribute('data-theme', name)
}

// The recording adapter cannot resolve styles, so let the real computed style of
// the document do it — the token value comes back exactly as jsdom stored it.
/**
 * @param {string} name custom property name
 * @return {string}
 */
function token(name) {
	return getComputedStyle(document.documentElement).getPropertyValue(name).trim()
}

/**
 * The two series Home hand the 24-hour chart: a warning and a critical
 * background, with no border colour.
 *
 * @return {Array<object>}
 */
function homeDatasets() {
	return [
		{ label: 'Warnings', data: [0, 2, 1], backgroundColor: 'var(--color-warning)' },
		{ label: 'Critical', data: [1, 0, 3], backgroundColor: 'var(--color-error)' },
	]
}

/**
 * @param {Array<object>} datasets
 * @param {object} [props]
 * @return {object}
 */
function mountChart(datasets, props = {}) {
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({
		render: (h) => h(TowerChart, {
			props: { type: 'bar', datasets, labels: ['00:00', '01:00'], ...props },
		}),
	}).$mount(el)
	mounted.push(vm)
	return vm
}

/**
 * @return {object} datasets of the last chart config the adapter saw
 */
function lastDatasets() {
	return charts[charts.length - 1].data.datasets
}

describe('TowerChart alert colours', () => {
	beforeEach(() => {
		charts.length = 0
		instances.length = 0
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

	for (const theme of THEMES) {
		it(`resolves the warning and critical fills from the ${theme.name} theme`, () => {
			applyTheme(theme.name, theme.vars)
			mountChart(homeDatasets())

			const [warning, critical] = lastDatasets()
			const warn = token('--color-warning')
			const crit = token('--color-error')
			// Distinct fills: one bar per severity, and they must read apart.
			expect(warning.backgroundColor).toBe(warn)
			expect(critical.backgroundColor).toBe(crit)
			expect(warning.backgroundColor).not.toBe(critical.backgroundColor)
		})

		it(`keeps a series border matching its own fill in the ${theme.name} theme`, () => {
			applyTheme(theme.name, theme.vars)
			mountChart(homeDatasets())

			const [warning, critical] = lastDatasets()
			// The old behaviour painted both border and fill from the second
			// series' generic text colour; each series must stay its own.
			expect(warning.borderColor).toBe(token('--color-warning'))
			expect(critical.borderColor).toBe(token('--color-error'))
			expect(warning.borderColor).not.toBe(token('--color-text-maxcontrast'))
		})
	}

	it('keeps an explicitly supplied border colour', () => {
		applyTheme(THEMES[0].name, THEMES[0].vars)
		mountChart([
			{ label: 'Custom', data: [1, 2], borderColor: '#123456', backgroundColor: 'var(--color-error)' },
		])
		expect(lastDatasets()[0].borderColor).toBe('#123456')
	})

	it('still nudges a colourless second series off the primary', () => {
		applyTheme(THEMES[0].name, THEMES[0].vars)
		mountChart([
			{ label: 'First', data: [1, 1] },
			{ label: 'Second', data: [2, 2] },
		])
		const [first, second] = lastDatasets()
		expect(first.borderColor).toBe(token('--color-primary-element'))
		expect(second.borderColor).toBe(token('--color-text-maxcontrast'))
	})

	it('re-renders with the new palette when the theme attribute changes', async () => {
		applyTheme(THEMES[0].name, THEMES[0].vars)
		mountChart(homeDatasets())
		const before = instances.length

		applyTheme(THEMES[1].name, THEMES[1].vars)
		// The browser delivers MutationObserver records as a microtask. happy-dom
		// delivers them on a timer, so nextTick alone returns before the redraw.
		await vi.waitFor(() => {
			if (instances.length <= before) {
				throw new Error('chart has not redrawn for the new theme')
			}
		})
		expect(lastDatasets()[0].backgroundColor).toBe(token('--color-warning'))
		expect(lastDatasets()[0].borderColor).toBe(token('--color-warning'))
	})

	it('leaves no token expression in the canvas configuration', () => {
		applyTheme(THEMES[0].name, THEMES[0].vars)
		mountChart(homeDatasets())
		const serialised = JSON.stringify(charts[charts.length - 1])
		expect(serialised).not.toContain('var(')
	})
})