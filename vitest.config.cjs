const path = require('path')

/**
 * @param {string} name module to resolve
 * @param {*} fallback value to use when the module is not installed
 * @return {*} the module exports, or the fallback
 */
function optional(name, fallback) {
	try {
		return require(name)
	} catch (error) {
		return fallback
	}
}

// Every top-level require used to abort the whole vitest run when the
// checkout has no node_modules ("Cannot find module 'vitest/config'")
// before a single spec could load. Resolve each one lazily instead: the SFC
// plugin warns and skips when Vue's compiler is absent, and specs that want
// a DOM check for it themselves.
//
// vitest's defineConfig only returns its argument, so the fallback is
// behaviour-identical and keeps this config loadable on a bare checkout.
const { defineConfig } = optional('vitest/config', { defineConfig: (config) => config })
const sfcCompiler = optional('vue/compiler-sfc', null)
const sass = optional('sass', null)

// The SFC block parser (parseComponent) does not pass HTML unary-tag maps
// into its HTML parser, so a void <img> inside a template is reported as
// "has no matching end tag". The template compiler itself knows those tags.
// vue-loader ignores the warning; this test plugin must too.
const VOID_HTML = new Set([
	'area', 'base', 'br', 'col', 'embed', 'frame', 'hr', 'img', 'input',
	'isindex', 'keygen', 'link', 'meta', 'param', 'source', 'track', 'wbr',
])

/**
 * @param {Array<string|object>} errors SFC parse errors
 * @return {string[]} messages that are real failures
 */
function fatalSfcErrors(errors) {
	const fatal = []
	for (const error of errors || []) {
		const msg = typeof error === 'string' ? error : (error && error.msg) || String(error)
		const match = msg.match(/^tag <([^>]+)> has no matching end tag\.$/)
		if (match && VOID_HTML.has(match[1].toLowerCase())) {
			continue
		}
		fatal.push(msg)
	}
	return fatal
}

/**
 * Vue 2.7 SFC transform for vitest.
 *
 * The worktree must not npm-install (node_modules is the live checkout).
 * Vue 2.7's own compiler is already there, so mount tests can import .vue
 * files without adding @vitejs/plugin-vue2. Production builds still go
 * through webpack and vue-loader; this plugin is the test runner only.
 */
function vue2Sfc() {
	return {
		name: 'nc-tower-vue2-sfc',
		transform(source, id) {
			const filename = id.split('?')[0]
			if (!filename.endsWith('.vue') || id.includes('?')) {
				return null
			}
			if (!sfcCompiler || !sass) {
				// No vue/compiler-sfc (or sass) here: say so once and let the
				// import fail naturally instead of half-compiling an SFC.
				const missing = sfcCompiler ? 'sass' : 'vue/compiler-sfc'
				this.warn(`nc-tower-vue2-sfc: skipping ${filename}: ${missing} is not installed`)
				return null
			}
			const { parse, compileTemplate, rewriteDefault } = sfcCompiler
			const descriptor = parse({ source, filename, sourceMap: false })
			const fatal = fatalSfcErrors(descriptor.errors)
			if (fatal.length) {
				this.error(fatal.join('\n'))
			}
			const script = descriptor.script && descriptor.script.content
				? rewriteDefault(descriptor.script.content, '__script')
				: 'const __script = {}'
			let renderBlock = 'var render = function () { return null }\nvar staticRenderFns = []\n'
			if (descriptor.template) {
				const compiled = compileTemplate({
					source: descriptor.template.content,
					filename,
					prettify: false,
					compilerOptions: { whitespace: 'condense' },
				})
				if (compiled.errors && compiled.errors.length) {
					const text = compiled.errors.map((error) => (error && error.msg) || String(error)).join('\n')
					this.error(text)
				}
				renderBlock = compiled.code
			}
			const css = compileStyles(descriptor, filename)
			const styleInject = css
				? `if (typeof document !== 'undefined') {\n`
					+ `  var styleId = ${JSON.stringify('nc-tower-sfc-' + filename)}\n`
					+ `  var styleEl = document.getElementById(styleId)\n`
					+ `  if (!styleEl) {\n`
					+ `    styleEl = document.createElement('style')\n`
					+ `    styleEl.id = styleId\n`
					+ `    document.head.appendChild(styleEl)\n`
					+ `  }\n`
					+ `  styleEl.textContent = ${JSON.stringify(css)}\n`
					+ `}\n`
				: ''
			const code = `${script}\n${renderBlock}\n__script.render = render\n__script.staticRenderFns = staticRenderFns\n${styleInject}export default __script\n`
			return { code, map: null }
		},
	}
}

/**
 * @param {object} descriptor SFC descriptor
 * @param {string} filename the .vue file, so @use resolves relative to it
 * @return {string} plain CSS, empty when the component has no styles
 */
function compileStyles(descriptor, filename) {
	const chunks = []
	for (const style of descriptor.styles || []) {
		const content = style.content || ''
		if (!content.trim()) {
			continue
		}
		if (style.lang === 'scss' || style.lang === 'sass') {
			const result = sass.compileString(content, {
				syntax: style.lang === 'sass' ? 'indented' : 'scss',
				loadPaths: [path.dirname(filename)],
			})
			chunks.push(String(result.css))
		} else {
			chunks.push(content)
		}
	}
	return chunks.join('\n')
}

/**
 * happy-dom when the package is installed, node when it is not: a bare
 * checkout still loads the config and runs every spec that needs no DOM.
 *
 * @return {string} the vitest environment name
 */
function environment() {
	try {
		require.resolve('happy-dom')
		return 'happy-dom'
	} catch (error) {
		return 'node'
	}
}

// Mirrors nc-print's setup so the estate has one test story: happy-dom for
// every spec, specs under src/__tests__/, `npm run test` to run them.
module.exports = defineConfig({
	plugins: [vue2Sfc()],
	test: {
		environment: environment(),
		include: ['src/__tests__/**/*.spec.js'],
		clearMocks: true,
		// @nextcloud/vue ships ESM that imports .css. Node cannot load that
		// while the package stays external, so Vite has to transform it.
		server: {
			deps: {
				inline: [/@nextcloud\//],
			},
		},
	},
	resolve: {
		alias: {
			'@': path.resolve(__dirname, 'src'),
		},
	},
})
