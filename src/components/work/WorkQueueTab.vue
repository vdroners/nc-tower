<template>
	<section class="nc-tower-work-queue-tab" data-tab-panel="queue" aria-label="Queue">
		<h2 class="nc-tower-work-queue-tab__heading">Queue</h2>
		<p v-if="!model.reported" class="nc-tower-muted">Not reported yet</p>
		<template v-else>
			<h3>ftq</h3>
			<p v-if="!model.ftqReported" class="nc-tower-muted">Not reported yet</p>
			<ul v-else-if="model.counts.length" class="nc-tower-work-queue-tab__counts">
				<li v-for="row in model.counts" :key="row.state" :data-state="row.state">{{ row.state }} {{ row.count }}</li>
			</ul>
			<p v-else class="nc-tower-muted">No ftq counts</p>

			<h3>jobadvance</h3>
			<p v-if="!model.pipelineReported" class="nc-tower-muted">Not reported yet</p>
			<template v-else>
				<ul v-if="model.jobs.length">
					<li v-for="row in model.jobs" :key="row.id">{{ row.title }} — why waiting: {{ row.why }}</li>
				</ul>
				<p v-else class="nc-tower-muted">Nothing waiting.</p>

				<h3>Chains in flight</h3>
				<ul v-if="model.chains.length">
					<li v-for="row in model.chains" :key="row.id">{{ row.line }}</li>
				</ul>
				<p v-else class="nc-tower-muted">No chains in flight.</p>
			</template>

			<h3>Held</h3>
			<ul v-if="model.held.length">
				<li v-for="row in model.held" :key="'held-' + row.id">{{ row.title }} — why waiting: {{ row.why }}</li>
			</ul>
			<p v-else class="nc-tower-muted">No held items in the reported rows.</p>
		</template>
	</section>
</template>

<script>
export default {
	name: 'WorkQueueTab',
	props: {
		model: {
			type: Object,
			required: true,
		},
	},
}
</script>

<style lang="scss" scoped>
.nc-tower-work-queue-tab {
	margin: 0 0 16px;
	padding: 16px;
	border: 1px solid var(--color-border);
	border-radius: var(--border-radius-large, var(--border-radius, 4px));
}

.nc-tower-work-queue-tab__heading {
	margin: 0 0 8px;
	font-size: 1.05em;
}

.nc-tower-work-queue-tab h3 {
	margin: 12px 0 4px;
	font-size: 0.95em;
}

.nc-tower-work-queue-tab ul {
	margin: 0;
	padding-inline-start: 1.2em;
}

.nc-tower-work-queue-tab li {
	margin: 4px 0;
	overflow-wrap: anywhere;
}
</style>
