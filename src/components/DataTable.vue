<template>
	<div class="nc-tower-table-wrap">
		<!-- Card mode (<=720px) hides the thead, so the only sort affordance
		     would vanish. This compact control is shown only there. -->
		<div v-if="sortableColumns.length" class="nc-tower-table__cardsort">
			<label>
				Sort
				<select :value="sortKey" @change="setSort($event.target.value)">
					<option v-for="col in sortableColumns" :key="col.key" :value="col.key">{{ col.label }}</option>
				</select>
			</label>
			<button type="button" class="nc-tower-table__cardsort-dir" :aria-label="sortAsc ? 'Ascending' : 'Descending'" @click="sortAsc = !sortAsc">
				<NcTowerIcon :name="sortAsc ? 'chevron-up' : 'chevron-down'" :size="16" />
			</button>
		</div>
		<table class="nc-tower-table">
			<thead>
				<tr>
					<th v-for="col in columns"
						:key="col.key"
						:class="[`is-${col.align || 'start'}`, { 'is-sortable': col.sortable !== false }]"
						:style="col.width ? { width: col.width } : null"
						scope="col"
						:tabindex="col.sortable === false ? null : 0"
						:role="col.sortable === false ? null : 'button'"
						:aria-sort="sortKey === col.key ? (sortAsc ? 'ascending' : 'descending') : null"
						@click="col.sortable === false ? null : toggleSort(col.key)"
						@keydown.enter.prevent="col.sortable === false ? null : toggleSort(col.key)"
						@keydown.space.prevent="col.sortable === false ? null : toggleSort(col.key)">
						{{ col.label }}
						<NcTowerIcon v-if="sortKey === col.key"
							:name="sortAsc ? 'chevron-up' : 'chevron-down'"
							:size="14"
							class="nc-tower-table__caret" />
					</th>
				</tr>
			</thead>
			<tbody>
				<tr v-for="(row, index) in sorted" :key="rowKey ? row[rowKey] : index">
					<td v-for="col in columns"
						:key="col.key"
						:data-label="col.label"
						:class="[`is-${col.align || 'start'}`, { 'is-mono': col.mono }]">
						<slot :name="`cell-${col.key}`" :row="row" :value="row[col.key]">
							{{ display(row[col.key]) }}
						</slot>
					</td>
				</tr>
				<tr v-if="loading && !sorted.length">
					<td :colspan="columns.length" class="nc-tower-table__empty">Loading…</td>
				</tr>
				<tr v-else-if="!sorted.length">
					<td :colspan="columns.length" class="nc-tower-table__empty">{{ emptyText }}</td>
				</tr>
			</tbody>
		</table>
	</div>
</template>

<script>
import NcTowerIcon from './NcTowerIcon.vue'

/**
 * Sort weight of one character in a non-digit run, as dpkg orders them:
 * "~" before everything (even the end of the string), then the end, then
 * letters, then every other character.
 *
 * @param {string|undefined} ch one character, or undefined past the end
 * @return {number} weight
 */
function charWeight(ch) {
	if (ch === undefined) return 0
	if (ch === '~') return -1
	if (/[A-Za-z]/.test(ch)) return ch.charCodeAt(0)
	return ch.charCodeAt(0) + 256
}

/**
 * Compare two digit runs as exact non-negative integers ("" counts as 0).
 * No Number() conversion, so long runs never lose precision.
 *
 * @param {string} a digits
 * @param {string} b digits
 * @return {number} negative when a is smaller
 */
function compareDigits(a, b) {
	const x = a.replace(/^0+/, '')
	const y = b.replace(/^0+/, '')
	if (x.length !== y.length) return x.length - y.length
	return x < y ? -1 : x > y ? 1 : 0
}

/**
 * dpkg's version-part compare: walk both strings as alternating runs of
 * non-digits and digits. Non-digit runs compare character by character by
 * charWeight(); digit runs compare as integers. Every value maps to the
 * same kind of run sequence, so this is a consistent (transitive) order for
 * any input, including apt strings such as "9.2p1", "2024b", "14+dfsg"
 * or "1~deb12u1". It also gives "beta.2" < "beta.10", "alpha" < "alpha.1"
 * and "alpha.1" < "alpha.beta" (a number before letters).
 *
 * @param {string} a version part
 * @param {string} b version part
 * @return {number} negative when a sorts before b
 */
