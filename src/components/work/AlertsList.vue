<template>
	<section class="nc-tower-alerts-list" aria-label="Alerts">
		<h3>Alerts</h3>
		<p v-if="rows === null" class="nc-tower-muted">no reading</p>
		<p v-else-if="!rows.length" class="nc-tower-muted">No alerts.</p>
		<ul v-else>
			<li v-for="row in rows" :key="row.id || row.alert" :data-severity="row.severity || null">
				<span>{{ row.alert || row.question }}</span>
				<span v-if="row.since" class="nc-tower-muted">{{ row.since }}</span>
			</li>
		</ul>
	</section>
</template>

<script>
export default {
	name: 'AlertsList',
	props: {
		rows: {
			type: Array,
			default: null,
		},
	},
}
</script>

<style lang="scss" scoped>
ul {
	margin: 0;
	padding-left: 20px;
}

li > span + span::before {
	content: ' · ';
}
</style>
