<template>
	<div class="nc-tower-work-shell" :data-view="view">
		<header class="nc-tower-work-bar">
			<div class="nc-tower-work-bar__status">
				<slot name="status" />
			</div>
			<span class="nc-tower-work-updated"
				:class="'nc-tower-work-updated--' + updated.level"
				:data-level="updated.level"
				role="status">{{ updated.text }}</span>
			<button type="button"
				class="nc-tower-work-refresh"
				data-action="refresh"
				:disabled="busy"
				@click="$emit('refresh')">{{ busy ? 'Refreshing…' : 'Refresh' }}</button>
			<div class="nc-tower-work-switch" role="group" aria-label="View">
				<button v-for="option in options"
					:key="option.id"
					type="button"
					class="nc-tower-work-switch__btn"
					:class="{ 'nc-tower-work-switch__btn--on': view === option.id }"
					:data-view="option.id"
					:aria-pressed="view === option.id ? 'true' : 'false'"
					@click="setView(option.id)">{{ option.label }}</button>
			</div>
		</header>
		<nav v-if="view === 'detail' && tabs.length" class="nc-tower-work-tabs" aria-label="Detail tabs">
			<button v-for="item in tabs"
				:key="item.id"
				type="button"
				class="nc-tower-work-tabs__btn"
				:class="{ 'nc-tower-work-tabs__btn--on': tab === item.id }"
				:data-tab="item.id"
				@click="setView('detail', item.id)">{{ item.label }}</button>
		</nav>
		<slot :view="view" :tab="tab" :open-tab="openTab" />
	</div>
</template>

<script>
import { parseViewState, updatedInfo, viewSearch, VIEW_KEY } from '../../services/workFree.js'

/**
 * Work page shell (WP-U0): status bar, Simple/Detail switch, tab router
 * (`?view=&tab=`, mirrored in localStorage), "updated" ticker and the manual
 * refresh button. One mode only; no classic fallback. Content comes in
 * through the default slot so later slices replace the sections one by one.
 */
export default {
	name: 'WorkShell',
	props: {
		/** Epoch ms the board data was generated, or null. */
		updatedMs: {
			type: Number,
			default: null,
		},
		busy: {
			type: Boolean,
			default: false,
		},
		/** Detail tabs: [{ id, label }]. Empty until a slice adds one. */
		tabs: {
			type: Array,
			default: () => [],
		},
	},
	data() {
		let stored = null
		try {
			stored = window.localStorage.getItem(VIEW_KEY)
		} catch (error) {
			stored = null
		}
		const state = parseViewState(window.location.search, stored)
		return {
			view: state.view,
			tab: state.tab,
			now: Date.now(),
			options: [
				{ id: 'simple', label: 'Simple' },
				{ id: 'detail', label: 'Detail' },
			],
		}
	},
	computed: {
		updated() {
			return updatedInfo(this.updatedMs, this.now)
		},
	},
	created() {
		this.persist(false)
	},
	mounted() {
		this.tickTimer = setInterval(() => {
			this.now = Date.now()
		}, 1000)
		this.onPop = () => {
			const state = parseViewState(window.location.search, null)
			this.view = state.view
			this.tab = state.tab
		}
		window.addEventListener('popstate', this.onPop)
	},
	beforeDestroy() {
		clearInterval(this.tickTimer)
		window.removeEventListener('popstate', this.onPop)
	},
	methods: {
		setView(view, tab = '') {
			this.view = view
			this.tab = view === 'detail' ? tab : ''
			this.persist(true)
			this.$emit('view-change', { view: this.view, tab: this.tab })
		},
		openTab(tab) {
			this.setView('detail', tab)
		},
		/**
		 * @param {boolean} remember also store the choice in localStorage
		 */
		persist(remember) {
			if (remember) {
				try {
					window.localStorage.setItem(VIEW_KEY, this.view)
				} catch (error) {
					// Private mode keeps the choice for this page view only.
				}
			}
			try {
				const next = viewSearch(window.location.search, { view: this.view, tab: this.tab })
				if (next !== window.location.search) {
					window.history.replaceState(window.history.state, '', window.location.pathname + next + window.location.hash)
				}
			} catch (error) {
				// A sandboxed frame may refuse history writes.
			}
		},
	},
}
</script>

<style lang="scss" scoped>
@use '../../styles/work-tokens.scss' as t;

.nc-tower-work-bar {
	position: sticky;
	top: 0;
	z-index: 5;
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: t.$work-gap-small t.$work-gap;
	padding: t.$work-gap-small 0;
	margin-bottom: t.$work-gap;
	background: t.$work-surface;
	border-bottom: 1px solid t.$work-border;
}

.nc-tower-work-bar__status {
	flex: 1 1 auto;
}

.nc-tower-work-updated {
	color: t.$work-muted;

	&--warn {
		color: t.$work-warn;
		font-weight: bold;
	}

	&--crit {
		color: t.$work-crit;
		font-weight: bold;
	}
}

.nc-tower-work-switch {
	display: inline-flex;
}

.nc-tower-work-switch__btn--on,
.nc-tower-work-tabs__btn--on {
	background: t.$work-accent;
	color: t.$work-accent-text;
}

.nc-tower-work-tabs {
	display: flex;
	flex-wrap: wrap;
	gap: t.$work-gap-small;
	margin-bottom: t.$work-gap;
}
</style>
