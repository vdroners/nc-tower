<template>
	<div class="nc-tower-view">
		<StatusBanner :level="bannerLevel"
			:count="attentionPartition.visible.length"
			:facts="facts"
			:updated="updatedAt"
			:busy="refreshingAll"
			@refresh="refreshAll" />

		<NcNoteCard v-if="sidecarDown" type="error">
			The NC Tower sidecar is not answering, so the host and Docker sections below are
			empty. Check the <code>nc_tower_sidecar</code> container and its token.
		</NcNoteCard>

		<AttentionList :items="verdict.items" />

		<Section v-if="opsJobs.length || opsJobsError"
			id="ops.jobs"
			title="Recent Ops jobs"
			:error="opsJobsError"
			default-open
			@refresh="refresh('opsJobs')">
			<DataTable :columns="opsJobColumns" :rows="opsJobs" row-key="id" empty-text="No recent Ops jobs">
				<template #cell-target="{ row }">{{ row.target || row.kind }}</template>
				<template #cell-started="{ row }">
					<span :title="fmt.timeUtc(row.started)">{{ fmt.time(row.started) }}</span>
				</template>
				<template #cell-status="{ row }">{{ opsJobStatus(row) }}</template>
				<template #cell-actions="{ row }">
					<NcButton type="tertiary" @click="openOpsJobOutput(row)">Output</NcButton>
				</template>
			</DataTable>
		</Section>

		<!-- Jump bar: the sections form a long scroll; these anchors resolve now
		     that Section carries an id, and each dot shows where to look. -->
		<nav class="nc-tower-jump" aria-label="Ops sections">
			<a v-for="s in sectionNav" :key="s.id" class="nc-tower-jump__link" :href="`#${s.id}`">
				<SeverityDot :level="s.severity" />{{ s.label }}
			</a>
		</nav>

		<Section id="ops.containers"
			title="Containers"
			:summary="containerSummary"
			:severity="sev.containers"
			:loading="loading.containers"
			:error="errors.containers"
			default-open
			@refresh="refresh('containers')">
			<div class="nc-tower-chips">
				<button v-for="chip in containerStateChips"
					:key="chip.id"
					type="button"
					class="nc-tower-chip nc-tower-chip--clickable"
					:class="{ 'nc-tower-chip--active': containerStateFilter === chip.id }"
					@click="setContainerStateFilter(chip.id)">
					{{ chip.label }} ({{ chip.count }})
				</button>
			</div>
			<div class="nc-tower-toolbar">
				<NcTextField :value.sync="containerFilter"
					label="Filter containers"
					placeholder="Filter name, project, image, status…"
					trailing-button-icon="close"
					:show-trailing-button="containerFilter !== ''"
					@trailing-button-click="containerFilter = ''" />
			</div>
			<p class="nc-tower-muted">
				Docker disk usage is summarised in the
				<a href="#ops.engine">Docker engine</a> section below.
			</p>
			<div v-for="group in containerGroups"
				:key="group.project"
				class="nc-tower-container-group">
				<div class="nc-tower-container-group__head">
					<button type="button"
						class="nc-tower-container-group__toggle"
						:aria-expanded="isProjectCollapsed(group.project) ? 'false' : 'true'"
						:aria-label="`${isProjectCollapsed(group.project) ? 'Expand' : 'Collapse'} ${group.project}`"
						@click="toggleProjectCollapse(group.project)"
						@keydown="onProjectHeaderKey($event, group.project)">
						<NcTowerIcon :name="isProjectCollapsed(group.project) ? 'chevron-right' : 'chevron-down'" :size="16" />
						<strong>{{ group.project }}</strong>
						<span class="nc-tower-muted">{{ group.running }}/{{ group.total }} running</span>
						<span v-if="group.unhealthy" class="nc-tower-bad">{{ group.unhealthy }} unhealthy</span>
					</button>
					<div v-if="group.stack" class="nc-tower-container-group__stack" @click.stop>
						<NcActions :aria-label="`Stack actions for ${group.project}`">
							<NcActionButton @click="askStack('up', group.stack)">
								<template #icon><NcTowerIcon name="arrow-up" :size="18" /></template>
								Up
							</NcActionButton>
							<NcActionButton @click="askStack('restart', group.stack)">
								<template #icon><NcTowerIcon name="refresh" :size="18" /></template>
								Restart
							</NcActionButton>
							<NcActionButton @click="askStack('pull', group.stack)">
								<template #icon><NcTowerIcon name="download" :size="18" /></template>
								Pull
							</NcActionButton>
							<NcActionButton @click="askStack('rebuild', group.stack)">
								<template #icon><NcTowerIcon name="hammer" :size="18" /></template>
								Rebuild
							</NcActionButton>
							<NcActionButton @click="askStack('down', group.stack)">
								<template #icon><NcTowerIcon name="arrow-down" :size="18" /></template>
								Down
							</NcActionButton>
						</NcActions>
					</div>
				</div>
				<div v-show="!isProjectCollapsed(group.project)" class="nc-tower-container-group__body">
					<DataTable :columns="containerColumns"
						:rows="group.rows"
						row-key="name"
						default-sort="name"
						empty-text="No containers">
						<template #cell-health="{ row }">
							<SeverityDot :level="containerHealthLevel(row)" />
						</template>
						<template #cell-status="{ row }">
							<span class="nc-tower-state" :class="`nc-tower-state--${row.status}`">{{ row.status }}</span>
						</template>
						<template #cell-cpu="{ row }">
							<UsageBar v-if="row.cpu_pct != null" :percent="row.cpu_pct" :warn="80" :crit="95" />
							<span v-else>{{ row.cpu || '—' }}</span>
						</template>
						<template #cell-trend="{ row }">
							<Sparkline :samples="trends[row.name] || []" :label="`${row.name} CPU`" :max="100" />
						</template>
						<template #cell-ports="{ row }">
							<span v-if="!parsePortLinks(row.ports).length" class="nc-tower-muted">—</span>
							<span v-else class="nc-tower-ports">
								<span v-for="(link, idx) in parsePortLinks(row.ports)" :key="`${row.name}-${idx}`">
									<span v-if="idx > 0">, </span>
									<a v-if="link.href"
										:href="link.href"
										target="_blank"
										rel="noopener noreferrer">{{ link.text }}</a>
									<template v-else>{{ link.text }}</template>
								</span>
							</span>
						</template>
						<template #cell-actions="{ row }">
							<div class="nc-tower-actions-cell">
								<span v-if="!row.mutable && !row.loggable" class="nc-tower-muted" :title="lockedHint">locked</span>
								<template v-else>
									<NcButton v-if="row.loggable || row.mutable"
										type="tertiary"
										:aria-label="`Logs for ${row.name}`"
										@click="openLogs(row.name)">
										<template #icon><NcTowerIcon name="file-text" :size="18" /></template>
									</NcButton>
									<NcButton v-if="row.mutable && row.status === 'running'"
										type="tertiary"
										:aria-label="`Restart ${row.name}`"
										@click="ask('restart', row.name)">
										<template #icon><NcTowerIcon name="refresh" :size="18" /></template>
									</NcButton>
									<NcButton v-if="row.mutable && row.status === 'running'"
										type="tertiary"
										:aria-label="`Stop ${row.name}`"
										@click="ask('stop', row.name)">
										<template #icon><NcTowerIcon name="stop" :size="18" /></template>
									</NcButton>
									<NcButton v-if="row.mutable && row.status !== 'running'"
										type="tertiary"
										:aria-label="`Start ${row.name}`"
										@click="ask('start', row.name)">
										<template #icon><NcTowerIcon name="play" :size="18" /></template>
									</NcButton>
									<NcActions :aria-label="`More actions for ${row.name}`">
										<NcActionButton v-if="row.loggable || row.mutable" @click="openInspect(row.name)">
											<template #icon><NcTowerIcon name="search" :size="18" /></template>
											Inspect
										</NcActionButton>
										<NcActionButton v-if="row.mutable" @click="ask('kill', row.name)">
											<template #icon><NcTowerIcon name="x" :size="18" /></template>
											Kill
										</NcActionButton>
										<NcActionButton v-if="row.mutable" @click="openRecreate(row.name)">
											<template #icon><NcTowerIcon name="rotate" :size="18" /></template>
											Recreate…
										</NcActionButton>
										<NcActionButton v-if="row.mutable" @click="openRename(row.name)">
											<template #icon><NcTowerIcon name="edit" :size="18" /></template>
											Rename…
										</NcActionButton>
										<NcActionButton v-if="row.loggable || row.mutable" @click="toggleStats(row.name)">
											<template #icon><NcTowerIcon name="activity" :size="18" /></template>
											{{ statsOpen[row.name] ? 'Hide stats' : 'Stats' }}
										</NcActionButton>
										<NcActionButton v-if="row.mutable" @click="openExec(row.name)">
											<template #icon><NcTowerIcon name="terminal" :size="18" /></template>
											Exec
										</NcActionButton>
									</NcActions>
								</template>
							</div>
						</template>
					</DataTable>
				</div>
			</div>
			<p v-if="!containerGroups.length" class="nc-tower-muted">No containers match the current filter.</p>
			<div v-for="(blob, name) in statsOpen" :key="`stats-${name}`" class="nc-tower-stats-panel">
				<strong>{{ name }}</strong>
				<template v-if="typeof blob === 'object' && blob !== null && !blob.error">
					<div class="nc-tower-stats-bars">
						<div v-if="blob.cpu != null" class="nc-tower-stats-bar">
							<span class="nc-tower-muted">CPU</span>
							<UsageBar :percent="blob.cpu" :warn="80" :crit="95" />
						</div>
						<div v-if="blob.mem != null" class="nc-tower-stats-bar">
							<span class="nc-tower-muted">Memory</span>
							<UsageBar :percent="blob.mem" :warn="85" :crit="95" />
						</div>
						<p v-if="blob.memUsage" class="nc-tower-muted">Mem usage: {{ blob.memUsage }}</p>
						<p v-if="blob.net" class="nc-tower-muted">Net I/O: {{ blob.net }}</p>
						<p v-if="blob.block" class="nc-tower-muted">Block I/O: {{ blob.block }}</p>
					</div>
					<details class="nc-tower-stats-raw">
						<summary>Raw JSON</summary>
						<pre class="nc-tower-pre">{{ JSON.stringify(blob.raw, null, 2) }}</pre>
					</details>
				</template>
				<pre v-else class="nc-tower-pre">{{ typeof blob === 'string' ? blob : JSON.stringify(blob, null, 2) }}</pre>
			</div>
			<p class="nc-tower-muted">{{ lockedCount }} container(s) outside the sidecar allowlist. {{ lockedHint }}</p>
		</Section>

		<Section id="ops.stacks"
			default-open
			title="Stacks"
			:summary="`${stackRows.length} compose file(s) pinned`"
			:loading="loading.stacks"
			:error="errors.stacks"
			@refresh="refresh('stacks')">
			<DataTable :columns="stackColumns" :rows="stackRows" row-key="file" empty-text="No compose files">
				<template #cell-services="{ row }">{{ (row.services || []).join(', ') || '—' }}</template>
				<template #cell-running_hint="{ row }">{{ row.running_hint ? 'running' : '—' }}</template>
				<template #cell-actions="{ row }">
					<div class="nc-tower-actions-cell">
						<NcButton v-if="row.preview" type="tertiary" @click="showPreview(row)">Preview</NcButton>
						<NcActions v-if="row.file" :aria-label="`Actions for ${row.file}`">
							<NcActionButton @click="askStack('up', row)">
									<template #icon><NcTowerIcon name="arrow-up" :size="18" /></template>
									Up
								</NcActionButton>
							<NcActionButton @click="askStack('restart', row)">
									<template #icon><NcTowerIcon name="refresh" :size="18" /></template>
									Restart
								</NcActionButton>
							<NcActionButton @click="askStack('pull', row)">
									<template #icon><NcTowerIcon name="download" :size="18" /></template>
									Pull
								</NcActionButton>
							<NcActionButton @click="askStack('rebuild', row)">
									<template #icon><NcTowerIcon name="hammer" :size="18" /></template>
									Rebuild
								</NcActionButton>
							<NcActionButton @click="askStack('down', row)">
									<template #icon><NcTowerIcon name="arrow-down" :size="18" /></template>
									Down
								</NcActionButton>
						</NcActions>
					</div>
				</template>
			</DataTable>
		</Section>

		<Section id="ops.host"
			default-open
			title="Host and storage"
			:summary="hostSummary"
			:severity="sev.host"
			:loading="loading.host"
			:error="errors.host"
			@refresh="refresh('host')">
			<div class="nc-tower-chips">
				<span class="nc-tower-chip">CPU {{ host.cpu_pct != null ? `${host.cpu_pct}%` : '—' }}</span>
				<span class="nc-tower-chip">load {{ (host.loadavg || []).join(' / ') || '—' }}</span>
				<span class="nc-tower-chip">mem {{ fmt.meminfo(host.mem_available) }} free</span>
				<span class="nc-tower-chip">swap {{ fmt.meminfo(host.swap_free) }} free</span>
				<span class="nc-tower-chip">pkg {{ host.package_temp_c != null ? `${host.package_temp_c}°C` : '—' }}</span>
				<span class="nc-tower-chip">up {{ fmt.duration(host.uptime_s) }}</span>
			</div>
			<div class="nc-tower-meterrow">
				<span class="nc-tower-meterrow__label">Memory</span>
				<UsageBar v-if="memPct != null" :percent="memPct" />
				<span v-else class="nc-tower-muted">—</span>
				<span class="nc-tower-meterrow__label">Swap</span>
				<UsageBar v-if="swapPct != null" :percent="swapPct" :warn="25" :crit="60" />
				<span v-else class="nc-tower-muted">—</span>
			</div>
			<DataTable :columns="diskColumns" :rows="host.disks || []" row-key="path" empty-text="No disks">
				<template #cell-used_pct="{ row }">
					<UsageBar v-if="!row.error" :percent="row.used_pct" />
					<span v-else class="nc-tower-bad">{{ row.error }}</span>
				</template>
				<template #cell-used_b="{ row }">{{ fmt.bytes(row.used_b) }} / {{ fmt.bytes(row.total_b) }}</template>
			</DataTable>
			<p class="nc-tower-muted">Interfaces: {{ ifaceLine || '—' }}</p>
		</Section>

		<Section id="ops.smart"
			title="SMART and NAS"
			:summary="smartSummary"
			:severity="sev.smart"
			:loading="loading.smart"
			:error="errors.smart"
			@refresh="refresh('smart')">
			<NcNoteCard v-if="smart.unavailable" type="warning">Unavailable: {{ smart.reason }}</NcNoteCard>
			<template v-else>
				<DataTable :columns="smartColumns" :rows="smart.disks || []" row-key="device" empty-text="No disks">
					<template #cell-health="{ row }">
						<span :class="row.health === 'PASS' ? 'nc-tower-good' : 'nc-tower-bad'">{{ row.health }}</span>
					</template>
					<template #cell-temp_c="{ row }">{{ row.temp_c != null ? `${row.temp_c}°C` : '—' }}</template>
					<template #cell-power_on_hours="{ row }">
						<span :class="{ 'nc-tower-warn-text': row.power_on_hours > 43800 }">
							{{ row.power_on_hours != null ? `${row.power_on_hours} h (${fmt.years(row.power_on_hours)})` : '—' }}
						</span>
					</template>
					<template #cell-actions="{ row }">
						<div class="nc-tower-actions-cell">
							<NcButton type="tertiary" @click="toggleSmartAttrs(row.device)">
								{{ smartAttrs[row.device] ? 'Hide' : 'Attributes' }}
							</NcButton>
						</div>
					</template>
				</DataTable>
				<div v-for="(attrs, device) in smartAttrs" :key="device" class="nc-tower-stats-panel">
					<strong>{{ device }} attributes</strong>
					<DataTable :columns="smartAttrColumns" :rows="attrs" empty-text="No attributes" />
				</div>
				<h4 class="nc-tower-subhead">Network mounts</h4>
				<DataTable :columns="nasColumns" :rows="smart.nas_mounts || []" row-key="path" empty-text="No network mounts">
					<template #cell-ok="{ row }">
						<span :class="row.ok ? 'nc-tower-good' : 'nc-tower-bad'">{{ row.ok ? 'OK' : 'down' }}</span>
					</template>
					<template #cell-used_pct="{ row }"><UsageBar :percent="row.used_pct" /></template>
				</DataTable>
				<h4 class="nc-tower-subhead">SMART trend (min / now / max)</h4>
				<NcNoteCard v-if="errors.smartHistory" type="info">
					SMART history unavailable (sidecar update may be needed): {{ errors.smartHistory }}
				</NcNoteCard>
				<DataTable v-else
					:columns="smartTrendColumns"
					:rows="smartHistory.summary || []"
					row-key="serial"
					empty-text="No trend samples yet (sampler runs every 10 min)">
					<template #cell-temp_min="{ row }">{{ row.temp_min != null ? `${row.temp_min}°C` : '—' }}</template>
					<template #cell-temp_now="{ row }">{{ row.temp_now != null ? `${row.temp_now}°C` : '—' }}</template>
					<template #cell-temp_max="{ row }">
						<span :class="{ 'nc-tower-warn-text': row.temp_max != null && row.temp_max >= 55 }">
							{{ row.temp_max != null ? `${row.temp_max}°C` : '—' }}
						</span>
					</template>
					<template #cell-trend="{ row }">
						<Sparkline v-if="(smartTempTrends[row.serial] || []).length"
							:samples="smartTempTrends[row.serial]"
							:label="`${row.device || row.serial} temp`"
							:max="70" />
						<span v-else class="nc-tower-muted">—</span>
					</template>
				</DataTable>
			</template>
		</Section>

		<Section id="ops.gpu"
			title="GPU"
			:summary="gpuSummary"
			:severity="sev.gpu"
			:loading="loading.gpu"
			:error="errors.gpu"
			@refresh="refresh('gpu')">
			<NcNoteCard v-if="gpu.unavailable" type="warning">Unavailable: {{ gpu.reason }}</NcNoteCard>
			<template v-else>
				<DataTable :columns="gpuColumns" :rows="gpu.gpus || []" row-key="uuid" empty-text="No GPUs">
					<template #cell-util_pct="{ row }"><UsageBar :percent="row.util_pct" :warn="90" :crit="99" /></template>
					<template #cell-mem_used_mib="{ row }">{{ row.mem_used_mib }} / {{ row.mem_total_mib }} MiB</template>
					<template #cell-temp_c="{ row }">
							<div class="nc-tower-cpu-cell">
								<span>{{ row.temp_c }}°C</span>
								<Sparkline v-if="(gpuTempTrends[row.uuid] || []).length > 1"
									:samples="gpuTempTrends[row.uuid]" :max="100" :label="`${row.name} temperature`" />
							</div>
						</template>
					<template #cell-power_draw_w="{ row }">{{ row.power_draw_w }} / {{ row.power_limit_w }} W</template>
				</DataTable>
				<h4 v-if="(gpu.processes || []).length" class="nc-tower-subhead">Compute processes</h4>
				<DataTable v-if="(gpu.processes || []).length"
					:columns="gpuProcColumns"
					:rows="gpu.processes"
					empty-text="None">
					<template #cell-used_memory_mib="{ row }">{{ row.used_memory_mib != null ? `${row.used_memory_mib} MiB` : '—' }}</template>
				</DataTable>
			</template>
		</Section>

		<Section id="ops.fans"
			title="Fans"
			:summary="fanSummary"
			:loading="loading.fan"
			:error="errors.fan"
			@refresh="refreshFans">
			<FanPanel ref="fanPanel"
				@summary="fanSummary = $event"
				@loading="onFanLoading"
				@error="onFanError" />
		</Section>

		<Section id="ops.engine"
			title="Docker engine"
			:summary="engineSummary"
			:loading="loading.engine"
			:error="errors.engine"
			@refresh="refresh('engine')">
			<div class="nc-tower-chips">
				<span class="nc-tower-chip">{{ engine.Name || '—' }}</span>
				<span class="nc-tower-chip">v{{ engine.ServerVersion || '—' }}</span>
				<span class="nc-tower-chip">{{ engine.ContainersRunning ?? '—' }} running</span>
				<span class="nc-tower-chip">{{ engine.Images ?? '—' }} images</span>
				<span class="nc-tower-chip">{{ engine.OperatingSystem || '—' }}</span>
			</div>
			<!-- Four static categories are a table question, not a chart one; the
			     reclaimable share reads better as an inline bar than as a second
			     rendering of the same numbers. -->
			<DataTable :columns="dfColumns" :rows="dfRows" empty-text="No disk usage data">
				<template #cell-Reclaimable="{ row }">
					<UsageBar v-if="row.reclaimable_pct != null" :percent="row.reclaimable_pct" :warn="101" :crit="101" />
					<span v-else>{{ row.Reclaimable || '—' }}</span>
				</template>
			</DataTable>
		</Section>

		<Section id="ops.images"
			title="Images"
			:summary="`${(images.images || []).length} image(s)`"
			:loading="loading.images"
			:error="errors.images"
			@refresh="refresh('images')">
			<div class="nc-tower-toolbar">
				<NcTextField :value.sync="pullRef" label="Image reference" placeholder="repo/name:tag" />
				<NcButton type="secondary" :disabled="!pullRef" @click="askPull(pullRef)">Pull</NcButton>
			</div>
			<DataTable :columns="imageColumns" :rows="imageRows" row-key="ref" default-sort="ref" empty-text="No images">
				<template #cell-actions="{ row }">
					<div class="nc-tower-actions-cell">
						<NcButton type="tertiary" :disabled="!row.ref" @click="askPull(row.ref)">Pull</NcButton>
						<NcButton type="tertiary" :disabled="!row.ref" @click="askImageRemove(row.ref)">Remove</NcButton>
					</div>
				</template>
			</DataTable>
			<p v-if="imageTruncated" class="nc-tower-muted">Showing first 80 of {{ (images.images || []).length }}.</p>
			<div class="nc-tower-toolbar">
				<NcButton type="secondary" :disabled="jobBusy" @click="askCleanup">
					Docker cleanup (prune)
				</NcButton>
			</div>
			<JobPanel :job="job" @dismiss="job = null" />
		</Section>

		<Section id="ops.volumes"
			title="Volumes"
			:summary="`${(volumes.volumes || []).length} volume(s)`"
			:loading="loading.volumes"
			:error="errors.volumes"
			@refresh="refresh('volumes')">
			<DataTable :columns="volumeColumns" :rows="volumeRows" row-key="name" default-sort="name" empty-text="No volumes">
				<template #cell-actions="{ row }">
					<div class="nc-tower-actions-cell">
						<NcButton type="tertiary" @click="inspectVolume(row.name)">Inspect</NcButton>
					</div>
				</template>
			</DataTable>
		</Section>

		<Section id="ops.networks"
			title="Networks"
			:summary="`${(networks.networks || []).length} network(s)`"
			:loading="loading.networks"
			:error="errors.networks"
			@refresh="refresh('networks')">
			<DataTable :columns="networkColumns" :rows="networkRows" row-key="name" default-sort="name" empty-text="No networks">
				<template #cell-actions="{ row }">
					<div class="nc-tower-actions-cell">
						<NcButton type="tertiary" @click="inspectNetwork(row.name)">Inspect</NcButton>
					</div>
				</template>
			</DataTable>
		</Section>

		<Section id="ops.events"
			title="Docker events"
			:summary="eventSummary"
			:loading="loading.events"
			:error="errors.events"
			@refresh="refresh('events')">
			<div class="nc-tower-toolbar">
				<NcCheckboxRadioSwitch :checked.sync="showProbes" type="switch">
					Include healthcheck probes
				</NcCheckboxRadioSwitch>
			</div>
			<DataTable :columns="eventColumns" :rows="eventRows" empty-text="No recent events">
				<template #cell-when="{ row }">
					<span :title="row.whenUtc">{{ row.when }}</span>
				</template>
			</DataTable>
			<p v-if="events.probes_hidden" class="nc-tower-muted">
				{{ events.probes_hidden }} healthcheck probe event(s) hidden.
			</p>
		</Section>

		<Section id="ops.backup"
			default-open
			title="Backup"
			:summary="backupSummary"
			:severity="sev.backup"
			:loading="loading.backup || loading.inbox"
			:error="errors.backup || errors.inbox"
			@refresh="refreshBackup">
			<p :class="backup.ok ? 'nc-tower-good' : 'nc-tower-warn-text'">
				<strong>{{ backup.status || '—' }}</strong> — {{ backup.summary || '' }}
			</p>
			<p class="nc-tower-muted">{{ backup.name || 'no backup file' }} · <span :title="fmt.timeUtc(backup.mtime)">{{ fmt.time(backup.mtime) }}</span>{{ backup.stale ? ' · stale' : '' }}</p>
			<p class="nc-tower-muted">
				Inventory: {{ backupInv.count || 0 }} file(s)
				<span v-if="backupInv.retention_days"> · retention {{ backupInv.retention_days }} d</span>
				<span v-if="backupInv.dir"> · {{ backupInv.dir }}</span>
			</p>
			<DataTable :columns="backupColumns" :rows="backupInv.items || []" row-key="name" empty-text="No backup files">
				<template #cell-size="{ row }">{{ fmt.bytes(row.size) }}</template>
				<template #cell-mtime="{ row }">
					<span :title="fmt.timeUtc(row.mtime)">{{ fmt.time(row.mtime) }}</span>
				</template>
				<template #cell-age_hours="{ row }">{{ row.age_hours != null ? `${row.age_hours} h` : '—' }}</template>
				<template #cell-actions="{ row }">
					<div class="nc-tower-actions-cell">
						<NcButton type="tertiary" @click="askBackupDelete(row.name)">Delete</NcButton>
					</div>
				</template>
			</DataTable>
			<div class="nc-tower-toolbar">
				<NcButton type="secondary" :disabled="opsJobSubmitting || backupRunning" @click="askBackup">
					Run backup now
				</NcButton>
			</div>
		</Section>

		<Section id="ops.packages"
			title="Packages"
			:summary="`${(packages.packages || []).length} upgradable · ${(packages.held || []).length} held`"
			:loading="loading.packages"
			:error="errors.packages"
			@refresh="refresh('packages')">
			<DataTable :columns="packageColumns" :rows="packages.packages || []" row-key="name" empty-text="No upgradable packages">
				<template #cell-held="{ row }">
					<NcCheckboxRadioSwitch :checked="!!row.held" type="switch" @update:checked="(v) => setPackageHold(row.name, v)">
						Hold
					</NcCheckboxRadioSwitch>
				</template>
			</DataTable>
			<p v-if="(packages.held || []).length" class="nc-tower-muted">Held: {{ (packages.held || []).join(', ') }}</p>
		</Section>

		<Section id="ops.cron"
			title="Cron"
			:summary="`${(cron.root_crontab || []).length} root entries`"
			:loading="loading.cron"
			:error="errors.cron"
			@refresh="loadCron">
			<NcNoteCard v-if="cron.error" type="warning">{{ cron.error }}</NcNoteCard>
			<label class="nc-tower-field-label" for="ops-cron-raw">root crontab</label>
			<textarea id="ops-cron-raw"
				v-model="cronDraft"
				class="nc-tower-textarea"
				rows="10"
				spellcheck="false" />
			<div class="nc-tower-toolbar">
				<NcButton type="secondary" @click="askCronSave">Save crontab</NcButton>
			</div>
		</Section>

		<Section id="ops.host-network"
			title="Network"
			:summary="networkSummary"
			:loading="loading.hostNetwork"
			:error="errors.hostNetwork"
			@refresh="refresh('hostNetwork')">
			<div class="nc-tower-chips">
				<span class="nc-tower-chip">public {{ hostNetwork.public_ip?.ip || '—' }}</span>
				<span class="nc-tower-chip">ddclient {{ hostNetwork.ddclient?.state || (hostNetwork.ddclient?.unavailable ? 'n/a' : '—') }}</span>
			</div>
			<h4 class="nc-tower-subhead">ZeroTier</h4>
			<NcNoteCard v-if="hostNetwork.zerotier?.unavailable" type="warning">{{ hostNetwork.zerotier.reason }}</NcNoteCard>
			<DataTable v-else
				:columns="ztColumns"
				:rows="hostNetwork.zerotier?.networks || []"
				empty-text="No ZeroTier networks" />
			<h4 class="nc-tower-subhead">WireGuard peers</h4>
			<NcNoteCard v-if="hostNetwork.wireguard?.unavailable" type="warning">{{ hostNetwork.wireguard.reason }}</NcNoteCard>
			<DataTable v-else
				:columns="wgColumns"
				:rows="hostNetwork.wireguard?.peers || []"
				empty-text="No peers" />
			<h4 class="nc-tower-subhead">Interfaces</h4>
			<DataTable :columns="hostIfColumns"
				:rows="hostNetwork.interfaces?.items || []"
				row-key="ifname"
				empty-text="No interfaces">
				<template #cell-addresses="{ row }">{{ fmt.addresses(row) || '—' }}</template>
			</DataTable>
			<template v-if="hostNetwork.network_depth">
				<h4 class="nc-tower-subhead">NIC link</h4>
				<div class="nc-tower-chips">
					<span v-for="nic in (hostNetwork.nic_detail || [])"
						:key="'nic-' + nic.ifname"
						class="nc-tower-chip"
						:class="nicLinkUp(nic) ? 'nc-tower-chip--ok' : 'nc-tower-chip--warn'">
						{{ nic.ifname }}
						{{ nic.speed || nic.Speed || '—' }}
						{{ nic.duplex || '' }}
						{{ nic.driver ? `· ${nic.driver}` : '' }}
					</span>
					<span v-if="!(hostNetwork.nic_detail || []).length" class="nc-tower-muted">No NIC detail</span>
				</div>
				<h4 class="nc-tower-subhead">Routes</h4>
				<DataTable :columns="routeColumns"
					:rows="hostNetwork.routes?.items || []"
					empty-text="No routes" />
				<h4 class="nc-tower-subhead">DNS</h4>
				<NcNoteCard v-if="hostNetwork.dns?.unavailable" type="warning">{{ hostNetwork.dns.reason }}</NcNoteCard>
				<dl v-else class="nc-tower-facts">
					<dt>Nameservers</dt>
					<dd>{{ (hostNetwork.dns?.nameservers || []).join(', ') || '—' }}</dd>
					<dt>Search / domains</dt>
					<dd>{{ (hostNetwork.dns?.domains || hostNetwork.dns?.search || []).join(', ') || '—' }}</dd>
				</dl>
				<h4 class="nc-tower-subhead">Listening TCP</h4>
				<DataTable :columns="listenerColumns"
					:rows="hostNetwork.listeners?.items || []"
					empty-text="No listeners" />
				<h4 class="nc-tower-subhead">NIC detail</h4>
				<DataTable :columns="nicDetailColumns"
					:rows="hostNetwork.nic_detail || []"
					row-key="ifname"
					empty-text="No NIC detail (ethtool)" />
			</template>
			<NcNoteCard v-else-if="hostNetwork.ok !== false" type="info">
				Sidecar update needed for network depth (routes / DNS / listeners / NIC).
			</NcNoteCard>
		</Section>

		<Section id="ops.ollama"
			title="Ollama"
			:summary="ollamaSummary"
			:loading="loading.ollama"
			:error="errors.ollama"
			@refresh="refresh('ollama')">
			<NcNoteCard v-if="ollama.unavailable" type="warning">Unavailable: {{ ollama.reason }}</NcNoteCard>
			<template v-else>
				<div class="nc-tower-toolbar">
					<NcTextField :value.sync="ollamaPull" label="Model" placeholder="llama3.2:latest" />
					<NcButton type="secondary" :disabled="!ollamaPull || jobBusy" @click="askOllamaPull">Pull</NcButton>
				</div>
				<JobPanel :job="ollamaJob" @dismiss="ollamaJob = null" />
				<DataTable :columns="ollamaColumns" :rows="ollamaModelRows" row-key="name" empty-text="No models">
					<template #cell-size="{ row }">{{ row.size != null ? fmt.bytes(row.size) : '—' }}</template>
					<template #cell-actions="{ row }">
						<div class="nc-tower-actions-cell">
							<NcButton type="tertiary" @click="askOllamaDelete(row.name)">Delete</NcButton>
						</div>
					</template>
				</DataTable>
				<p v-if="(ollama.running || []).length" class="nc-tower-muted">
					Running: {{ (ollama.running || []).map((m) => m.name || m.model).join(', ') }}
				</p>
			</template>
		</Section>

		<Section id="ops.audit"
			title="Audit"
			:summary="`${filteredAudit.length} event(s)`"
			:loading="loading.audit"
			:error="errors.audit"
			@refresh="refresh('audit')">
			<div class="nc-tower-toolbar">
				<NcTextField :value.sync="auditFilter" label="Filter audit log" placeholder="container, backup, package…" />
			</div>
			<DataTable :columns="auditColumns" :rows="filteredAudit" empty-text="No audit rows">
				<template #cell-ts="{ row }">{{ row.ts || '—' }}</template>
			</DataTable>
		</Section>

		<Section id="ops.inbox"
			default-open
			title="Ops inbox"
			:summary="inboxSummary"
			:severity="sev.inbox"
			:loading="loading.inbox"
			:error="errors.inbox"
			@refresh="refresh('inbox')">
			<div class="nc-tower-chips">
				<span class="nc-tower-chip">{{ inboxActiveCount }} active warning(s)</span>
				<span class="nc-tower-chip">{{ inboxStaleCount }} stale</span>
			</div>
			<div class="nc-tower-toolbar">
				<NcButton type="secondary" @click="askArchiveStale">Archive stale (&gt;48h)</NcButton>
			</div>
			<template v-if="(inbox.active_critical || []).length || (inbox.critical_recent || []).length">
				<h4 class="nc-tower-subhead tower-bad">Critical</h4>
				<DataTable :columns="inboxColumns"
					:rows="inbox.critical_recent || []"
					empty-text="None">
					<template #cell-mtime="{ row }">
						<span :title="fmt.timeUtc(row.mtime)">{{ fmt.time(row.mtime) }}</span>
					</template>
				</DataTable>
			</template>
			<h4 class="nc-tower-subhead">Recent (by monitor)</h4>
			<div v-for="group in inboxGroups" :key="group.monitor" class="nc-tower-inbox-group">
				<header class="nc-tower-inbox-group__head">
					<span class="nc-tower-chip" :class="group.active ? 'nc-tower-chip--active' : ''">
						{{ group.active ? 'active' : 'stale' }}
					</span>
					<strong>{{ group.monitor }}</strong>
					<span class="nc-tower-muted">{{ group.count }} file(s)</span>
					<span class="nc-tower-muted" :title="fmt.timeUtc(group.newest?.mtime)">{{ fmt.time(group.newest?.mtime) }}</span>
				</header>
				<p v-if="group.newest?.detail" class="nc-tower-muted nc-tower-inbox-group__detail">
					{{ group.newest.detail }}
				</p>
			</div>
			<p v-if="!inboxGroups.length" class="nc-tower-muted">Empty</p>
		</Section>

		<ConfirmDialog v-bind="confirm"
			:open="confirm.open"
			@cancel="confirm.open = false"
			@confirm="runConfirmed" />

		<OutputDialog :open="output.open"
			:title="output.title"
			:text="output.text"
			:follow="output.follow"
			@close="closeOutput">
			<template #bar>
				<NcCheckboxRadioSwitch v-if="output.kind === 'logs'"
					:checked.sync="logFollow"
					type="switch">
					Follow (2 s)
				</NcCheckboxRadioSwitch>
			</template>
		</OutputDialog>

		<NcDialog :open="exec.open" name="Run command" size="normal" @update:open="exec.open = false">
			<p>Exec in <strong>{{ exec.name }}</strong>. One-shot argv, no shell.</p>
			<NcTextField :value.sync="exec.raw" label="argv JSON array" placeholder='["ls","-la"]' />
			<NcNoteCard type="info">
				Runs one argv in an allowlisted container — no shell is interposed. Common shells
				and destructive binaries are refused by name, but this is a convenience guard, not
				a sandbox: anything the container image can run, this can run.
			</NcNoteCard>
			<pre v-if="exec.out" class="nc-tower-pre">{{ exec.out }}</pre>
			<template #actions>
				<NcButton type="tertiary" @click="exec.open = false">Close</NcButton>
				<NcButton type="primary" :disabled="exec.busy" @click="runExec">Run</NcButton>
			</template>
		</NcDialog>

		<NcDialog :open="rename.open" name="Rename container" size="small" @update:open="rename.open = false">
			<p>Rename <strong>{{ rename.from }}</strong>.</p>
			<NcTextField :value.sync="rename.to" label="New name" />
			<template #actions>
				<NcButton type="tertiary" @click="rename.open = false">Cancel</NcButton>
				<NcButton type="primary" :disabled="!rename.to || rename.busy" @click="runRename">Rename</NcButton>
			</template>
		</NcDialog>

		<NcDialog :open="recreate.open" name="Recreate container" size="normal" @update:open="recreate.open = false">
			<p>Recreate <strong>{{ recreate.name }}</strong> with optional overrides.</p>
			<NcCheckboxRadioSwitch :checked.sync="recreate.pull" type="switch">Pull image first</NcCheckboxRadioSwitch>
			<NcTextField :value.sync="recreate.memory" label="Memory limit" placeholder="512m (optional)" />
			<NcTextField :value.sync="recreate.cpus" label="CPUs" placeholder="1.5 (optional)" />
			<NcTextField :value.sync="recreate.restart" label="Restart policy" placeholder="unless-stopped (optional)" />
			<label class="nc-tower-field-label">Env set (KEY=value per line)</label>
			<textarea v-model="recreate.envSet" class="nc-tower-textarea" rows="4" spellcheck="false" />
			<label class="nc-tower-field-label">Env unset (KEY per line)</label>
			<textarea v-model="recreate.envUnset" class="nc-tower-textarea" rows="3" spellcheck="false" />
			<p class="nc-tower-muted">Type RECREATE in the confirm dialog after Apply.</p>
			<template #actions>
				<NcButton type="tertiary" @click="recreate.open = false">Cancel</NcButton>
				<NcButton type="error" @click="confirmRecreate">Apply…</NcButton>
			</template>
		</NcDialog>
	</div>
