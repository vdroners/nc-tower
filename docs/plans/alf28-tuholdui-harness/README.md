# alf28-tuholdui harness (mock data only)

Rebuild: `HARNESS_OUT=/tmp/h npx webpack --mode development --config docs/plans/alf28-tuholdui-harness/webpack.harness.config.js`,
write an index.html loading harness.js, then `google-chrome --headless --allow-file-access-from-files --screenshot=... file:///tmp/h/index.html`.
`@nextcloud/axios` is aliased to `mock-axios.js`, so no network and no live data. The real `App.vue` + `Work.vue` + `HeldMergeBatches.vue` render.
