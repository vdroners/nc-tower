<template>
	<Section v-if="model.show"
		id="work-held-merge"
		title="Ready to merge (held)"
		:summary="model.summary"
		:severity="model.severity"
		:default-open="model.defaultOpen"
		@refresh="$emit('refresh')">
		<p v-if="model.asOf" class="nc-tower-muted nc-tower-work-held-as-of" data-held-as-of>as of {{ model.asOf }}</p>
		<div class="nc-tower-work-held-batches" data-held-batches>
			<article v-for="batch in model.batches"
				:key="batch.id"
				class="nc-tower-work-held-batch"
				:data-held-batch="batch.id">
				<header class="nc-tower-work-held-batch__head">
					<h4 class="nc-tower-work-held-batch__title">{{ batch.label }}</h4>
					<span v-if="batch.progressText" class="nc-tower-chip" data-held-progress>{{ batch.progressText }}</span>
					<span v-if="batch.ready" class="nc-tower-chip" data-held-ready>ready</span>
				</header>
				<p v-if="batch.repos.length" class="nc-tower-muted nc-tower-work-held-batch__repos">
					<span v-for="repo in batch.repos" :key="repo" data-held-repo>{{ repo }}</span>
				</p>
				<ul class="nc-tower-work-free-list">
					<li v-for="job in batch.jobs" :key="job.id" data-held-job>
						<span class="nc-tower-work-held-job__id">{{ job.id }}</span>
						<span class="nc-tower-chip"
							:class="job.pass ? '' : 'nc-tower-chip--warn'"
							:data-gate-verdict="job.gateVerdict">{{ job.gateVerdict }}</span>
						<span v-if="job.repo" class="nc-tower-muted">{{ job.repo }}</span>
						<span v-if="job.branch" class="nc-tower-muted">{{ job.branch }}</span>
					</li>
				</ul>
			</article>
		</div>
		<div v-if="model.ungrouped.length" class="nc-tower-work-held-ungrouped" data-held-ungrouped>
			<h4 class="nc-tower-work-detail__title">Ungrouped</h4>
			<ul class="nc-tower-work-free-list">
				<li v-for="job in model.ungrouped" :key="job.id" data-held-ungrouped-job>
					{{ job.id }}
					<span class="nc-tower-chip"
						:class="job.pass ? '' : 'nc-tower-chip--warn'"
						:data-gate-verdict="job.gateVerdict">{{ job.gateVerdict }}</span>
				</li>
			</ul>
		</div>
	</Section>
</template>

<script>
import Section from '../Section.vue'

export default {
	name: 'HeldMergeBatches',
	components: { Section },
	props: {
		model: {
			type: Object,
			required: true,
		},
	},
}
</script>