</template>

<script>
import { showError, showSuccess } from '@nextcloud/dialogs'
import NcActionButton from '@nextcloud/vue/dist/Components/NcActionButton.js'
import NcActions from '@nextcloud/vue/dist/Components/NcActions.js'
import NcButton from '@nextcloud/vue/dist/Components/NcButton.js'
import NcCheckboxRadioSwitch from '@nextcloud/vue/dist/Components/NcCheckboxRadioSwitch.js'
import NcDialog from '@nextcloud/vue/dist/Components/NcDialog.js'
import NcNoteCard from '@nextcloud/vue/dist/Components/NcNoteCard.js'
import NcTextField from '@nextcloud/vue/dist/Components/NcTextField.js'

import AttentionList from '../components/AttentionList.vue'
import NcTowerIcon from '../components/NcTowerIcon.vue'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import DataTable from '../components/DataTable.vue'
import FanPanel from '../components/FanPanel.vue'
import JobPanel from '../components/JobPanel.vue'
import Sparkline from '../components/Sparkline.vue'
import OutputDialog from '../components/OutputDialog.vue'
import Section from '../components/Section.vue'
import SeverityDot from '../components/SeverityDot.vue'
import StatusBanner from '../components/StatusBanner.vue'
import UsageBar from '../components/UsageBar.vue'

