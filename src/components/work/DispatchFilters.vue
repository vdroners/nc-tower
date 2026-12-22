<template>
	<form class="nc-tower-dispatch-filters" aria-label="Pipeline filters" @submit.prevent>
		<label class="nc-tower-dispatch-filters__search">
			<span class="nc-tower-muted">Search id or branch</span>
			<input type="search"
				class="nc-tower-dispatch-filters__q"
				data-testid="filter-q"
				:value="filters.q"
				maxlength="80"
				@input="onSearch($event.target.value)">
		</label>
		<div v-for="group in groups"
			:key="group.key"
			class="nc-tower-dispatch-filters__group"
			role="group"
			:aria-label="group.label"
			:data-group="group.key">
			<span class="nc-tower-dispatch-filters__label">{{ group.label }}</span>
			<button v-for="option in group.options"
				:key="option.value"
				type="button"
				class="nc-tower-dispatch-filters__chip"
				:class="{ 'is-active': option.active }"
				:data-chip="option.value"
				:aria-pressed="option.active ? 'true' : 'false'"
				@click="$emit('toggle', group.key, option.value)">{{ chipText(group, option) }}</button>
			<span v-if="group.noReading || !group.options.length" class="nc-tower-muted">no reading</span>
			<span v-else-if="group.missing" class="nc-tower-muted">{{ group.missing }} with no reading</span>
		</div>
		<button v-if="active"
			type="button"
			class="nc-tower-dispatch-filters__clear"
			data-testid="filter-clear"
			@click="$emit('clear')">Clear filters</button>
	</form>
</template>

<script>
import { hasFilters } from '../../services/dispatchFilters.js'

/**
 * Filter chips for the Pipeline board (TFS-17). Controlled: it shows
 * `groups` and `filters` and emits `toggle(key, value)`, `search(text)`
 * and `clear`. The chips are view toggles only, not job actions. All
 * text is rendered as text nodes.
 */
export default {
	name: 'DispatchFilters',
	props: {
		groups: {
			type: Array,
			required: true,
		},
		filters: {
			type: Object,
			required: true,
		},
	},
	computed: {
		active() {
			return hasFilters(this.filters)
		},
	},
	methods: {
		chipText(group, option) {
			if (option.count === null) {
				return option.label
			}
			// "+" marks a lower bound: some cards have no reading for this group.
			return `${option.label} (${option.count}${group.missing ? '+' : ''})`
		},
		onSearch(value) {
			this.$emit('search', value)
		},
	},
}
</script>

<style lang="scss" scoped>
.nc-tower-dispatch-filters {
	display: flex;
	flex-wrap: wrap;
	gap: 8px 16px;
	align-items: center;
	margin: 0 0 12px;
}

.nc-tower-dispatch-filters__group {
	display: flex;
	flex-wrap: wrap;
	gap: 4px;
	align-items: center;
}

.nc-tower-dispatch-filters__label {
	font-weight: bold;
	margin-right: 4px;
}

.nc-tower-dispatch-filters__chip {
	padding: 1px 10px;
	min-height: 28px;
	border-radius: 14px;
	border: 1px solid var(--color-border);
	background: var(--color-main-background);
}

.nc-tower-dispatch-filters__chip.is-active {
	background: var(--color-primary-element);
	color: var(--color-primary-element-text);
	border-color: var(--color-primary-element);
	font-weight: bold;
}
</style>
