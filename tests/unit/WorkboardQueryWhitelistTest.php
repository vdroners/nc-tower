<?php

declare(strict_types=1);

/**
 * Standalone exercise for TowerController::workboardQuery (WP-D5).
 *
 * The Work page may only send ?view=, and for view=pipeline also stage, limit
 * and cursor. Anything else is refused with null (the controller answers 400)
 * and nothing the client sends is forwarded raw to the sidecar.
 *
 * Run: php tests/unit/WorkboardQueryWhitelistTest.php
 */

namespace OCP\AppFramework {
	class Controller {
		public function __construct(string $appName, $request) {
		}
	}
}

namespace {
	use OCA\NcTower\Controller\TowerController;

	require_once __DIR__ . '/../../lib/Controller/TowerController.php';

	$fail = 0;
	$pass = 0;

	function check(string $name, bool $ok): void {
		global $fail, $pass;
		if ($ok) {
			$pass++;
			echo "PASS $name\n";
		} else {
			$fail++;
			echo "FAIL $name\n";
		}
	}

	check('no params: full document, empty query', TowerController::workboardQuery([]) === '');
	foreach (['summary', 'freeroute', 'queue', 'ship', 'digest', 'accounts'] as $v) {
		check("view=$v passes", TowerController::workboardQuery(['view' => $v]) === "?view=$v");
	}
	check('unknown view refused', TowerController::workboardQuery(['view' => 'everything']) === null);
	check('empty view refused', TowerController::workboardQuery(['view' => '']) === null);
	check('array view refused', TowerController::workboardQuery(['view' => ['summary']]) === null);
	check('path-ish view refused', TowerController::workboardQuery(['view' => '../state']) === null);
	check('unknown key refused', TowerController::workboardQuery(['view' => 'summary', 'x' => '1']) === null);
	check('stage without view refused', TowerController::workboardQuery(['stage' => 'failed']) === null);
	check('stage on a non-pipeline view refused',
		TowerController::workboardQuery(['view' => 'summary', 'stage' => 'failed']) === null);
	check('pipeline plain', TowerController::workboardQuery(['view' => 'pipeline']) === '?view=pipeline');
	check('pipeline with stage limit cursor',
		TowerController::workboardQuery(['view' => 'pipeline', 'stage' => 'failed', 'limit' => '50', 'cursor' => '100'])
			=== '?view=pipeline&stage=failed&limit=50&cursor=100');
	check('pipeline stage with injection refused',
		TowerController::workboardQuery(['view' => 'pipeline', 'stage' => 'a&view=x']) === null);
	check('pipeline limit 0 refused', TowerController::workboardQuery(['view' => 'pipeline', 'limit' => '0']) === null);
	check('pipeline limit 501 refused', TowerController::workboardQuery(['view' => 'pipeline', 'limit' => '501']) === null);
	check('pipeline negative cursor refused',
		TowerController::workboardQuery(['view' => 'pipeline', 'cursor' => '-1']) === null);
	check('pipeline non-numeric limit refused',
		TowerController::workboardQuery(['view' => 'pipeline', 'limit' => '5x']) === null);

	check('stage with trailing newline refused',
		TowerController::workboardQuery(['view' => 'pipeline', 'stage' => "gate\n"]) === null);
	check('limit with trailing newline refused',
		TowerController::workboardQuery(['view' => 'pipeline', 'limit' => "5\n"]) === null);
	check('repeated view key detected on the raw query',
		TowerController::workboardRepeatedKey('view=pipeline&view=summary') === true);
	check('repeated key via array syntax detected', TowerController::workboardRepeatedKey('view[]=a&view=b') === true);
	check('repeated encoded key detected', TowerController::workboardRepeatedKey('view=a&vi%65w=b') === true);
	check('distinct keys are not repeats',
		TowerController::workboardRepeatedKey('view=pipeline&stage=gate&limit=5') === false);
	check('empty raw query is not a repeat', TowerController::workboardRepeatedKey('') === false);

	$src = (string) file_get_contents(__DIR__ . '/../../lib/Controller/TowerController.php');
	check('source: If-None-Match is passed to the sidecar',
		strpos($src, "getHeader('If-None-Match')") !== false && strpos($src, "'If-None-Match: '") !== false);
	check('source: ETag comes back and 304 is handled',
		strpos($src, "addHeader('ETag'") !== false && strpos($src, '$code === 304') !== false);
	check('source: every incoming param reaches the whitelist (unknown key is a 400)',
		strpos($src, 'getParams()') !== false && strpos($src, 'WORKBOARD_QUERY_KEYS as $key') === false);
	check('empty stage refused', TowerController::workboardQuery(['view' => 'pipeline', 'stage' => '']) === null);
	check('source: no optional service param seam (trap 70)',
		strpos($src, '?TowerController $') === false);

