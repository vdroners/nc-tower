const path = require('path')
const base = require('/media/4TB/nc-tower/vitest.config.cjs')
module.exports = {
	root: '/tmp/wp-shot',
	plugins: base.plugins,
	resolve: { alias: {
		'@nextcloud/axios': '/tmp/wp-shot/axios-stub.js',
		'@nextcloud/router': '/tmp/wp-shot/router-stub.js',
		'@': '/tmp/wp-shot/src',
	} },
	define: { 'process.env.NODE_ENV': '"production"' },
	build: { outDir: '/tmp/wp-shot/dist', emptyOutDir: true, minify: false, cssCodeSplit: false,
		lib: { entry: '/tmp/wp-shot/main.js', name: 'WP', formats: ['iife'], fileName: () => 'wp.js' } },
}