function compareRuns(a, b) {
	let i = 0
	let j = 0
	while (i < a.length || j < b.length) {
		while ((i < a.length && !/\d/.test(a[i])) || (j < b.length && !/\d/.test(b[j]))) {
			const ca = i < a.length && !/\d/.test(a[i]) ? a[i] : undefined
			const cb = j < b.length && !/\d/.test(b[j]) ? b[j] : undefined
			const diff = charWeight(ca) - charWeight(cb)
			if (diff !== 0) return diff
			if (ca !== undefined) i++
			if (cb !== undefined) j++
		}
		let da = ''
		let db = ''
		while (i < a.length && /\d/.test(a[i])) da += a[i++]
		while (j < b.length && /\d/.test(b[j])) db += b[j++]
		const diff = compareDigits(da, db)
		if (diff !== 0) return diff
	}
	return 0
}

/**
 * Compare version strings: dotted versions with an optional "-prerelease"
 * suffix (semver) and Debian package versions ("1:1.2.13.dfsg-1",
 * "2.36-9+deb12u9"). The order is total, so a sort gives the same result
 * whatever order the rows arrive in:
 *
 * 1. an optional numeric "N:" epoch, compared as a number (none counts as 0);
 * 2. the core before the first "-", by compareRuns(), so "1.2.2" < "1.2.10";
 * 3. a bare release before any suffix of the same core (tower shows
 *    candidate builds as newer), then the suffixes by compareRuns();
 * 4. the raw cell text, so values that only tie by rule ("1.01" vs "1.1",
 *    "v1.2" vs "1.2") still have one fixed order.
 *
 * A leading "v" is ignored.
 *
 * @param {string} left version string
 * @param {string} right version string
 * @return {number} negative when left sorts before right
 */
function compareVersion(left, right) {
	const parse = (v) => {
		const text = String(v ?? '').trim().replace(/^v/, '')
		const epochMatch = /^(\d+):(.*)$/.exec(text)
		const epoch = epochMatch ? epochMatch[1] : ''
		const rest = epochMatch ? epochMatch[2] : text
		const i = rest.indexOf('-')
		return {
			epoch,
			core: i < 0 ? rest : rest.slice(0, i),
			pre: i < 0 ? null : rest.slice(i + 1),
			raw: String(v ?? ''),
		}
	}
	const a = parse(left)
	const b = parse(right)
	const byEpoch = compareDigits(a.epoch, b.epoch)
	if (byEpoch !== 0) return byEpoch
	const byCore = compareRuns(a.core, b.core)
	if (byCore !== 0) return byCore
	if (a.pre === null && b.pre !== null) return -1
	if (a.pre !== null && b.pre === null) return 1
	if (a.pre !== null) {
		const byPre = compareRuns(a.pre, b.pre)
		if (byPre !== 0) return byPre
	}
	if (a.raw === b.raw) return 0
	return a.raw < b.raw ? -1 : 1
}

/**
 * A string that can only be a version: dotted digits with at least three
 * segments, a "v" prefix, or a "-prerelease" suffix. "1.2.3", "v1.2" and
 * "1.2-rc.1" qualify; "0.5" and "1.11" do not, since they read as decimals.
 *
 * @param {string} text cell value as text
 * @return {boolean} true when the value is unambiguously a version
 */
function isUnambiguousVersion(text) {
	const match = /^(v?)\d+((?:\.\d+)+)(-[0-9A-Za-z.-]+)?$/.exec(text)
	if (!match) {
		return false
	}
	const [, prefix, dotted, pre] = match
	const dots = dotted.length - dotted.replace(/\./g, '').length
	return prefix === 'v' || pre !== undefined || dots >= 2
}

/**
 * Compare two cell values for sorting.
 *
 * Plain numbers and plain strings keep their old behaviour, but three shapes
 * that used to fall through to a string compare are now compared properly:
 *
 * - dotted version strings ("1.10.0" vs "1.2.0"): compared segment by
 *   segment, numerically when both segments are numeric ("1.10.0" > "1.2.0").
 *   A prerelease suffix ("-rc.1") sorts after the bare release of the same
 *   version, matching how the tower lists candidate builds as newer.
 *   Only unambiguous versions qualify here: three or more segments, a "v"
 *   prefix, or a prerelease suffix. A two-part string such as "0.5" or
 *   "1.11" is just as likely a decimal (CPU %, watts), so untyped columns
 *   keep comparing it as a number. Columns that hold two-part versions must
 *   declare sortType: 'version'. JS numbers never take the version path.
 * - ISO-8601 timestamps with a zone offset ("2026-12-02T11:02:03+00:00"):
 *   compared as instants (Date.parse), so a later clock time on an earlier
 *   day no longer wins over string order.
 * - mixed/garbage values fall back to string compare, as before.
 *
 * @param {*} a
 * @param {*} b
 * @return {number} negative when a sorts before b
 */