	// TFS-15. The four dispatch checks. The unsliced GET forwards the sidecar
	// document, so a query key named dispatch is not a view and is refused.
	$tail = 'TAILMARKER-END-OF-NOTE';
	$note = substr(str_repeat('gate is waiting ', 400), 0, 5000 - strlen($tail)) . $tail;
	$out = TowerController::whitelistDispatch([
		'prompt' => 'do not forward',
		'read_at' => 1765000000,
		'read' => true,
		'slices' => [[
			'id' => 'nc-tower-tfs-15',
			'column' => 'review',
			'step' => ['name' => 'review', 'round' => 2, 'label' => 'Review r2', 'prompt' => 'no'],
			'round' => 2,
			'waiting' => ['kind' => 'grant', 'text' => 'awaiting Sarge grant'],
			'priority' => 'front',
			'repo' => 'nc-tower',
			'branch' => 'feat/nc-tower-tfs-15-free',
			'chain' => 'tfs',
			'land' => ['state' => 'awaiting_sarge_grant', 'allow_sensitive_land' => true, 'prompt' => 'no'],
			'free_rescue' => ['id' => 'ftq-1', 'at' => '2026-12-14 09:00:00', 'why' => 'replan failed'],
			'self_review' => false,
			'queue_pos' => ['pos' => 2, 'of' => 9],
			'prompt' => 'do not copy the row body',
		]],
		'landed' => ['read' => true, 'items' => [[
			'slice' => 'older', 'outcome' => 'landed', 'note' => $note, 'prompt' => 'no',
		]], 'count' => 1, 'truncated' => false],
		'alerts' => ['read' => true, 'items' => [[
			'slice' => 'other', 'text' => 'see sk-FAKEFAKEFAKE1234 now', 'prompt' => 'no',
		]]],
		'needs_sarge' => ['read' => false, 'items' => null],
	]);
	check('dispatch unknown key is dropped',
		!array_key_exists('prompt', $out)
		&& !array_key_exists('prompt', $out['slices'][0])
		&& !array_key_exists('prompt', $out['slices'][0]['step'])
		&& !array_key_exists('prompt', $out['slices'][0]['land'])
		&& !array_key_exists('prompt', $out['landed']['items'][0])
		&& !array_key_exists('prompt', $out['alerts']['items'][0]));
	$kept = $out['landed']['items'][0]['note'];
	check('dispatch 5000-character note is cut',
		strlen($note) === 5000 && $kept === substr($note, 0, 120) && strpos($kept, $tail) === false);
	$masked = $out['alerts']['items'][0]['text'];
	check('dispatch key-shaped value is masked',
		strpos($masked, '[MASKED]') !== false && strpos($masked, 'sk-FAKE') === false && str_starts_with($masked, 'see '));
	$row = $out['slices'][0];
	check('dispatch known slice fields survive',
		$row['id'] === 'nc-tower-tfs-15'
		&& $row['column'] === 'review'
		&& $row['step']['name'] === 'review'
		&& $row['step']['round'] === 2
		&& $row['step']['label'] === 'Review r2'
		&& !array_key_exists('prompt', $row['step'])
		&& $row['round'] === 2
		&& $row['waiting'] === ['kind' => 'grant', 'text' => 'awaiting Sarge grant']
		&& $row['priority'] === 'front'
		&& $row['repo'] === 'nc-tower'
		&& $row['branch'] === 'feat/nc-tower-tfs-15-free'
		&& $row['free_rescue'] === ['id' => 'ftq-1', 'at' => '2026-12-14 09:00:00', 'why' => 'replan failed']
		&& $row['self_review'] === false
		&& $row['queue_pos'] === ['pos' => 2, 'of' => 9]
		&& $row['land']['state'] === 'awaiting_sarge_grant'
		&& $row['land']['allow_sensitive_land'] === true
		&& $out['read_at'] === 1765000000
		&& $out['read'] === true
		&& $out['needs_sarge'] === ['read' => false, 'items' => null]);
	$items = [];
	for ($i = 0; $i < 60; $i++) {
		$items[] = ['slice' => sprintf('s%02d', $i), 'prompt' => 'no'];
	}
	$capped = TowerController::whitelistDispatch(['landed' => ['read' => true, 'items' => $items, 'truncated' => false, 'count' => 60]]);
	check('dispatch landed list is capped at 50',
		count($capped['landed']['items']) === 50 && $capped['landed']['truncated'] === true && $capped['landed']['count'] === 60);
	check('dispatch null list stays null',
		TowerController::whitelistDispatch(['slices' => null, 'landed' => null]) === ['slices' => null, 'landed' => null]);
	check('dispatch query key is not a view',
		TowerController::workboardQuery(['dispatch' => '1']) === null
		&& TowerController::workboardQuery([]) === '');
	check('PHP does not read the queue file',
		strpos($src, 'queue.json') === false && strpos($src, 'claude-jobs') === false);
	$routes = (string) file_get_contents(__DIR__ . '/../../appinfo/routes.php');
	check('no new dispatch route; existing workboard GET remains',
		strpos($routes, 'dispatch') === false && strpos($routes, "'url' => '/tower/workboard'") !== false);

	echo "---\n$pass passed, $fail failed\n";
	exit($fail === 0 ? 0 : 1);
}
