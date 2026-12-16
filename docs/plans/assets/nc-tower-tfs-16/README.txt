TFS-16 pipeline.png: render of the SHIPPED DispatchBoard.vue (and SliceCard.vue),
mounted with mock board data (nine slices across all seven columns, one minute old
snapshot, two free_rescue lines). Not a hand-made mock and not a live board.

How: render-pipeline.spec.js (this directory) is copied to src/__tests__/, run under
vitest/happy-dom (it mounts the real component and dumps its DOM plus the component's
compiled styles to an HTML file), then screenshotted with
google-chrome --headless --window-size=1500,560. Only the Nextcloud CSS variables and
the .nc-tower-chip/.nc-tower-muted rules from App.vue are stubbed by hand.
