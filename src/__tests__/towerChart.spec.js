/**
 * TowerChart colour handling (ALF-51 slice P2-TWR-CHART).
 *
 * The component fills dataset colours from the Nextcloud theme when a caller
 * does not set them. That default must not clobber a colour the caller set:
 * Home.vue's 24-hour alert chart passes `backgroundColor: 'var(--color-error)'`
 * for the critical series, and the default primary spread would overwrite it
 * with the primary colour, so a critical spike renders in the same colour as
 * a warning.
 *
 * These cases mount the real component with Vue's $mount, like the other
 * component specs in this directory, and read the colours off the chart.js
 * instance the component built on the mounted canvas. Searching the SFC
 * source is not a stand-in for that.
 *
 * chart.js needs a 2D context; happy-dom's canvas returns null from
 * getContext('2d'), so the context is stubbed and Chart is pointed at it via
 * a vi.mock that keeps the real registration calls.
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import Vue from 'vue'

vi.mock('chart.js', async () => {
	const actual = await vi.importActual('chart.js')
	class StubChart {
		constructor(ctx, config) {
			this.ctx = ctx
			this.config = config
			this.data = config.data
			this.options = config.options
			StubChart.instances.push(this)
		}

		destroy() {
			this.destroyed = true
		}
	}
	StubChart.instances = []
	StubChart.register = actual.Chart.register.bind(actual.Chart)
	return { ...actual, Chart: StubChart }
})

import { Chart } from 'chart.js'
import TowerChart from '../components/TowerChart.vue'

const mounted = []

const THEME = {
	'--color-primary-element': '#0082c9',
	'--color-text-maxcontrast': '#767676',
	'--color-warning': '#eca700',
	'--color-error': '#e9322d',
}

/**
 * Seed the Nextcloud theme variables on the document so the component's
 * var() resolution yields concrete colours.
 */
function seedTheme() {
	for (const [name, value] of Object.entries(THEME)) {
		document.documentElement.style.setProperty(name, value)
	}
}

/**
 * Mount TowerChart with the given props and return the chart.js instance it
 * built, so a test can assert on the datasets it was handed.
 *
 * @param {object} props
 * @return {object}
 */
function mountChart(props = {}) {
	Chart.instances.length = 0
	seedTheme()
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({
		render: (h) => h(TowerChart, { props: { height: 130, ...props } }),
	}).$mount(el)
	mounted.push(vm)
	expect(Chart.instances).toHaveLength(1)
	return Chart.instances[0]
}

afterEach(() => {
	while (mounted.length) {
		mounted.pop().$destroy()
	}
	document.body.innerHTML = ''
	// jsdom/happy-dom default styles: --color-primary-element resolves to the
	// component's own fallback when the theme variable is unset.
	document.documentElement.removeAttribute('style')
})

describe('TowerChart dataset colours', () => {
	it('keeps a critical series colour when the default primary spread is applied', () => {
		const chart = mountChart({
			type: 'bar',
			labels: ['00:00', '01:00'],
			showLegend: true,
			datasets: [
				{ label: 'Warnings', data: [1, 0], backgroundColor: 'var(--color-warning)' },
				{ label: 'Critical', data: [0, 2], backgroundColor: 'var(--color-error)' },
			],
		})
		const [warnings, critical] = chart.data.datasets
		expect(warnings.backgroundColor).toBe(THEME['--color-warning'])
		expect(critical.backgroundColor).toBe(THEME['--color-error'])
		// The critical series must not be repainted in the theme primary.
		expect(critical.backgroundColor).not.toBe(THEME['--color-primary-element'])
		expect(critical.borderColor).toBe(THEME['--color-error'])
	})

	it('fills an uncoloured first series with the theme primary', () => {
		const chart = mountChart({
			datasets: [{ label: 'GB used', data: [3, 5] }],
		})
		expect(chart.data.datasets[0].borderColor).toBe('#0082c9')
		expect(chart.data.datasets[0].backgroundColor).toBe('#0082c9')
	})

	it('nudges an uncoloured second series to the text colour, not the primary', () => {
		const chart = mountChart({
			datasets: [
				{ label: 'Memory %', data: [40, 42], fill: true },
				{ label: 'Swap %', data: [1, 2] },
			],
		})
		const [first, second] = chart.data.datasets
		expect(first.borderColor).toBe('#0082c9')
		expect(second.borderColor).toBe('#767676')
		expect(second.backgroundColor).toBe('#767676')
	})

	it('keeps a caller-set borderColor on a later series', () => {
		const chart = mountChart({
			datasets: [
				{ label: 'Warnings', data: [1, 0] },
				{ label: 'Critical', data: [0, 2], borderColor: 'var(--color-error)', backgroundColor: 'var(--color-error)' },
			],
		})
		expect(chart.data.datasets[1].borderColor).toBe(THEME['--color-error'])
		expect(chart.data.datasets[1].backgroundColor).toBe(THEME['--color-error'])
	})
})
