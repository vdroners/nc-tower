<template>
	<section class="nc-tower-running" aria-label="Running now">
		<h2 class="nc-tower-running__heading">Running now</h2>
		<p v-if="!view.cards.length" class="nc-tower-running__empty nc-tower-muted">
			Idle.<template v-if="view.next"> Next: {{ view.next }}</template><template v-else> Nothing queued.</template>
		</p>
		<article v-for="card in view.cards"
			:key="card.id"
			class="nc-tower-running__card"
			:class="{ 'nc-tower-running__card--stalled': card.stalled }"
			:data-id="card.id">
			<div class="nc-tower-running__head">
				<h3 class="nc-tower-running__title" :title="card.fullTitle">{{ card.title }}</h3>
				<span v-if="card.model" class="nc-tower-chip nc-tower-running__model" :title="card.fullModel">{{ card.model }}</span>
				<span v-if="card.chip.label"
					class="nc-tower-chip nc-tower-running__lane"
					:data-lane="card.chip.kind">{{ card.chip.label }}</span>
			</div>
			<ol class="nc-tower-running__ribbon">
				<li v-for="step in card.steps"
					:key="step.label"
					class="nc-tower-running__step"
					:class="'nc-tower-running__step--' + step.state"
					:data-state="step.state"
					:aria-current="step.state === 'current' || step.state === 'stalled' ? 'step' : null">{{ step.label }}</li>
			</ol>
			<p class="nc-tower-running__meta nc-tower-muted">
				<span v-if="card.elapsed" class="nc-tower-running__elapsed">{{ card.elapsed }}</span>
				<span v-if="card.attemptText" class="nc-tower-running__attempt"> · {{ card.attemptText }}</span>
				<span v-if="card.reviewer" class="nc-tower-running__reviewer"> · {{ card.reviewer }}</span>
			</p>
			<p v-if="card.stalled" class="nc-tower-running__stall" role="status">{{ card.stallText }}</p>
		</article>
	</section>
</template>

<script>
import { runningNow } from '../../services/workRunning.js'

export default {
	name: 'RunningNow',
	props: {
		board: { type: Object, default: null },
	},
	computed: {
		view() {
			return runningNow(this.board)
		},
	},
}
</script>

<style scoped>
.nc-tower-running__card { padding: 12px 16px; margin-bottom: 8px; border: 1px solid var(--color-border); border-radius: var(--border-radius-large, 8px); }
.nc-tower-running__card--stalled { border-color: var(--color-warning); }
.nc-tower-running__head { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.nc-tower-running__title { margin: 0; flex: 1 1 12em; min-width: 0; font-size: 1em; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.nc-tower-running__ribbon { display: flex; gap: 4px; list-style: none; margin: 8px 0; padding: 0; }
.nc-tower-running__step { flex: 1; padding: 4px 8px; text-align: center; font-size: 0.85em; border-radius: 4px; background: var(--color-background-dark); color: var(--color-text-maxcontrast); }
.nc-tower-running__step--done { background: var(--color-success); color: var(--color-primary-element-text); }
.nc-tower-running__step--current { background: var(--color-primary-element); color: var(--color-primary-element-text); font-weight: 600; }
.nc-tower-running__step--stalled { background: var(--color-warning); color: var(--color-primary-element-text); font-weight: 600; }
.nc-tower-running__meta, .nc-tower-running__stall { margin: 0; font-variant-numeric: tabular-nums; }
.nc-tower-running__stall { color: var(--color-warning-text, var(--color-warning)); font-weight: 600; }
</style>
