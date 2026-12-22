TFS-17 filters-repo-chip.png: render of the SHIPPED DispatchBoard.vue (with DispatchFilters.vue)
mounted with mock board data (nine slices, repo alfred/nc-tower) at ?repo=nc-tower: one repo chip
selected, "showing 4 of 9". Not a live board.
How: render-filters.spec.js (this directory) copied to src/__tests__/, run under vitest/happy-dom
with TFS17_OUT=<dir>, then google-chrome --headless --window-size=1400,700 --screenshot. Copy deleted afterwards.
