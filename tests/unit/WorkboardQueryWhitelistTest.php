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

	echo "---\n$pass passed, $fail failed\n";
	exit($fail === 0 ? 0 : 1);
}
