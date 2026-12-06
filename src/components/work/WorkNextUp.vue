<template>
	<section class="nc-tower-work-next" aria-labelledby="nc-tower-work-next-title">
		<h2 id="nc-tower-work-next-title" class="nc-tower-work-next__heading">Next up</h2>
		<p v-if="!model.reported" class="nc-tower-muted">Not reported yet</p>
		<p v-else-if="!model.rows.length" class="nc-tower-muted">Nothing waiting.</p>
		<ol v-else class="nc-tower-work-next__list">
			<li v-for="row in model.rows" :key="row.source + '-' + row.id" class="nc-tower-work-next__row" :data-source="row.source">
				<span class="nc-tower-work-next__name">{{ row.title }}</span>
				<span class="nc-tower-muted">{{ row.source }}</span>
				<p class="nc-tower-work-next__why">why waiting: {{ row.why }}</p>
			</li>
		</ol>
		<button v-if="model.more > 0"
			type="button"
			class="nc-tower-work-more"
			@click="$emit('open-queue')">+{{ model.more }} more</button>
	</section>
</template>

<script>
export default {
	name: 'WorkNextUp',
	props: {
		model: {
			type: Object,
			required: true,
		},
	},
}
</script>

<style lang="scss" scoped>
.nc-tower-work-next {
	margin: 0 0 16px;
	padding: 16px;
	border: 1px solid var(--color-border);
	border-radius: var(--border-radius-large, var(--border-radius, 4px));
}

.nc-tower-work-next__heading {
	margin: 0 0 8px;
	font-size: 1.05em;
}

.nc-tower-work-next__list {
	margin: 0;
	padding-inline-start: 1.2em;
}

.nc-tower-work-next__row {
	margin: 8px 0;
}

.nc-tower-work-next__name {
	margin-inline-end: 8px;
}

.nc-tower-work-next__why {
	margin: 2px 0 0;
	overflow-wrap: anywhere;
}

.nc-tower-work-more {
	min-height: 44px;
	min-width: 44px;
	margin-top: 8px;
	padding: 8px 12px;
	border: 1px solid var(--color-border);
	border-radius: var(--border-radius, 4px);
	background: var(--color-background-hover);
	color: var(--color-main-text);
	font: inherit;
	cursor: pointer;
}
</style>
