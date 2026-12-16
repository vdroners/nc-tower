<template>
	<article class="nc-tower-slice-card" :data-slice="card.id" :data-column="card.column">
		<h4 class="nc-tower-slice-card__title">{{ card.id }}</h4>
		<p class="nc-tower-slice-card__status"><span class="nc-tower-chip">{{ card.statusLabel }}</span></p>
		<p v-if="card.stepLabel" class="nc-tower-slice-card__step">{{ card.stepLabel }}</p>
		<p v-if="card.waitingText" class="nc-tower-slice-card__waiting">waiting: {{ card.waitingText }}</p>
		<p v-if="card.priority" class="nc-tower-slice-card__priority">priority: {{ card.priority }}</p>
		<p v-if="card.rescued" class="nc-tower-slice-card__rescued" data-rescued="true">{{ card.rescueText }}</p>
		<p v-if="card.landState" class="nc-tower-slice-card__land">land: {{ card.landState }}</p>
		<p v-if="card.queuePosText" class="nc-tower-slice-card__queue">queue: {{ card.queuePosText }}</p>
		<p v-if="card.branch" class="nc-tower-slice-card__branch">{{ card.branch }}</p>
	</article>
</template>

<script>
/**
 * One dispatch slice on the Pipeline board (TFS-16). Read-only: every
 * field is a text node, and no button is ever rendered.
 */
export default {
	name: 'SliceCard',
	props: {
		card: {
			type: Object,
			required: true,
		},
	},
}
</script>

<style lang="scss" scoped>
.nc-tower-slice-card {
	margin: 0 0 8px;
	padding: 8px;
	border: 1px solid var(--color-border);
	border-radius: var(--border-radius-large, var(--border-radius, 4px));
	background: var(--color-main-background);
	overflow-wrap: anywhere;
}

.nc-tower-slice-card__title {
	margin: 0 0 4px;
	font-size: 0.95em;
	overflow-wrap: anywhere;
}

.nc-tower-slice-card p {
	margin: 2px 0;
}

.nc-tower-slice-card__rescued {
	font-weight: bold;
}

.nc-tower-slice-card__branch {
	color: var(--color-text-maxcontrast);
	font-size: 0.85em;
}
</style>