function compareCell(a, b) {
	const sa = String(a ?? '')
	const sb = String(b ?? '')

	if (typeof a !== 'number' && typeof b !== 'number' && isUnambiguousVersion(sa) && isUnambiguousVersion(sb)) {
		return compareVersion(sa, sb)
	}

	const ta = Date.parse(sa)
	const tb = Date.parse(sb)
	if (!Number.isNaN(ta) && !Number.isNaN(tb) && /\d{4}-\d{2}-\d{2}T/.test(sa) && /\d{4}-\d{2}-\d{2}T/.test(sb)) {
		return ta - tb
	}

	const fa = parseFloat(sa)
	const fb = parseFloat(sb)
	if (!Number.isNaN(fa) && !Number.isNaN(fb)) {
		return fa - fb
	}

	return sa.localeCompare(sb)
}

/**
 * Typed comparators for table columns. The default "auto" keeps the historic
 * behaviour (numeric when both sides parse as a decimal prefix, string
 * otherwise), which is what plain text columns want but wrong for values that
 * merely start with digits.
 *
 * - version: 1.9 < 1.10, semver prereleases and Debian/apt versions
 *            (compareVersion: a total order, so input order never matters)
 * - epoch:   raw seconds, millis, or an ISO timestamp. Two dates in one year
 *            still order by the instant, not by the shared year prefix.
 * - ip:      dotted-quad octet by octet, so 10.0.0.9 < 10.0.0.10
 * - bytes:   "521.91 GB" sorts by the real byte count, not the leading digits
 */
const IPV4_RE = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?:\/\d+)?$/
const BYTE_UNITS = { B: 1, KB: 1024, MB: 1024 ** 2, GB: 1024 ** 3, TB: 1024 ** 4, PB: 1024 ** 5 }

/**
 * @param {string} value dotted-quad address, possibly with a prefix length
 * @return {number[]|null} the four octets, or null when not an IPv4 address
 */
function ipOctets(value) {
	const match = IPV4_RE.exec(String(value ?? '').trim())
	return match ? match.slice(1, 5).map(Number) : null
}

/**
 * @param {string} value human size such as "521.91 GB"
 * @return {number|null} the byte count, or null when not a size
 */
function byteValue(value) {
	const match = /^([\d.]+)\s*([KMGTPE]?i?B)$/i.exec(String(value ?? '').trim())
	if (!match) {
		return null
	}
	const unit = match[2].toUpperCase().replace('I', '')
	return Number(match[1]) * (BYTE_UNITS[unit] ?? 1)
}

/**
 * Log lines store ISO timestamps ("2026-01-15T08:00:00+00:00"). Session
 * rows store epoch seconds. Both have to compare as instants. A bare
 * Number() of an ISO string is NaN, and parseFloat of one is only the year.
 *
 * @param {unknown} value epoch seconds, epoch millis, or an ISO timestamp
 * @return {number|null} a number on that value's own scale, or null
 */
function epochValue(value) {
	if (typeof value === 'number') {
		return Number.isFinite(value) ? value : null
	}
	if (value == null || value === '') {
		return null
	}
	const text = String(value).trim()
	if (/^-?\d+(?:\.\d+)?$/.test(text)) {
		return Number(text)
	}
	const parsed = Date.parse(text)
	return Number.isNaN(parsed) ? null : parsed
}

const comparators = {
	auto(left, right) {
		return compareCell(left, right)
	},
	version(left, right) {
		return compareVersion(left, right)
	},
	epoch(left, right) {
		const a = epochValue(left)
		const b = epochValue(right)
		if (a != null && b != null) {
			return a - b
		}
		return String(left ?? '').localeCompare(String(right ?? ''))
	},
	ip(left, right) {
		const a = ipOctets(left)
		const b = ipOctets(right)
		if (a && b) {
			for (let i = 0; i < 4; i++) {
				if (a[i] !== b[i]) return a[i] - b[i]
			}
			return 0
		}
		// Fall back to text so mixed columns still order deterministically.
		return String(left ?? '').localeCompare(String(right ?? ''))
	},
	bytes(left, right) {
		const a = byteValue(left)
		const b = byteValue(right)
		if (a != null && b != null) {
			return a - b
		}
		return String(left ?? '').localeCompare(String(right ?? ''))
	},
}

