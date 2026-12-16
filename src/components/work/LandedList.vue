<template>
	<section class="nc-tower-landed-list" aria-label="Landed">
		<h3>Landed</h3>
		<p v-if="rows === null" class="nc-tower-muted">no reading</p>
		<p v-else-if="!rows.length" class="nc-tower-muted">No landed rows in this reading.</p>
		<ul v-else>
			<li v-for="row in rows" :key="row.id || row.title">
				<strong>{{ row.title || row.id }}</strong>
				<span v-if="row.branch" class="nc-tower-muted">{{ row.branch }}</span>
				<span v-if="row.stageLabel" class="nc-tower-muted">{{ row.stageLabel }}</span>
			</li>
		</ul>
	</section>
</template>

<script>
export default {
	name: 'LandedList',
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

li > span::before {
	content: ' · ';
}
</style>