import { get, post } from '../services/api.js'
import { listAppUpdates } from '../services/appstoreOcs.js'
import { partitionItems, loadSnoozes } from '../services/attentionSnooze.js'
import fmt from '../services/format.js'
import { assess, worst } from '../services/health.js'
import { critCountOfItems } from '../services/opsAttention.js'
import { runJob } from '../services/jobs.js'
import Poller from '../services/poll.js'

const LONG_OPS_JOBS = new Set(['stack-action', 'image-pull', 'backup'])

const LOCKED_HINT = 'Widen NC_TOWER_CONTAINER_LOG_ALLOW for read-only logs without granting mutate rights.'

export default {
	name: 'Ops',
	components: {
		AttentionList, ConfirmDialog, DataTable, FanPanel, JobPanel, NcTowerIcon, OutputDialog, Section, SeverityDot,
		Sparkline, StatusBanner, UsageBar,
		NcActionButton, NcActions, NcButton, NcCheckboxRadioSwitch, NcDialog, NcNoteCard, NcTextField,
	},
	data() {
		return {
			fmt,
			lockedHint: LOCKED_HINT,
			host: {},
			engineRaw: {},
			df: {},
			gpu: {},
			smart: {},
			smartHistory: {},
			chassisFan: {},
			containers: {},
			stacks: {},
			images: {},
			volumes: {},
			networks: {},
			events: {},
			inbox: {},
			packages: {},
			cron: {},
			cronDraft: '',
			backupInv: {},
			hostNetwork: {},
			storageTopo: {},
			posture: {},
			kernelLog: {},
			hardware: {},
			ncJobs: {},
			ncSetup: {},
			ncBruteforce: {},
			ncShares: {},
			ollama: {},
			audit: {},
			system: {},
			appUpdates: {},
			showProbes: false,
			trends: {},
			gpuTempTrends: {},
			sidecarDown: false,
			statsOpen: {},
			smartAttrs: {},
			loading: {},
			errors: {},
			containerFilter: '',
			containerStateFilter: 'all',
			collapsedProjects: {},
			pullRef: '',
			auditFilter: '',
			ollamaPull: '',
			fanSummary: '',
			job: null,
			opsJobs: [],
			opsJobsError: '',
			opsJobsLoading: false,
			opsJobSubmitting: false,
			opsJobColumns: [
				{ key: 'target', label: 'Action' },
				{ key: 'started', label: 'Started' },
				{ key: 'status', label: 'Status' },
				{ key: 'actions', label: 'Output', sortable: false },
			],
			ollamaJob: null,
			jobBusy: false,
			refreshingAll: false,
			updatedAt: '',
			logFollow: false,
			logTimer: null,
			confirm: { open: false, title: '', message: '', confirmLabel: 'Confirm', phrase: '', danger: false },
			pendingAction: null,
			output: { open: false, title: '', text: '', kind: '', follow: false, name: '' },
			exec: { open: false, name: '', raw: '["ls","-la"]', out: '', busy: false },
			rename: { open: false, from: '', to: '', busy: false },
			recreate: {
				open: false, name: '', pull: false, memory: '', cpus: '', restart: '',
				envSet: '', envUnset: '',
			},
			containerColumns: [
				{ key: 'name', label: 'Name' },
				{ key: 'health', label: 'Health', sortable: false },
				{ key: 'status', label: 'Status' },
				{ key: 'cpu', label: 'CPU', align: 'end', sortBy: 'cpu_pct' },
				{ key: 'trend', label: 'Trend', sortable: false },
				{ key: 'mem', label: 'Memory', align: 'end' },
				{ key: 'ports', label: 'Ports' },
				{ key: 'actions', label: '', align: 'end', sortable: false },
			],
			stackColumns: [
				{ key: 'dir', label: 'Directory' },
				{ key: 'file', label: 'Compose file', mono: true },
				{ key: 'services', label: 'Services' },
				{ key: 'running_hint', label: 'State' },
				{ key: 'actions', label: '', align: 'end', sortable: false },
			],
			diskColumns: [
				{ key: 'path', label: 'Path' },
				{ key: 'used_b', label: 'Used' },
				{ key: 'used_pct', label: 'Usage' },
			],
			smartColumns: [
				{ key: 'device', label: 'Device' },
				{ key: 'health', label: 'Health' },
				{ key: 'model', label: 'Model' },
				{ key: 'temp_c', label: 'Temp', align: 'end' },
				{ key: 'power_on_hours', label: 'Powered on', align: 'end' },
				{ key: 'actions', label: '', align: 'end', sortable: false },
			],
			smartAttrColumns: [
				{ key: 'id', label: 'ID', align: 'end' },
				{ key: 'name', label: 'Name' },
				{ key: 'value', label: 'Value', align: 'end' },
				{ key: 'worst', label: 'Worst', align: 'end' },
				{ key: 'thresh', label: 'Thresh', align: 'end' },
				{ key: 'raw', label: 'Raw' },
			],
			nasColumns: [
				{ key: 'path', label: 'Mount' },
				{ key: 'ok', label: 'State' },
				{ key: 'fstype', label: 'FS' },
				{ key: 'used_pct', label: 'Usage' },
			],
			gpuColumns: [
				{ key: 'name', label: 'GPU' },
				{ key: 'util_pct', label: 'Utilisation' },
				{ key: 'mem_used_mib', label: 'Memory', align: 'end' },
				{ key: 'temp_c', label: 'Temp', align: 'end' },
				{ key: 'fan_pct', label: 'Fan', align: 'end' },
				{ key: 'power_draw_w', label: 'Power', align: 'end' },
			],
			gpuProcColumns: [
				{ key: 'pid', label: 'PID' },
				{ key: 'process_name', label: 'Process' },
				{ key: 'used_memory_mib', label: 'Memory', align: 'end' },
			],
			dfColumns: [
				{ key: 'Type', label: 'Type' },
				{ key: 'TotalCount', label: 'Total', align: 'end' },
				{ key: 'Active', label: 'Active', align: 'end' },
				{ key: 'Size', label: 'Size', align: 'end' },
				{ key: 'Reclaimable', label: 'Reclaimable', align: 'end' },
			],
			imageColumns: [
				{ key: 'ref', label: 'Reference' },
				{ key: 'id', label: 'ID', mono: true },
				{ key: 'size', label: 'Size', align: 'end' },
				{ key: 'actions', label: '', align: 'end', sortable: false },
			],
			volumeColumns: [
				{ key: 'name', label: 'Name' },
				{ key: 'driver', label: 'Driver' },
				{ key: 'mountpoint', label: 'Mount point', mono: true },
				{ key: 'actions', label: '', align: 'end', sortable: false },
			],
			networkColumns: [
				{ key: 'name', label: 'Name' },
				{ key: 'driver', label: 'Driver' },
				{ key: 'scope', label: 'Scope' },
				{ key: 'id', label: 'ID', mono: true },
				{ key: 'actions', label: '', align: 'end', sortable: false },
			],
			eventColumns: [
				{ key: 'when', label: 'When' },
				{ key: 'type', label: 'Type' },
				{ key: 'action', label: 'Action' },
				{ key: 'target', label: 'Target' },
			],
			inboxColumns: [
				{ key: 'name', label: 'File' },
				{ key: 'monitor', label: 'Monitor' },
				{ key: 'status', label: 'Status' },
				{ key: 'detail', label: 'Detail' },
				{ key: 'mtime', label: 'When' },
			],
			backupColumns: [
				{ key: 'name', label: 'File' },
				{ key: 'size', label: 'Size', align: 'end' },
				{ key: 'mtime', label: 'Modified' },
				{ key: 'age_hours', label: 'Age', align: 'end' },
				{ key: 'actions', label: '', align: 'end', sortable: false },
			],
			packageColumns: [
				{ key: 'name', label: 'Package' },
				{ key: 'old_version', label: 'Installed', sortType: 'version' },
				{ key: 'new_version', label: 'Available', sortType: 'version' },
				{ key: 'held', label: 'Hold', sortable: false },
			],
			ztColumns: [
				{ key: 'name', label: 'Name' },
				{ key: 'id', label: 'Network ID', mono: true },
				{ key: 'status', label: 'Status' },
				{ key: 'type', label: 'Type' },
			],
			wgColumns: [
				{ key: 'public_key', label: 'Peer', mono: true },
				{ key: 'endpoint', label: 'Endpoint' },
				{ key: 'allowed_ips', label: 'Allowed IPs' },
				{ key: 'latest_handshake', label: 'Handshake' },
			],
			hostIfColumns: [
				{ key: 'ifname', label: 'Interface' },
				{ key: 'operstate', label: 'State' },
				{ key: 'addresses', label: 'Addresses' },
			],
			routeColumns: [
				{ key: 'dst', label: 'Destination' },
				{ key: 'gateway', label: 'Gateway' },
				{ key: 'dev', label: 'Dev' },
				{ key: 'protocol', label: 'Proto' },
				{ key: 'metric', label: 'Metric', align: 'end' },
			],
			listenerColumns: [
				{ key: 'local', label: 'Local' },
				{ key: 'process', label: 'Process' },
			],
			nicDetailColumns: [
				{ key: 'ifname', label: 'Interface' },
				{ key: 'speed', label: 'Speed' },
				{ key: 'duplex', label: 'Duplex' },
				{ key: 'driver', label: 'Driver' },
				{ key: 'firmware', label: 'Firmware' },
			],
			smartTrendColumns: [
				{ key: 'device', label: 'Device' },
				{ key: 'serial', label: 'Serial', mono: true },
				{ key: 'temp_min', label: 'Temp min', align: 'end' },
				{ key: 'temp_now', label: 'Temp now', align: 'end' },
				{ key: 'temp_max', label: 'Temp max', align: 'end' },
				{ key: 'trend', label: 'Trend', sortable: false },
				{ key: 'reallocated', label: 'Realloc', align: 'end' },
				{ key: 'pending', label: 'Pending', align: 'end' },
				{ key: 'samples', label: 'Samples', align: 'end' },
			],
			ollamaColumns: [
				{ key: 'name', label: 'Model' },
				{ key: 'size', label: 'Size', align: 'end' },
				{ key: 'digest', label: 'Digest', mono: true },
				{ key: 'actions', label: '', align: 'end', sortable: false },
			],
			auditColumns: [
				{ key: 'ts', label: 'When' },
				{ key: 'line', label: 'Event' },
			],
		}
	},
	computed: {
		verdict() {
			return assess({
				host: this.host,
				containers: this.containers,
				smart: this.smart,
				smartHistory: this.smartHistory,
				gpu: this.gpu,
				inbox: this.inbox,
				packages: this.packages,
				system: this.system,
				updates: this.appUpdates,
				chassisFan: this.chassisFan,
				backup: this.backupInv,
				storage: this.storageTopo,
				posture: this.posture,
				kernelLog: this.kernelLog,
				hardware: this.hardware,
				ncJobs: this.ncJobs,
				ncSetup: this.ncSetup,
				ncBruteforce: this.ncBruteforce,
				ncShares: this.ncShares,
			})
		},
		attentionPartition() {
			return partitionItems(this.verdict.items, loadSnoozes())
		},
		sectionNav() {
			const sev = this.sev || {}
			return [
				{ id: 'ops.containers', label: 'Containers', severity: sev.containers || 'ok' },
				{ id: 'ops.stacks', label: 'Stacks', severity: 'ok' },
				{ id: 'ops.host', label: 'Host', severity: sev.host || 'ok' },
				{ id: 'ops.smart', label: 'SMART', severity: sev.smart || 'ok' },
				{ id: 'ops.gpu', label: 'GPU', severity: sev.gpu || 'ok' },
				{ id: 'ops.fans', label: 'Fans', severity: 'ok' },
				{ id: 'ops.engine', label: 'Engine', severity: 'ok' },
				{ id: 'ops.host-network', label: 'Network', severity: 'ok' },
				{ id: 'ops.ollama', label: 'Ollama', severity: 'ok' },
				{ id: 'ops.backup', label: 'Backup', severity: sev.backup || 'ok' },
				{ id: 'ops.inbox', label: 'Inbox', severity: sev.inbox || 'ok' },
			]
		},
		bannerLevel() {
			return worst(...this.attentionPartition.visible.map((item) => item.severity))
		},
		sev() {
			const bySection = (name) => worst(...this.verdict.items
				.filter((item) => item.section === name)
				.map((item) => item.severity))
			return {
				containers: bySection('containers'),
				host: bySection('host'),
				smart: bySection('smart'),
				gpu: bySection('gpu'),
				inbox: bySection('inbox'),
				system: bySection('system'),
				backup: bySection('backup'),
				fans: bySection('fans'),
			}
		},
		facts() {
			const counts = this.containers.counts || {}
			const out = []
			if (counts.total != null) {
				out.push(`${counts.running || 0}/${counts.total} containers running`)
			}
			if (this.host.cpu_pct != null) {
				out.push(`CPU ${this.host.cpu_pct}%`)
			}
			if (this.host.package_temp_c != null) {
				out.push(`package ${this.host.package_temp_c}°C`)
			}
			const disks = (this.smart.disks || []).length
			if (disks) {
				out.push(`${(this.smart.disks || []).filter((d) => d.health === 'PASS').length}/${disks} SMART PASS`)
			}
			if (this.host.uptime_s) {
				out.push(`up ${fmt.duration(this.host.uptime_s)}`)
			}
			return out
		},
		filteredContainers() {
			let rows = this.containers.containers || []
			const filter = this.containerStateFilter
			if (filter === 'running') {
				rows = rows.filter((row) => row.status === 'running')
			} else if (filter === 'exited') {
				rows = rows.filter((row) => row.status === 'exited')
			} else if (filter === 'unhealthy') {
				rows = rows.filter((row) => row.health === 'unhealthy'
					|| /unhealthy/i.test(row.status_raw || ''))
			} else if (filter === 'restarting') {
				rows = rows.filter((row) => /restarting/i.test(row.status_raw || row.status || ''))
			}
			const query = this.containerFilter.trim().toLowerCase()
			if (query) {
				rows = rows.filter((row) => `${row.name} ${row.status} ${row.image || ''} ${row.project || ''}`
					.toLowerCase().includes(query))
			}
			return rows
		},
		containerStateChips() {
			const rows = this.containers.containers || []
			const count = (pred) => rows.filter(pred).length
			return [
				{ id: 'all', label: 'All', count: rows.length },
				{ id: 'running', label: 'Running', count: count((row) => row.status === 'running') },
				{ id: 'exited', label: 'Exited', count: count((row) => row.status === 'exited') },
				{
					id: 'unhealthy',
					label: 'Unhealthy',
					count: count((row) => row.health === 'unhealthy'
						|| /unhealthy/i.test(row.status_raw || '')),
				},
				{
					id: 'restarting',
					label: 'Restarting',
					count: count((row) => /restarting/i.test(row.status_raw || row.status || '')),
				},
			]
		},
		containerGroups() {
			const map = new Map()
			for (const row of this.filteredContainers) {
				const project = row.project || '(no project)'
				if (!map.has(project)) {
					map.set(project, [])
				}
				map.get(project).push(row)
			}
			return [...map.entries()].map(([project, rows]) => ({
				project,
				rows,
				running: rows.filter((row) => row.status === 'running').length,
				total: rows.length,
				unhealthy: rows.filter((row) => row.health === 'unhealthy'
					|| /unhealthy/i.test(row.status_raw || '')).length,
				stack: this.matchStackForProject(project),
			})).sort((a, b) => a.project.localeCompare(b.project))
		},
		lockedCount() {
			return (this.containers.containers || []).filter((row) => !row.mutable && !row.loggable).length
		},
		containerSummary() {
			const counts = this.containers.counts || {}
			return `${counts.running || 0} running · ${counts.exited || 0} exited · ${counts.total || 0} total`
		},
		hostSummary() {
			const disks = this.host.disks || []
			const worstDisk = disks.reduce((acc, d) => (Number(d.used_pct) > Number(acc?.used_pct || 0) ? d : acc), null)
			return worstDisk ? `CPU ${this.host.cpu_pct ?? '—'}% · busiest disk ${worstDisk.path} ${worstDisk.used_pct}%` : ''
		},
		smartSummary() {
			const disks = this.smart.disks || []
			if (!disks.length) {
				return this.smart.unavailable ? 'unavailable' : ''
			}
			return `${disks.filter((d) => d.health === 'PASS').length}/${disks.length} PASS`
		},
		gpuSummary() {
			const gpus = this.gpu.gpus || []
			return gpus.length ? gpus.map((g) => `${g.name} ${g.temp_c}°C`).join(', ') : ''
		},
		engine() {
			return this.engineRaw.info || {}
		},
		engineSummary() {
			return this.engine.ServerVersion ? `Docker ${this.engine.ServerVersion} · ${this.engine.Containers ?? '—'} containers` : ''
		},
		backup() {
			return this.inbox.backup || {}
		},
		backupSummary() {
			const status = this.backup.status ? `${this.backup.status}${this.backup.stale ? ' · stale' : ''}` : ''
			const inv = this.backupInv.count != null ? `${this.backupInv.count} file(s)` : ''
			return [status, inv].filter(Boolean).join(' · ')
		},
		eventSummary() {
			const shown = (this.events.events || []).length
			const hidden = this.events.probes_hidden || 0
			return hidden ? `${shown} shown · ${hidden} probes hidden` : `${shown} in last hour`
		},
		inboxSummary() {
			const crit = (this.inbox.active_critical || []).length
				|| (this.inbox.critical_recent || []).length
			return crit ? `${crit} critical` : `${this.inboxActiveCount} active · ${this.inboxStaleCount} stale`
		},
		inboxActiveCount() {
			return (this.inbox.active_warnings || []).length
		},
		inboxStaleCount() {
			const activeMonitors = new Set((this.inbox.active_warnings || []).map((row) => row.monitor))
			const cutoff = Date.now() / 1000 - 24 * 3600
			return (this.inbox.inbox_recent || []).filter((row) => {
				const status = String(row.status || '').toLowerCase()
				if (!['warn', 'warning'].includes(status)) {
					return false
				}
				return (row.mtime || 0) < cutoff || !activeMonitors.has(row.monitor)
			}).length
		},
		inboxGroups() {
			const groups = {}
			for (const row of (this.inbox.inbox_recent || [])) {
				const key = row.monitor || row.name || 'unknown'
				if (!groups[key]) {
					groups[key] = { monitor: key, rows: [], newest: null }
				}
				groups[key].rows.push(row)
				if (!groups[key].newest || (row.mtime || 0) > (groups[key].newest.mtime || 0)) {
					groups[key].newest = row
				}
			}
			return Object.values(groups).map((group) => ({
				...group,
				count: group.rows.length,
				active: this.isInboxMonitorActive(group.monitor),
			})).sort((a, b) => (b.newest?.mtime || 0) - (a.newest?.mtime || 0))
		},
		smartTempTrends() {
			const bySerial = {}
			for (const sample of (this.smartHistory.samples || [])) {
				for (const disk of (sample.disks || [])) {
					const key = disk.serial || disk.device || disk.name
					if (!key || disk.temp_c == null) {
						continue
					}
					if (!bySerial[key]) {
						bySerial[key] = []
					}
					bySerial[key].push(disk.temp_c)
				}
			}
			return bySerial
		},
		ifaceLine() {
			return (this.host.ifaces || []).slice(0, 6)
				.map((iface) => `${iface.name || ''} ${fmt.addresses(iface)}`.trim())
				.filter(Boolean).join(' · ')
		},
		networkSummary() {
			const zt = (this.hostNetwork.zerotier?.networks || []).length
			const wg = (this.hostNetwork.wireguard?.peers || []).length
			const ip = this.hostNetwork.public_ip?.ip
			return [ip ? `public ${ip}` : '', zt ? `${zt} ZT` : '', wg ? `${wg} WG peer(s)` : ''].filter(Boolean).join(' · ')
		},
		ollamaSummary() {
			if (this.ollama.unavailable) {
				return 'unavailable'
			}
			return `${(this.ollama.models || []).length} model(s)`
		},
		ollamaModelRows() {
			return (this.ollama.models || []).map((model) => ({
				name: model.name || model.model || '',
				size: model.size,
				digest: String(model.digest || '').slice(0, 16),
			}))
		},
		filteredAudit() {
			const rows = this.audit.rows || []
			const query = this.auditFilter.trim().toLowerCase()
			if (!query) {
				return rows.slice().reverse()
			}
			return rows.filter((row) => String(row.line || '').toLowerCase().includes(query)).reverse()
		},
		memPct() {
			const total = this.kb(this.host.mem_total)
			const avail = this.kb(this.host.mem_available)
			return total ? Math.round((1 - avail / total) * 1000) / 10 : null
		},
		swapPct() {
			const total = this.kb(this.host.swap_total)
			const free = this.kb(this.host.swap_free)
			return total ? Math.round((1 - free / total) * 1000) / 10 : null
		},
		backupRunning() {
			return this.opsJobs.some((job) => job.kind === 'backup' && job.status === 'running')
		},
		stackRows() {
			return this.stacks.stacks || []
		},
		dfRows() {
			// docker df writes Reclaimable as "1.2GB (45%)"; pull the percent out
			// for the inline bar and leave the string for the fallback cell.
			return (this.df.rows || [])
				.filter((row) => typeof row === 'object')
				.map((row) => {
					const m = String(row.Reclaimable || '').match(/\((\d+)%\)/)
					return { ...row, reclaimable_pct: m ? Number(m[1]) : null }
				})
		},
		imageRows() {
			const list = Array.isArray(this.images.images) ? this.images.images : []
			return list.slice(0, 80).map((img) => {
				const repo = img.Repository || img.repository || ''
				const tag = img.Tag || img.tag || ''
				return {
					ref: repo ? `${repo}${tag && tag !== '<none>' ? `:${tag}` : ''}` : '',
					id: String(img.ID || img.Id || '').slice(0, 12),
					size: img.Size || img.size || '',
				}
			})
		},
		imageTruncated() {
			return (this.images.images || []).length > 80
		},
		volumeRows() {
			const list = Array.isArray(this.volumes.volumes) ? this.volumes.volumes : []
			return list.map((vol) => ({
				name: vol.Name || vol.name || '',
				driver: vol.Driver || vol.driver || '',
				mountpoint: vol.Mountpoint || vol.mountpoint || '',
			}))
		},
		networkRows() {
			const list = Array.isArray(this.networks.networks) ? this.networks.networks : []
			return list.map((net) => ({
				name: net.Name || net.name || '',
				driver: net.Driver || net.driver || '',
				scope: net.Scope || net.scope || '',
				id: String(net.ID || net.Id || '').slice(0, 12),
			}))
		},
		eventRows() {
			const list = Array.isArray(this.events.events) ? this.events.events : []
			return list.slice(-80).reverse().map((event) => {
				let stamp = event.time || event.Time
				if (stamp == null && event.timeNano) {
					stamp = Math.floor(Number(event.timeNano) / 1e9)
				}
				return {
					when: fmt.time(stamp),
					whenUtc: fmt.timeUtc(stamp),
					type: event.Type || event.type || '',
					action: event.Action || event.action || '',
					target: event.Actor?.Attributes?.name || event.name || '',
				}
			})
		},
	},
	watch: {
		// App chrome shows the Ops CRIT badge; on this page it reads this verdict
		// instead of polling the same feeds a second time.
		verdict(value) {
			this.$emit('ops-crit-count', critCountOfItems(value.items))
		},
		showProbes() {
			this.refresh('events')
		},
		logFollow(on) {
			this.stopLogFollow()
			const output = this.output
			if (on && output.open && output.kind === 'logs') {
				this.logTimer = setInterval(() => this.loadLogs(output), 2000)
			}
		},
	},
	created() {
		try {
			const savedFilter = localStorage.getItem('nc-tower-container-state-filter')
			if (savedFilter) {
				this.containerStateFilter = savedFilter
			}
			this.collapsedProjects = JSON.parse(localStorage.getItem('nc-tower-container-collapse') || '{}')
		} catch (error) {
			/* private mode / storage disabled */
		}
		// Not in data(): observing timer handles and a Map buys nothing.
		this.poller = new Poller()
		const p = this.poller
		p.add('opsJobs', () => this.loadOpsJobs(), 5000)
		p.add('containers', () => this.fetch('containers', '/tower/containers'), 10000)
		p.add('host', () => this.fetch('host', '/tower/host'), 15000)
		p.add('gpu', () => this.fetch('gpu', '/tower/gpu'), 30000)
		p.add('events', () => this.fetch('events', '/tower/docker/events',
			{ since: '60m', probes: this.showProbes ? 1 : 0 }), 30000)
		p.add('engine', () => Promise.all([
			this.fetch('engineRaw', '/tower/docker/info', null, 'engine'),
			this.fetch('df', '/tower/docker/df', null, 'engine'),
		]), 60000)
		// Fans: FanPanel self-fetches; Ops also keeps chassisFan for assess().
		p.add('chassisFan', () => this.fetch('chassisFan', '/tower/chassis-fan'), 60000)
		p.add('inbox', () => this.fetch('inbox', '/tower/ops-inbox'), 60000)
		p.add('backup', () => this.fetch('backupInv', '/tower/backup', null, 'backup'), 120000)
		p.add('stacks', () => this.fetch('stacks', '/tower/stacks'), 60000)
		p.add('images', () => this.fetch('images', '/tower/docker/images'), 120000)
		p.add('volumes', () => this.fetch('volumes', '/tower/docker/volumes'), 120000)
		p.add('networks', () => this.fetch('networks', '/tower/docker/networks'), 120000)
		p.add('hostNetwork', () => this.fetch('hostNetwork', '/tower/network'), 120000)
		p.add('smartHistory', () => this.fetch('smartHistory', '/tower/smart/history', { hours: 24 }), 300000)
		p.add('storageTopo', () => this.fetch('storageTopo', '/tower/storage'), 300000)
		p.add('posture', () => this.fetch('posture', '/tower/posture'), 120000)
		p.add('kernelLog', () => this.fetch('kernelLog', '/tower/kernel-log', { minutes: 1440 }), 300000)
		p.add('hardware', () => this.fetch('hardware', '/tower/hardware'), 300000)
		p.add('ncJobs', () => this.fetch('ncJobs', '/ncadmin/jobs'), 120000)
		p.add('ncSetup', () => this.fetch('ncSetup', '/ncadmin/setupchecks'), 300000)
		p.add('ncBruteforce', () => this.fetch('ncBruteforce', '/ncadmin/bruteforce'), 300000)
		p.add('ncShares', () => this.fetch('ncShares', '/ncadmin/shares'), 300000)
		p.add('ollama', () => this.fetch('ollama', '/tower/ollama'), 120000)
		p.add('audit', () => this.fetch('audit', '/tower/audit', { limit: 200 }), 120000)
		p.add('cron', () => this.loadCron(), 300000)
		// smartctl walks every physical disk; 1.8 ran this every 12 s.
		p.add('smart', () => this.fetch('smart', '/tower/smart'), 300000)
		p.add('packages', () => this.fetch('packages', '/tower/packages'), 300000)
		// Nextcloud's own health feeds the same verdict banner.
		p.add('system', () => this.fetch('system', '/systeminfo'), 300000)
		p.add('appUpdates', () => this.fetchAppUpdates(), 300000)
		p.start()
	},
	beforeDestroy() {
		this.poller.stop()
		this.closeOutput()
	},
	methods: {
		/**
		 * @param {string} [name] section to refresh; omit for all
		 * @return {Promise<void>} resolves once the loaders settle
		 */
		refresh(name) {
			if (name === 'fan') {
				return this.refreshFans()
			}
			return this.poller.refresh(name)
		},
		refreshFans() {
			return this.$refs.fanPanel?.refresh?.() || Promise.resolve()
		},
		onFanLoading(value) {
			this.$set(this.loading, 'fan', !!value)
		},
		onFanError(message) {
			this.$set(this.errors, 'fan', message || '')
		},
		refreshBackup() {
			return Promise.all([
				this.poller.refresh('inbox'),
				this.poller.refresh('backup'),
			])
		},
		async loadCron() {
			this.$set(this.loading, 'cron', true)
			try {
				this.cron = await get('/tower/cron')
				this.cronDraft = this.cron.root_crontab_raw || ''
				this.$set(this.errors, 'cron', '')
			} catch (error) {
				this.$set(this.errors, 'cron', error.message)
			} finally {
				this.$set(this.loading, 'cron', false)
			}
		},
		kb(value) {
			const m = String(value || '').match(/(\d+)\s*kB/i)
			return m ? Number(m[1]) : 0
		},
		recordTrends(rows) {
			const next = { ...this.trends }
			for (const row of rows) {
				const pct = parseFloat(String(row.cpu || '').replace('%', ''))
				row.cpu_pct = Number.isFinite(pct) ? pct : 0
				// 30 samples at 10 s ≈ five minutes of history, held in memory
				// only: nothing on the host records per-container CPU.
				next[row.name] = [...(next[row.name] || []), row.cpu_pct].slice(-30)
			}
			this.trends = next
		},
		recordGpuTemp(gpus) {
			// Same in-memory ring buffer as container CPU — nothing on the host
			// records per-GPU temperature at Tower's cadence.
			const next = { ...this.gpuTempTrends }
			for (const g of gpus) {
				if (g.uuid && g.temp_c != null) {
					next[g.uuid] = [...(next[g.uuid] || []), Number(g.temp_c)].slice(-30)
				}
			}
			this.gpuTempTrends = next
		},
		async fetchAppUpdates() {
			// The /appupdates PHP route is a stub (appscount 0); the real list
			// comes from the appstore OCS API the browser can reach — same source
			// Home uses — so the Ops verdict now agrees with the Home card.
			try {
				this.appUpdates = await listAppUpdates()
			} catch (error) {
				this.appUpdates = { available: false, apps: [], appscount: 0 }
			}
		},
		async fetch(key, path, params, loadingKey) {
			const slot = loadingKey || key
			this.$set(this.loading, slot, true)
			try {
				this[key] = await get(path, params)
				if (key === 'containers') {
					this.recordTrends(this[key].containers || [])
				}
				if (key === 'gpu') {
					this.recordGpuTemp(this[key].gpus || [])
				}
				if (path.startsWith('/tower/')) {
					this.sidecarDown = false
				}
				this.$set(this.errors, slot, '')
				this.updatedAt = new Date().toLocaleTimeString()
			} catch (error) {
				// One root cause, one banner: when the sidecar is unreachable, set
				// the page-level flag and leave the section error blank rather than
				// painting ~25 identical 502s down the page.
				const sidecarGone = path.startsWith('/tower/')
					&& (error.data?.error === 'sidecar_unavailable' || error.status === 502)
				if (sidecarGone) {
					this.sidecarDown = true
					this.$set(this.errors, slot, '')
				} else {
					this.$set(this.errors, slot, error.message)
				}
			} finally {
				this.$set(this.loading, slot, false)
			}
		},
		async refreshAll() {
			this.refreshingAll = true
			try {
				await Promise.all([
					this.poller.refresh(),
					this.refreshFans(),
				])
			} finally {
				this.refreshingAll = false
			}
		},

		ask(action, name) {
			const danger = ['kill', 'stop'].includes(action)
			this.confirm = {
				open: true,
				title: `${action[0].toUpperCase()}${action.slice(1)} container`,
				message: `${action} ${name}?`,
				confirmLabel: action,
				phrase: '',
				danger,
			}
			this.pendingAction = () => this.runContainer(action, name)
		},
		askStack(action, row) {
			const risky = row.risky || ['down', 'rebuild'].includes(action)
			this.confirm = {
				open: true,
				title: `Compose ${action}`,
				message: `${action} ${row.file}?`,
				confirmLabel: action,
				phrase: risky ? 'YES' : '',
				danger: risky,
			}
			this.pendingAction = () => this.runStack(action, row.file)
		},
		askPull(image) {
			this.confirm = {
				open: true,
				title: 'Pull image',
				message: `Pull ${image}?`,
				confirmLabel: 'Pull',
				phrase: '',
				danger: false,
			}
			this.pendingAction = () => this.runPull(image)
		},
		askImageRemove(ref) {
			this.confirm = {
				open: true,
				title: 'Remove image',
				message: `Remove image ${ref}? Blocked if any container still references it.`,
				confirmLabel: 'Remove',
				phrase: 'REMOVE',
				danger: true,
			}
			this.pendingAction = () => this.mutate(
				post('/tower/docker/images/remove', { ref }),
				`Removed ${ref}`,
				() => this.poller.refresh('images'),
			)
		},
		askCleanup() {
			this.confirm = {
				open: true,
				title: 'Docker cleanup',
				message: 'Run the allowlisted docker-cleanup prune job on the host?',
				confirmLabel: 'Prune',
				phrase: 'PRUNE',
				danger: true,
			}
			this.pendingAction = () => this.startJob('docker-cleanup', {}, 'job')
		},
		askBackup() {
			this.confirm = {
				open: true,
				title: 'Run backup',
				message: 'Run the allowlisted backup script now? This can take several minutes.',
				confirmLabel: 'Run backup',
				phrase: '',
				danger: false,
			}
			this.pendingAction = () => this.runBackup()
		},
		askBackupDelete(name) {
			this.confirm = {
				open: true,
				title: 'Delete backup',
				message: `Permanently delete ${name}?`,
				confirmLabel: 'Delete',
				phrase: 'DELETE',
				danger: true,
			}
			this.pendingAction = () => this.mutate(
				post('/tower/backup/delete', { file: name }),
				`Deleted ${name}`,
				() => this.poller.refresh('backup'),
			)
		},
		askCronSave() {
			this.confirm = {
				open: true,
				title: 'Save root crontab',
				message: 'Replace the root crontab with the edited text? A backup is kept under /ops/state/cron-backups.',
				confirmLabel: 'Save',
				phrase: 'CRON',
				danger: true,
			}
			this.pendingAction = () => this.mutate(
				post('/tower/cron', { crontab: this.cronDraft }),
				'Crontab saved',
				() => this.loadCron(),
			)
		},
		askOllamaPull() {
			const model = this.ollamaPull.trim()
			if (!model) {
				return
			}
			this.confirm = {
				open: true,
				title: 'Pull Ollama model',
				message: `Pull ${model}?`,
				confirmLabel: 'Pull',
				phrase: '',
				danger: false,
			}
			this.pendingAction = () => this.startJob('ollama-pull', { model }, 'ollamaJob')
		},
		askOllamaDelete(model) {
			this.confirm = {
				open: true,
				title: 'Delete Ollama model',
				message: `Delete model ${model}?`,
				confirmLabel: 'Delete',
				phrase: 'DELETE',
				danger: true,
			}
			this.pendingAction = () => this.mutate(
				post('/tower/ollama/models', { op: 'delete', model }),
				`Deleted ${model}`,
				() => this.poller.refresh('ollama'),
			)
		},
		async runConfirmed() {
			const action = this.pendingAction
			this.confirm.open = false
			this.pendingAction = null
			if (action) {
				await action()
			}
		},

		async mutate(promise, okMessage, after) {
			try {
				const result = await promise
				if (result && result.ok === true) {
					showSuccess(okMessage)
				} else if (result && result.id) {
					showSuccess(okMessage)
				} else {
					showError(result?.error || result?.stderr || 'Action failed')
				}
			} catch (error) {
				showError(error.message)
			} finally {
				if (after) {
					await after()
				}
			}
		},
		async startJob(kind, body, slot) {
			this.jobBusy = true
			this[slot] = { id: '', kind, status: 'running', log: '' }
			try {
				const job = await runJob(kind, body || {}, (tick) => {
					this[slot] = tick
				})
				this[slot] = job
				if (job.status === 'done') {
					showSuccess(`${kind} finished`)
				} else {
					showError(`${kind} failed (exit ${job.exit})`)
				}
			} catch (error) {
				showError(error.message)
			} finally {
				this.jobBusy = false
				if (kind === 'ollama-pull') {
					await this.poller.refresh('ollama')
				}
				if (kind === 'docker-cleanup') {
					await this.poller.refresh('images')
					await this.poller.refresh('engine')
				}
			}
		},
		runContainer(action, name) {
			const path = `/tower/containers/${encodeURIComponent(name)}/${action}`
			return this.mutate(post(path, {}), `${name}: ${action} done`, () => this.poller.refresh('containers'))
		},
		runStack(action, file) {
			return this.submitOpsJob(`/tower/stacks/${action}`, { file })
		},
		runPull(image) {
			return this.submitOpsJob('/tower/docker/images/pull', { image })
		},
		runBackup() {
			if (!this.backupRunning) {
				return this.submitOpsJob('/tower/backup/run', {})
			}
		},
		async submitOpsJob(path, body) {
			if (this.opsJobSubmitting) {
				return
			}
			this.opsJobSubmitting = true
			try {
				const job = await post(path, body)
				if (job?.ok !== true || !job.id || !LONG_OPS_JOBS.has(job.kind) || job.status !== 'running') {
					throw new Error(job?.error || 'No job confirmation. Check Recent Ops jobs before retrying.')
				}
				if (!this.opsJobs.some(({ id }) => id === job.id)) {
					this.opsJobs = [job, ...this.opsJobs]
				}
				showSuccess('Job accepted. See Recent Ops jobs for status.')
			} catch (error) {
				showError(error.message)
			} finally {
				this.opsJobSubmitting = false
				await this.refresh('opsJobs')
			}
		},
		async loadOpsJobs() {
			if (this.opsJobsLoading) {
				return
			}
			this.opsJobsLoading = true
			const previous = this.opsJobs
			try {
				const result = await get('/tower/jobs')
				if (result?.ok !== true || !Array.isArray(result.jobs)) {
					throw new Error(result?.error || 'No job status received')
				}
				const jobs = result.jobs.filter((job) => LONG_OPS_JOBS.has(job.kind))
				const received = new Set(jobs.map(({ id }) => id))
				// A POST can be acknowledged after this GET started.
				const newJobs = this.opsJobs.filter((job) => !previous.includes(job) && !received.has(job.id))
				this.opsJobs = [...newJobs, ...jobs]
				this.opsJobsError = ''

				const running = new Set(previous.filter((job) => job.status === 'running').map(({ id }) => id))
				const completedKinds = new Set(jobs
					.filter((job) => running.has(job.id) && ['done', 'failed'].includes(job.status))
					.map(({ kind }) => kind))
				const refreshes = []
				if (completedKinds.has('stack-action')) {
					refreshes.push(this.refresh('stacks'), this.refresh('containers'))
				}
				if (completedKinds.has('image-pull')) {
					refreshes.push(this.refresh('images'))
				}
				if (completedKinds.has('backup')) {
					refreshes.push(this.refreshBackup())
				}
				await Promise.all(refreshes)
			} catch (error) {
				this.opsJobsError = `Job status unavailable: ${error.message}`
			} finally {
				this.opsJobsLoading = false
			}
		},
		opsJobStatus(job) {
			if (job.status === 'running') {
				return 'Running'
			}
			if (job.status === 'done') {
				return 'Finished'
			}
			if (job.status === 'failed') {
				return `Failed (exit ${job.exit})`
			}
			return 'Status unavailable'
		},
		async openOpsJobOutput(job) {
			const output = { open: true, title: job.target || job.kind, text: 'Loading…', kind: 'job', follow: false }
			this.stopLogFollow()
			this.logFollow = false
			this.output = output
			try {
				const detail = await get(`/tower/jobs/${encodeURIComponent(job.id)}`)
				if (detail?.ok !== true || detail.id !== job.id) {
					throw new Error(detail?.error || 'No job output received')
				}
				output.text = [detail.error, detail.log].filter(Boolean).join('\n') || 'No output yet.'
			} catch (error) {
				output.text = `Job output unavailable: ${error.message}`
			}
		},
		async setPackageHold(name, hold) {
			await this.mutate(
				post('/tower/packages/hold', { package: name, hold: !!hold }),
				hold ? `Holding ${name}` : `Unheld ${name}`,
				() => this.poller.refresh('packages'),
			)
		},

		async toggleStats(name) {
			if (this.statsOpen[name]) {
				this.$delete(this.statsOpen, name)
				return
			}
			this.$set(this.statsOpen, name, 'Loading…')
			try {
				const data = await get(`/tower/containers/${encodeURIComponent(name)}/stats`)
				this.$set(this.statsOpen, name, this.parseStatsBlob(data.stats || data))
			} catch (error) {
				this.$set(this.statsOpen, name, error.message)
			}
		},
		async toggleSmartAttrs(device) {
			if (this.smartAttrs[device]) {
				this.$delete(this.smartAttrs, device)
				return
			}
			this.$set(this.smartAttrs, device, [])
			try {
				const data = await get('/tower/smart/attributes', { dev: device })
				this.$set(this.smartAttrs, device, data.attributes || [])
			} catch (error) {
				showError(error.message)
				this.$delete(this.smartAttrs, device)
			}
		},

		openRename(name) {
			this.rename = { open: true, from: name, to: name, busy: false }
		},
		async runRename() {
			this.rename.busy = true
			try {
				await this.mutate(
					post(`/tower/containers/${encodeURIComponent(this.rename.from)}/rename`, { name: this.rename.to }),
					`Renamed to ${this.rename.to}`,
					() => this.poller.refresh('containers'),
				)
				this.rename.open = false
			} finally {
				this.rename.busy = false
			}
		},
		openRecreate(name) {
			this.recreate = {
				open: true, name, pull: false, memory: '', cpus: '', restart: '',
				envSet: '', envUnset: '',
			}
		},
		confirmRecreate() {
			this.recreate.open = false
			const body = this.buildRecreateBody()
			this.confirm = {
				open: true,
				title: 'Recreate container',
				message: `Recreate ${this.recreate.name} with the chosen overrides?`,
				confirmLabel: 'Recreate',
				phrase: 'RECREATE',
				danger: true,
			}
			this.pendingAction = () => this.mutate(
				post(`/tower/containers/${encodeURIComponent(this.recreate.name)}/recreate`, body),
				`${this.recreate.name}: recreate done`,
				() => this.poller.refresh('containers'),
			)
		},
		buildRecreateBody() {
			const body = { pull: !!this.recreate.pull }
			const envSet = {}
			for (const line of String(this.recreate.envSet || '').split('\n')) {
				const trimmed = line.trim()
				if (!trimmed || !trimmed.includes('=')) {
					continue
				}
				const idx = trimmed.indexOf('=')
				envSet[trimmed.slice(0, idx)] = trimmed.slice(idx + 1)
			}
			const envUnset = String(this.recreate.envUnset || '').split('\n')
				.map((line) => line.trim()).filter(Boolean)
			if (Object.keys(envSet).length) {
				body.env_set = envSet
			}
			if (envUnset.length) {
				body.env_unset = envUnset
			}
			if (this.recreate.memory.trim()) {
				body.memory = this.recreate.memory.trim()
			}
			if (this.recreate.cpus.trim()) {
				body.cpus = this.recreate.cpus.trim()
			}
			if (this.recreate.restart.trim()) {
				body.restart_policy = this.recreate.restart.trim()
			}
			return body
		},

		openOutput(kind, name, title, text = 'Loading…') {
			this.stopLogFollow()
			this.logFollow = false
			this.output = { open: true, title, text, kind, follow: kind === 'logs', name }
			return this.output
		},
		async loadOutput(output, fetchText) {
			let text
			try {
				text = await fetchText()
			} catch (error) {
				text = error.message
			}
			// Each opening gets its own output object, even for the same container.
			if (this.output === output && output.open) {
				output.text = text
			}
		},
		openLogs(name) {
			return this.loadLogs(this.openOutput('logs', name, `Logs — ${name}`))
		},
		loadLogs(output) {
			return this.loadOutput(output, async () => {
				const data = await get(`/tower/containers/${encodeURIComponent(output.name)}/logs`, { tail: 200 })
				return data.logs || '(empty)'
			})
		},
		stopLogFollow() {
			if (this.logTimer) {
				clearInterval(this.logTimer)
				this.logTimer = null
			}
		},
		closeOutput() {
			this.output.open = false
			this.logFollow = false
			this.stopLogFollow()
		},
		openInspect(name) {
			const output = this.openOutput('inspect', name, `Inspect — ${name}`)
			return this.loadOutput(output, async () => {
				const data = await get(`/tower/containers/${encodeURIComponent(output.name)}/inspect`)
				const inspect = data.inspect || data
				const summary = this.formatInspectSummary(inspect)
				const raw = JSON.stringify(inspect, null, 2)
				return summary ? `${summary}\n\n--- raw JSON ---\n${raw}` : raw
			})
		},
		formatInspectSummary(raw) {
			// `docker inspect` returns a one-element array; the summary reads
			// Config/State/HostConfig, which live on the element, not the array.
			const inspect = Array.isArray(raw) ? raw[0] : raw
			if (!inspect || typeof inspect !== 'object') {
				return ''
			}
			const cfg = inspect.Config || {}
			const host = inspect.HostConfig || {}
			const net = inspect.NetworkSettings || {}
			const state = inspect.State || {}
			const mounts = (inspect.Mounts || []).map((m) => `${m.Source || '?'} → ${m.Destination || '?'}`).slice(0, 8)
			const networks = Object.keys(net.Networks || {})
			const restart = host.RestartPolicy?.Name || '—'
			const envCount = Array.isArray(cfg.Env) ? cfg.Env.length : 0
			const lines = [
				`Image: ${cfg.Image || inspect.Image || '—'}`,
				`Status: ${state.Status || '—'}  Health: ${state.Health?.Status || 'n/a'}`,
				`Restart policy: ${restart}`,
				`Networks: ${networks.join(', ') || '—'}`,
				`Mounts (${(inspect.Mounts || []).length}): ${mounts.join('; ') || '—'}`,
				`Env vars: ${envCount}`,
				`Entrypoint: ${JSON.stringify(cfg.Entrypoint || [])}`,
				`Cmd: ${JSON.stringify(cfg.Cmd || [])}`,
			]
			return lines.join('\n')
		},
		nicLinkUp(nic) {
			// ethtool reports carrier as `link_detected`; the old code read
			// `nic.link`, which never exists, so every NIC chip showed warn.
			const value = nic.link_detected != null ? nic.link_detected : nic.link
			return value === 'yes' || value === true || /^(yes|up)$/i.test(String(value || ''))
		},
		showPreview(row) {
			this.openOutput('preview', '', row.file, row.preview || '')
		},
		inspectVolume(name) {
			const output = this.openOutput('inspect', name, `Volume — ${name}`)
			return this.loadOutput(output, async () => {
				const data = await get('/tower/docker/volumes', { name: output.name })
				return JSON.stringify(data.inspect || data, null, 2)
			})
		},
		inspectNetwork(name) {
			const output = this.openOutput('inspect', name, `Network — ${name}`)
			return this.loadOutput(output, async () => {
				const data = await get('/tower/docker/networks', { name: output.name })
				return JSON.stringify(data.inspect || data, null, 2)
			})
		},

		openExec(name) {
			this.exec = { open: true, name, raw: '["ls","-la"]', out: '', busy: false }
		},
		async runExec() {
			let cmd
			try {
				cmd = JSON.parse(this.exec.raw)
			} catch (error) {
				showError('Command must be a JSON array, e.g. ["ls","-la"]')
				return
			}
			if (!Array.isArray(cmd) || !cmd.length) {
				showError('Command must be a non-empty JSON array')
				return
			}
			this.exec.busy = true
			try {
				const result = await post(`/tower/containers/${encodeURIComponent(this.exec.name)}/exec`, { cmd, timeout: 30 })
				this.exec.out = `${result.stdout || ''}${result.stderr || ''}${result.error ? `\nERR ${result.error}` : ''}`
			} catch (error) {
				this.exec.out = error.message
			} finally {
				this.exec.busy = false
			}
		},

		setContainerStateFilter(id) {
			this.containerStateFilter = id
			try {
				localStorage.setItem('nc-tower-container-state-filter', id)
			} catch (error) {
				/* ignore quota */
			}
		},
		toggleProjectCollapse(project) {
			this.$set(this.collapsedProjects, project, !this.collapsedProjects[project])
			try {
				localStorage.setItem('nc-tower-container-collapse', JSON.stringify(this.collapsedProjects))
			} catch (error) {
				/* ignore quota */
			}
		},
		onProjectHeaderKey(event, project) {
			if (event.repeat || (event.key !== 'Enter' && event.key !== ' ' && event.key !== 'Spacebar')) {
				return
			}
			// A native button also clicks on Enter/Space. Cancel that so the
			// row toggles once. happy-dom does not synthesize the click.
			event.preventDefault()
			this.toggleProjectCollapse(project)
		},
		isProjectCollapsed(project) {
			return !!this.collapsedProjects[project]
		},
		matchStackForProject(project) {
			if (!project || project === '(no project)') {
				return null
			}
			const needle = project.toLowerCase()
			return this.stackRows.find((row) => {
				const file = String(row.file || '').toLowerCase()
				const dir = String(row.dir || '').toLowerCase()
				return file.includes(needle) || dir.includes(needle)
			}) || null
		},
		containerHealthLevel(row) {
			if (row.health === 'healthy') {
				return 'ok'
			}
			if (row.health === 'unhealthy') {
				return 'crit'
			}
			if (row.health === 'starting') {
				return 'warn'
			}
			return 'idle'
		},
		parsePortLinks(ports) {
			if (ports == null || ports === '') {
				return []
			}
			const host = window.location.hostname
			const parts = typeof ports === 'string'
				? ports.split(',').map((part) => part.trim()).filter(Boolean)
				: []
			return parts.map((part) => {
				const match = part.match(/^(\[[^\]]+\]|[^:]+):(\d+)->\d+\/(tcp|udp)$/i)
				if (!match) {
					return { text: part, href: null }
				}
				if (match[3].toLowerCase() !== 'tcp') {
					return { text: part, href: null }
				}
				const bindHost = match[1] === '0.0.0.0' || match[1] === '::' ? host : match[1]
				return { text: `${bindHost}:${match[2]}`, href: `http://${bindHost}:${match[2]}` }
			})
		},
		parseStatsBlob(raw) {
			let stats = raw
			if (typeof stats === 'string') {
				try {
					stats = JSON.parse(stats)
				} catch (error) {
					return { raw: stats, error: true }
				}
			}
			if (!stats || typeof stats !== 'object') {
				return { raw: stats, error: true }
			}
			const cpu = parseFloat(String(stats.CPUPerc || stats.cpu_percent || '').replace('%', ''))
			const mem = parseFloat(String(stats.MemPerc || stats.mem_percent || '').replace('%', ''))
			return {
				raw: stats,
				cpu: Number.isFinite(cpu) ? cpu : null,
				mem: Number.isFinite(mem) ? mem : null,
				memUsage: stats.MemUsage || stats.mem_usage || '',
				net: stats.NetIO || stats.net_io || '',
				block: stats.BlockIO || stats.block_io || '',
			}
		},
		isInboxMonitorActive(monitor) {
			const inWarnings = (this.inbox.active_warnings || []).some((row) => row.monitor === monitor)
			const inCritical = (this.inbox.active_critical || []).some((row) => row.monitor === monitor)
			return inWarnings || inCritical
		},
		askArchiveStale() {
			this.confirm = {
				open: true,
				title: 'Archive stale inbox files',
				message: 'Move resolved inbox files older than 48 hours into archive/?',
				confirmLabel: 'Archive',
				phrase: '',
				danger: false,
			}
			this.pendingAction = () => this.runArchiveStale()
		},
		runArchiveStale() {
			return this.mutate(
				post('/tower/ops-inbox/archive-stale', { max_age_hours: 48 }),
				'Stale inbox files archived',
				() => this.poller.refresh('inbox'),
			)
		},
	},
}
</script>

