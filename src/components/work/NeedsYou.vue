<template>
	<section v-if="rows.length" class="nc-tower-work-needs-you" :class="{ 'nc-tower-work-needs-you--phone': phone }" aria-label="Needs you" data-needs-you>
		<h2 class="nc-tower-work-needs-you__title">Needs you</h2>
		<ul class="nc-tower-work-needs-you__list">
			<li v-for="row in rows"
				:key="row.key"
				class="nc-tower-work-needs-you__row"
				:data-kind="row.kind"
				:data-severity="row.severity">
				<span class="nc-tower-chip" :class="row.severity === 'crit' ? 'nc-tower-chip--crit' : 'nc-tower-chip--warn'">{{ row.label }}</span>
				<span class="nc-tower-work-needs-you__cause">{{ row.cause }}</span>
				<span v-if="age(row)" class="nc-tower-muted">{{ age(row) }}</span>
				<button v-if="row.action === 'answer'"
					type="button"
					data-verb="answer_needs_sarge"
					:disabled="pending('answer:' + row.ask.id)"
					@click="$emit('answer', row.ask)">Answer</button>
				<button v-else
					type="button"
					class="nc-tower-work-needs-you__detail"
					@click="$emit('open-detail', row)">Open detail</button>
				<p v-for="line in outcomes(row)" :key="line.scopeId" class="nc-tower-work-outcome">{{ line.text }}</p>
			</li>
		</ul>
	</section>
</template>

<script>
import { ageText } from '../../services/workNeeds.js'

export default {
	name: 'NeedsYou',
	props: {
		rows: { type: Array, required: true },
		phone: { type: Boolean, default: false },
		isPending: { type: Function, default: () => false },
		outcomesFor: { type: Function, default: () => [] },
	},
	methods: {
		outcomes(row) {
			return row.action === 'answer' ? this.outcomesFor(row.ask.id, 'ask') : []
		},
		pending(scope) {
			return this.isPending(scope)
		},
		age(row) {
			return row.ageS != null ? ageText(row.ageS) + ' ago' : (row.sinceText || '')
		},
	},
}
</script>

<style lang="scss" scoped>
.nc-tower-work-needs-you {
	margin: 8px 0;
	padding: 8px 12px;
	border: 1px solid var(--color-border);
	border-radius: var(--border-radius-large, 12px);

	&__title { margin: 0 0 6px; font-size: 1.05em; }
	&__list { margin: 0; padding: 0; list-style: none; }

	&__row {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 8px;
		padding: 4px 0;
	}

	&__cause { flex: 1 1 14em; overflow-wrap: anywhere; }

	&--phone &__row { flex-direction: column; align-items: flex-start; }
}
</style>
