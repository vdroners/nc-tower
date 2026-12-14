<template>
	<div class="nc-tower-chart" :style="{ height: `${height}px` }">
		<canvas ref="canvas" :aria-label="title" role="img" />
	</div>
</template>

<script>
import {
	Chart,
	LineController,
	BarController,
	LineElement,
	BarElement,
	PointElement,
	LinearScale,
	CategoryScale,
	TimeScale,
	Tooltip,
	Legend,
	Filler,
} from 'chart.js'
import 'chartjs-adapter-date-fns'

Chart.register(
	LineController, BarController, LineElement, BarElement, PointElement,
	LinearScale, CategoryScale, TimeScale, Tooltip, Legend, Filler,
)

/**
 * Shared chart wrapper, modelled on nc-wireguard's RateChart: chart.js is the
 * estate's charting library, and every instance should read its colours from
 * the Nextcloud theme rather than hardcoding them, so dark mode stays correct.
 */
export default {
	name: 'TowerChart',
	props: {
		type: {
			type: String,
			default: 'line',
		},
		/** chart.js datasets; colours are filled in from the theme if absent. */
		datasets: {
			type: Array,
			default: () => [],
		},
		labels: {
			type: Array,
			default: null,
		},
		height: {
			type: Number,
			default: 180,
		},
		title: {
			type: String,
			default: '',
		},
		yMax: {
			type: Number,
			default: null,
		},
		ySuffix: {
			type: String,
			default: '',
		},
		timeAxis: {
			type: Boolean,
			default: false,
		},
		showLegend: {
			type: Boolean,
			default: false,
		},
	},
	watch: {
		datasets: {
			deep: true,
			handler() {
				this.render()
			},
		},
	},
	mounted() {
		this.render()
		this.watchTheme()
	},
	beforeDestroy() {
		this.stopWatchingTheme()
		if (this.chart) {
			this.chart.destroy()
			this.chart = null
		}
	},
	methods: {
		themeColour(name, fallback) {
			const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim()
			return value || fallback
		},
		/**
		 * A dataset colour may arrive as a CSS custom property
		 * (`var(--color-warning)`), which chart.js cannot paint: the token is
		 * resolved against the document so the canvas gets a concrete value.
		 *
		 * @param {string|null|undefined} value supplied colour or var() token
		 * @param {string} fallback used when nothing was supplied
		 * @return {string} colour chart.js can paint
		 */
		canvasColour(value, fallback) {
			if (value == null || value === '') {
				return fallback
			}
			const raw = String(value).trim()
			const token = raw.match(/^var\((--[\w-]+)(?:,[^)]*)?\)$/)
			if (token) {
				return this.themeColour(token[1], fallback)
			}
			return raw
		},
		render() {
			const canvas = this.$refs.canvas
			if (!canvas) {
				return
			}
			if (this.chart) {
				this.chart.destroy()
				this.chart = null
			}
			const grid = this.themeColour('--color-border', '#ddd')
			const text = this.themeColour('--color-text-maxcontrast', '#767676')
			const primary = this.themeColour('--color-primary-element', '#0082c9')

			const datasets = this.datasets.map((set, index) => {
				// Defaults first, caller's set spread last: a colour the caller
				// picked (e.g. --color-error for a critical series) must win
				// over the theme primary, so the default only fills gaps.
				const merged = {
					borderColor: primary,
					backgroundColor: primary,
					borderWidth: 2,
					pointRadius: 0,
					tension: 0.25,
					fill: false,
					...set,
				}
				const supplied = set || {}
				// A series that names only a fill paints its own border in that
				// fill, so a warning series never ends up ringed in the brand
				// colour. A second series with no colour of its own would be
				// invisible against the first; nudge it rather than repeat the
				// primary.
				const border = this.canvasColour(
					supplied.borderColor != null && supplied.borderColor !== '' ? supplied.borderColor : supplied.backgroundColor,
					index > 0 ? text : primary,
				)
				return { ...merged, borderColor: border, backgroundColor: this.canvasColour(supplied.backgroundColor, border) }
			})

			this.chart = new Chart(canvas.getContext('2d'), {
				type: this.type,
				data: { labels: this.labels || undefined, datasets },
				options: {
					responsive: true,
					maintainAspectRatio: false,
					animation: false,
					interaction: { mode: 'index', intersect: false },
					plugins: {
						legend: { display: this.showLegend, labels: { color: text, boxWidth: 10 } },
						tooltip: {
							callbacks: {
								label: (item) => `${item.dataset.label || ''} ${item.formattedValue}${this.ySuffix}`.trim(),
							},
						},
					},
					scales: {
						x: {
							type: this.timeAxis ? 'time' : 'category',
							grid: { color: grid, display: false },
							ticks: { color: text, maxRotation: 0, autoSkipPadding: 24 },
							...(this.timeAxis ? { time: { tooltipFormat: 'PP p' } } : {}),
						},
						y: {
							beginAtZero: true,
							suggestedMax: this.yMax ?? undefined,
							grid: { color: grid },
							ticks: { color: text, callback: (value) => `${value}${this.ySuffix}` },
						},
					},
				},
			})
		},
		/**
		 * Theming swaps attributes on <html> while the colours live in CSS
		 * custom properties, so a painted chart keeps the palette it was born
		 * with until something re-reads them. Re-render on that change.
		 *
		 * @return {void}
		 */
		watchTheme() {
			if (typeof MutationObserver === 'undefined' || typeof document === 'undefined' || !document.documentElement) {
				return
			}
			this.themeObserver = new MutationObserver(() => this.render())
			this.themeObserver.observe(document.documentElement, {
				attributes: true,
				attributeFilter: ['data-theme', 'data-theme-dark', 'class'],
			})
		},
		/**
		 * @return {void}
		 */
		stopWatchingTheme() {
			if (this.themeObserver) {
				this.themeObserver.disconnect()
				this.themeObserver = null
			}
		},
	},
}
</script>

<style lang="scss" scoped>
.nc-tower-chart {
	position: relative;
	width: 100%;
}
</style>