<style lang="scss" scoped>
.nc-tower-meterrow {
	display: grid;
	grid-template-columns: max-content 1fr max-content 1fr;
	align-items: center;
	gap: 6px 10px;
	margin: 4px 0 10px;
	max-width: 640px;

	&__label {
		color: var(--color-text-maxcontrast);
		font-size: 0.85em;
	}
}

@media (max-width: 720px) {
	.nc-tower-meterrow { grid-template-columns: max-content 1fr; }
}

.nc-tower-jump {
	display: flex;
	flex-wrap: wrap;
	gap: 4px 6px;
	position: sticky;
	top: 0;
	z-index: 5;
	padding: 6px 0;
	margin-bottom: 8px;
	background: var(--color-main-background);
	border-bottom: 1px solid var(--color-border);

	&__link {
		display: inline-flex;
		align-items: center;
		gap: 4px;
		padding: 2px 8px;
		border-radius: var(--border-radius-pill, 999px);
		background: var(--color-background-dark);
		color: var(--color-main-text);
		text-decoration: none;
		font-size: 0.82em;
		white-space: nowrap;

		&:hover { background: var(--color-background-hover); }
	}
}

.nc-tower-cpu-cell,
.nc-tower-life {
	display: flex;
	flex-direction: column;
	gap: 2px;
	align-items: flex-end;
	min-width: 110px;
}

