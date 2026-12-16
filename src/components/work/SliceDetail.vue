<template>
	<aside class="nc-tower-slice-detail" aria-label="Slice detail">
		<h2>{{ model.id }}</h2>
		<p class="nc-tower-slice-detail__snapshot" :data-stale="model.stale ? 'true' : 'false'">
			<template v-if="model.stale">snapshot stale — {{ model.ageText }}</template><template v-else>snapshot {{ model.ageText }}</template>
		</p>
		<section aria-labelledby="slice-steps">
			<h3 id="slice-steps">Steps</h3>
			<p v-if="!model.stepsReading">no reading</p>
			<p v-else-if="!model.steps.length">no steps</p>
			<ol v-else class="nc-tower-slice-detail__steps">
				<li v-for="step in model.steps" :key="step.key"
					:data-current="step.current ? 'true' : 'false'"
					:data-failed="step.failed ? 'true' : 'false'">
					<span>{{ step.name }}</span>
					<span> — {{ step.roundLabel }}</span>
					<strong v-if="step.stateLabel"> — {{ step.stateLabel }}</strong>
				</li>
			</ol>
			<p v-if="model.failedRounds.length" class="nc-tower-slice-detail__failed-rounds" data-failed-rounds="true"><strong>{{ model.failedRoundsLabel }}</strong></p>
		</section>
		<section aria-labelledby="slice-chain">
			<h3 id="slice-chain">Chain</h3>
			<h4>Upstream</h4>
			<p v-if="!model.upstream.reading">no reading</p>
			<p v-else-if="model.upstream.empty">none</p>
			<ul v-else class="nc-tower-slice-detail__upstream">
				<li v-for="name in model.upstream.names" :key="name">{{ name }}</li>
			</ul>
			<h4>Downstream</h4>
			<p v-if="!model.downstream.reading">no reading</p>
			<p v-else-if="model.downstream.empty">none</p>
			<ul v-else class="nc-tower-slice-detail__downstream">
				<li v-for="name in model.downstream.names" :key="name">{{ name }}</li>
			</ul>
		</section>
		<section aria-labelledby="slice-checklist">
			<h3 id="slice-checklist">Land checklist</h3>
			<dl class="nc-tower-slice-detail__checklist">
				<div v-for="item in model.checklist" :key="item.id" :data-check="item.id">
					<dt>{{ item.label }}</dt>
					<dd>{{ item.value }}</dd>
				</div>
			</dl>
		</section>
	</aside>
</template>

<script>
import { dispatchDetail } from '../../services/dispatchDetail.js'

/** A read-only side panel. Every job-provided value is a Vue text node. */
export default {
	name: 'SliceDetail',
	props: {
		slice: {
			type: Object,
			default: null,
		},
		/** Snapshot read_at (board.dispatch.read_at). */
		readAt: {
			type: [String, Number],
			default: null,
		},
		/** Injectable clock (epoch ms). */
		nowMs: {
			type: Number,
			default: null,
		},
	},
	computed: {
		model() {
			return dispatchDetail(this.slice, this.readAt, this.nowMs)
		},
	},
}
</script>

<style lang="scss" scoped>
.nc-tower-slice-detail {
	padding: 16px;
	border: 1px solid var(--color-border);
	border-radius: var(--border-radius-large, var(--border-radius, 4px));
	overflow-wrap: anywhere;

	h2, h3 { margin: 0 0 8px; }
	h4 { margin: 8px 0 4px; }
	section + section { margin-top: 16px; }
	p { color: var(--color-text-maxcontrast); }
}

.nc-tower-slice-detail__steps li {
	margin: 4px 0;
	padding: 4px;
	&[data-current='true'] { font-weight: bold; }
	&[data-failed='true'] strong { color: var(--color-error); }
}

.nc-tower-slice-detail__checklist div {
	display: flex;
	gap: 12px;
	margin: 6px 0;
	dt { font-weight: bold; }
	dd { margin: 0; }
}
</style>