/**
 * One markup, two layouts: a real table on desktop, and below 720 px each row
 * reflows into a stacked card with the column label rendered from data-label.
 * Duplicating the markup per breakpoint is what makes responsive tables rot.
 */
export default {
	name: 'DataTable',
	components: { NcTowerIcon },
	props: {
		columns: {
			type: Array,
			required: true,
		},
		rows: {
			type: Array,
			default: () => [],
		},
		rowKey: {
			type: String,
			default: '',
		},
		emptyText: {
			type: String,
			default: 'Nothing to show',
		},
		/** Show a "Loading…" row instead of emptyText until the first fetch lands,
		 * so a slow link doesn't flash a misleading "No containers". */
		loading: {
			type: Boolean,
			default: false,
		},
		defaultSort: {
			type: String,
			default: '',
		},
		/** Start the default sort descending — "top N by CPU" is not ascending. */
		defaultDesc: {
			type: Boolean,
			default: false,
		},
	},
	data() {
		return {
			sortKey: this.defaultSort,
			sortAsc: !this.defaultDesc,
		}
	},
	computed: {
		sortableColumns() {
			return this.columns.filter((col) => col.sortable !== false && col.label)
		},
		sorted() {
			if (!this.sortKey) {
				return this.rows
			}
			// A column may sort on a companion field: "521.91 GB" and "66.59 MB"
			// do not compare as strings, so used sorts on used_bytes.
			const col = this.columns.find((c) => c.key === this.sortKey)
			const key = col?.sortBy || this.sortKey
			const compare = comparators[col?.sortType || 'auto']
			const direction = this.sortAsc ? 1 : -1
			return [...this.rows].sort((a, b) => compare(a[key], b[key]) * direction)
		},
	},
	methods: {
		setSort(key) {
			this.sortKey = key
		},
		toggleSort(key) {
			if (this.sortKey === key) {
				this.sortAsc = !this.sortAsc
			} else {
				this.sortKey = key
				this.sortAsc = true
			}
		},
		display(value) {
			if (value == null || value === '') {
				return '—'
			}
			return value
		},
	},
}
</script>

<style lang="scss" scoped>
.nc-tower-table-wrap {
	overflow-x: auto;
}

// Desktop keeps the sortable header; the card-mode control only appears once
// the header is hidden at the 720px breakpoint below.
.nc-tower-table__cardsort {
	display: none;
	align-items: center;
	gap: 8px;
	margin-bottom: 8px;
	font-size: 0.85em;
	color: var(--color-text-maxcontrast);

	select { max-width: 60%; }

	&-dir {
		border: 1px solid var(--color-border);
		background: var(--color-main-background);
		border-radius: var(--border-radius, 4px);
		cursor: pointer;
		min-width: 32px;
		min-height: 32px;
	}
}

.nc-tower-table {
	width: 100%;
	border-collapse: collapse;
	font-size: 0.9em;

	th, td {
		text-align: start;
		padding: 6px 8px;
		border-bottom: 1px solid var(--color-border);
		vertical-align: middle;
	}

	th {
		position: sticky;
		top: 0;
		z-index: 1;
		background: var(--color-main-background);
		color: var(--color-text-maxcontrast);
		font-weight: 600;
		white-space: nowrap;

		&.is-sortable { cursor: pointer; }
		&.is-sortable:hover { color: var(--color-main-text); }
	}

	td.is-mono {
		font-family: var(--font-face-monospace, monospace);
		font-size: 0.92em;
	}

	.is-end { text-align: end; }
	.is-center { text-align: center; }

	&__caret {
		color: var(--color-text-maxcontrast);
	}

	&__empty {
		color: var(--color-text-maxcontrast);
		padding: 16px 8px;
	}
}

// Phone: every row becomes its own card, labels come from data-label.
@media (max-width: 720px) {
	.nc-tower-table__cardsort { display: flex; }

	.nc-tower-table {
		thead { display: none; }

		tr {
			display: block;
			margin-bottom: 10px;
			border: 1px solid var(--color-border);
			border-radius: var(--border-radius-large, 8px);
			padding: 4px 8px;
		}

		td {
			display: flex;
			justify-content: space-between;
			gap: 12px;
			border-bottom: none;
			padding: 4px 0;
			text-align: end;

			&::before {
				content: attr(data-label);
				color: var(--color-text-maxcontrast);
				font-weight: 600;
				text-align: start;
				flex: 0 0 40%;
			}
		}
	}
}
</style>