.nc-tower-life { align-items: flex-start; }

.nc-tower-toolbar {
	display: flex;
	align-items: flex-end;
	gap: 8px;
	flex-wrap: wrap;
	margin-bottom: 10px;
	max-width: 640px;
}

.nc-tower-subhead {
	margin: 16px 0 6px;
	font-size: 0.95em;
	color: var(--color-text-maxcontrast);
}

.nc-tower-field-label {
	display: block;
	margin: 10px 0 4px;
	font-size: 0.85em;
	color: var(--color-text-maxcontrast);
}

.nc-tower-textarea {
	width: 100%;
	max-width: 720px;
	font-family: var(--font-face-monospace, monospace);
	font-size: 0.82em;
	padding: 8px;
	border: 1px solid var(--color-border);
	border-radius: var(--border-radius, 4px);
	background: var(--color-main-background);
	color: var(--color-main-text);
	resize: vertical;
}

.nc-tower-stats-panel {
	margin: 10px 0;
	padding: 8px 10px;
	border: 1px solid var(--color-border);
	border-radius: var(--border-radius-large, 8px);
}

.nc-tower-pre {
	margin: 8px 0 0;
	max-height: 220px;
	overflow: auto;
	font-family: var(--font-face-monospace, monospace);
	font-size: 0.78em;
	background: var(--color-background-dark);
	border-radius: var(--border-radius, 4px);
	padding: 8px;
	white-space: pre-wrap;
}

.nc-tower-state {
	text-transform: capitalize;

	&--running { color: var(--color-success); }
	&--exited { color: var(--color-error); }
	&--paused { color: var(--color-warning); }
}

.nc-tower-good { color: var(--color-success); }
.nc-tower-bad { color: var(--color-error); }
.nc-tower-warn-text { color: var(--color-warning); }

.nc-tower-chip--clickable {
	cursor: pointer;
	border: none;
	font: inherit;
}

.nc-tower-chip--active {
	background: var(--color-primary-element);
	color: var(--color-primary-text);
}

.nc-tower-container-group {
	margin: 12px 0;
	border: 1px solid var(--color-border);
	border-radius: var(--border-radius-large, 8px);
	overflow: hidden;

	&__head {
		display: flex;
		align-items: center;
		gap: 8px;
		padding: 8px 10px;
		background: var(--color-background-dark);
		flex-wrap: wrap;
	}

	&__toggle {
		display: flex;
		align-items: center;
		gap: 8px;
		flex: 1 1 auto;
		min-width: 0;
		margin: 0;
		padding: 0;
		border: 0;
		background: transparent;
		color: inherit;
		font: inherit;
		text-align: start;
		cursor: pointer;
	}

	&__stack {
		margin-left: auto;
	}

	&__body {
		padding: 0 4px 4px;
	}
}

.nc-tower-stats-bars {
	display: flex;
	flex-direction: column;
	gap: 8px;
	margin: 8px 0;
}

.nc-tower-stats-bar {
	display: flex;
	align-items: center;
	gap: 8px;
}

.nc-tower-stats-raw {
	margin-top: 6px;
}

.nc-tower-inbox-group {
	margin: 10px 0;
	padding: 8px 10px;
	border: 1px solid var(--color-border);
	border-radius: var(--border-radius, 4px);

	&__head {
		display: flex;
		align-items: center;
		gap: 8px;
		flex-wrap: wrap;
	}

	&__detail {
		margin: 6px 0 0;
	}
}

.nc-tower-ports a {
	color: var(--color-primary-element);
	text-decoration: underline;
}
</style>
