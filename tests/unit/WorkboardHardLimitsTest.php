<?php

declare(strict_types=1);

/**
 * WP-S1 hard limits at the PHP layer.
 *
 * Reads tests/fixtures/workboard-hard-limits.json, the same table the sidecar
 * (sidecar/test_workboard_s1.py) and the runner (tools/workboard/tests/
 * test_runner_s1.py) read (trap 28). Every forged row must be refused here
 * with the same reason, before anything is forwarded to the sidecar.
 *
 * Run: php tests/unit/WorkboardHardLimitsTest.php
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

	function check(string $name, bool $ok, string $detail = ''): void {
		global $fail, $pass;
		if ($ok) {
			$pass++;
			echo "PASS $name\n";
		} else {
			$fail++;
			echo "FAIL $name" . ($detail !== '' ? " ($detail)" : '') . "\n";
		}
	}

	$fixture = json_decode((string) file_get_contents(__DIR__ . '/../fixtures/workboard-hard-limits.json'), true);
	$now = time();

	function resolveUntil($value, int $now) {
		if (!is_string($value) || $value === '' || $value[0] !== '@') {
			return $value;
		}
		$sign = $value[1] === '+' ? 1 : -1;
		$amount = (int) substr($value, 2, -1) * (substr($value, -1) === 'h' ? 3600 : 60);
		return gmdate('Y-m-d\TH:i:s\Z', $now + $sign * $amount);
	}

	// ---- tables equal the shared fixture ----
	$never = TowerController::WORKBOARD_NEVER_VERBS;
	sort($never, SORT_STRING);
	check('never verbs equal fixture', $never === $fixture['never_verbs']);
	$accounts = TowerController::WORKBOARD_NEVER_ACCOUNTS;
	sort($accounts, SORT_STRING);
	check('never accounts equal fixture', $accounts === $fixture['never_accounts']);
	$retired = TowerController::WORKBOARD_RETIRED_VERBS;
	sort($retired, SORT_STRING);
	check('retired verbs equal fixture', $retired === $fixture['retired_verbs']);
	check('overage accounts equal fixture', TowerController::WORKBOARD_OVERAGE_ACCOUNTS === $fixture['overage_accounts']);
	check('p1 is not an overage account', !in_array('p1', TowerController::WORKBOARD_OVERAGE_ACCOUNTS, true));
	check('text cap equals fixture', TowerController::WORKBOARD_TEXT_MAX === $fixture['text_max']);
	check('overage cap equals fixture', TowerController::WORKBOARD_OVERAGE_MAX_S === $fixture['overage_max_s']);
	$verbsOk = array_keys(TowerController::WORKBOARD_VERBS) == array_keys($fixture['verbs'])
		|| count(array_diff_key(TowerController::WORKBOARD_VERBS, $fixture['verbs'])) === 0;
	foreach ($fixture['verbs'] as $verb => $spec) {
		$php = TowerController::WORKBOARD_VERBS[$verb] ?? null;
		$same = is_array($php) && $php['class'] === $spec['class']
			&& $php['args'] == ($spec['args'] ?: []) && $php['optional'] == ($spec['optional'] ?: []);
		$verbsOk = $verbsOk && $same;
		check("verb $verb matches fixture", $same);
	}
	check('verb set equals fixture', count(TowerController::WORKBOARD_VERBS) === count($fixture['verbs']) && $verbsOk);
	check('no never or retired verb is allowlisted',
		array_intersect(array_keys(TowerController::WORKBOARD_VERBS), array_merge($fixture['never_verbs'], $fixture['retired_verbs'])) === []);

	// ---- every forged row is refused with the fixture reason ----
	foreach ($fixture['forged'] as $row) {
		$body = $row['body'];
		if (is_array($body['args']) && array_key_exists('until', $body['args'])) {
			$body['args']['until'] = resolveUntil($body['args']['until'], $now);
		}
		$got = TowerController::workboardCommandRefusal($body, $now);
		check('POST refused: ' . $row['name'], $got === $row['reason'], 'got ' . var_export($got, true));
	}

	// ---- valid bodies pass to the sidecar ----
	$valid = [
		'ack_problem' => ['item' => 'w5-fu-1'],
		'mark_grade' => ['item' => 'w5-fu-1', 'grade' => 'A'],
		'answer_needs_sarge' => ['id' => 't2078s13681'],
		'stop_job' => ['item' => 'w5-fu-1'],
		'requeue_findings' => ['item' => 'w5-fu-1', 'builder' => 'cursor'],
		'move_builder' => ['row' => 'row-a', 'builder' => 'grok'],
		'pushdeploy_pause' => [],
		'pushdeploy_resume' => [],
		'pushdeploy_run_now' => ['repo' => 'tower', 'mode' => 'push-only'],
		'pushdeploy_clear_flag' => ['flag' => 'pushdeploy-gcs-held'],
		'approve_overage' => ['account' => 'cursor', 'until' => gmdate('Y-m-d\TH:i:s\Z', $now + 43200)],
		'revoke_overage' => ['account' => 'p2'],
		'shorten_overage' => ['account' => 'p2', 'until' => gmdate('Y-m-d\TH:i:s\Z', $now + 3600)],
	];
	check('valid table covers every verb', array_keys($valid) == array_keys(TowerController::WORKBOARD_VERBS));
	foreach ($valid as $verb => $args) {
		$body = ['verb' => $verb, 'args' => $args, 'user' => 'forged', 'idempotency_key' => 'k', 'confirm_text' => '',
			'reason' => str_repeat('r', 500), 'note' => null, 'preview_hash' => str_repeat('0', 64), 'preview_at' => 'x'];
		$got = TowerController::workboardCommandRefusal($body, $now);
		check("valid $verb passes", $got === null, 'got ' . var_export($got, true));
	}
	check('multibyte text at the cap passes',
		TowerController::workboardCommandRefusal(['verb' => 'ack_problem', 'args' => ['item' => 'a'], 'reason' => str_repeat('é', 500)], $now) === null);
	check('missing verb refused', TowerController::workboardCommandRefusal(['args' => []], $now) === 'missing_field:verb');
	check('non-string verb refused', TowerController::workboardCommandRefusal(['verb' => 7, 'args' => []], $now) === 'bad_type:verb');
	check('missing args refused', TowerController::workboardCommandRefusal(['verb' => 'pushdeploy_pause'], $now) === 'missing_field:args');
	check('until exactly 12 h passes',
		TowerController::workboardArgsRefusal('approve_overage', ['account' => 'p2', 'until' => gmdate('Y-m-d\TH:i:s\Z', $now + 43200)], $now) === null);
	check('until 12 h plus 1 s refused',
		TowerController::workboardArgsRefusal('approve_overage', ['account' => 'p2', 'until' => gmdate('Y-m-d\TH:i:s\Z', $now + 43201)], $now) === 'until_over_cap');

	// ---- preview query whitelist ----
	foreach ($fixture['forged'] as $row) {
		$body = $row['body'];
		$args = $body['args'];
		$bodyLevel = array_diff(array_keys($body), ['verb', 'args', 'user', 'idempotency_key', 'confirm_text']);
		if (!is_array($args) || ($args !== [] && array_is_list($args)) || $bodyLevel !== [] || $body['confirm_text'] !== '') {
			continue;
		}
		if (array_key_exists('until', $args)) {
			$args['until'] = resolveUntil($args['until'], $now);
		}
		$got = TowerController::workboardPreviewQuery(['verb' => $body['verb']] + $args, $now);
		check('preview refused: ' . $row['name'], is_array($got) && $got['reason'] === $row['reason'],
			'got ' . var_export($got, true));
	}
	check('preview resume query', TowerController::workboardPreviewQuery(['verb' => 'pushdeploy_resume'], $now) === '?verb=pushdeploy_resume');
	check('preview run-now query', TowerController::workboardPreviewQuery(['verb' => 'pushdeploy_run_now', 'repo' => 'gcs'], $now)
		=== '?verb=pushdeploy_run_now&repo=gcs');
	$u = gmdate('Y-m-d\TH:i:s\Z', $now + 7200);
	check('preview overage query encodes until', TowerController::workboardPreviewQuery(['verb' => 'approve_overage', 'account' => 'p2', 'until' => $u], $now)
		=== '?verb=approve_overage&account=p2&until=' . rawurlencode($u));
	check('preview without verb refused', TowerController::workboardPreviewQuery([], $now) === ['reason' => 'missing_field:verb']);
	check('preview injection in arg refused',
		TowerController::workboardPreviewQuery(['verb' => 'pushdeploy_run_now', 'repo' => 'gcs&verb=merge'], $now) === ['reason' => 'bad_arg:repo']);

	// ---- audit limit ----
	check('audit default limit', TowerController::workboardAuditLimit([]) === '100');
	check('audit limit 500', TowerController::workboardAuditLimit(['limit' => '500']) === '500');
	foreach (['0', '501', '-1', '5x', "5\n", '1e2'] as $bad) {
		check('audit limit refused: ' . json_encode($bad), TowerController::workboardAuditLimit(['limit' => $bad]) === null);
	}
	check('audit unknown key refused', TowerController::workboardAuditLimit(['limit' => '5', 'path' => 'x']) === null);

	// ---- reasons logged at PHP never echo free-form keys ----
	check('safe reason keeps plain words', TowerController::workboardSafeReason('extra_arg:force') === 'extra_arg:force');
	check('safe reason drops odd keys', TowerController::workboardSafeReason('extra_arg:../x y') === 'extra_arg');

	// ---- source checks: gates, CSRF, order, routes (traps 1, 2, 74) ----
	$src = (string) file_get_contents(__DIR__ . '/../../lib/Controller/TowerController.php');
	$routes = (string) file_get_contents(__DIR__ . '/../../appinfo/routes.php');
	$method = static function (string $name) use ($src): string {
		$start = strpos($src, 'public function ' . $name . '(');
		if ($start === false) {
			return '';
		}
		$end = strpos($src, "\n\t}\n", $start);
		return substr($src, $start, $end === false ? null : $end - $start);
	};
	$preamble = static function (string $name) use ($src): string {
		$start = strpos($src, 'public function ' . $name . '(');
		return $start === false ? '' : substr($src, max(0, $start - 200), 200);
	};
	$cmd = $method('workboardCommand');
	check('POST keeps CSRF (no NoCSRFRequired before workboardCommand)',
		strpos(substr($preamble('workboardCommand'), strrpos($preamble('workboardCommand'), "}\n") ?: 0), 'NoCSRFRequired') === false);
	$gate = strpos($cmd, 'requireGroupAccess()');
	$rate = strpos($cmd, 'workboardCommandAllowed(');
	$refuse = strpos($cmd, 'workboardCommandRefusal(');
	$forward = strpos($cmd, "requestJson('POST'");
	check('POST order: admin gate, rate limit, refusal, then forward',
		$gate !== false && $rate !== false && $refuse !== false && $forward !== false
		&& $gate < $rate && $rate < $refuse && $refuse < $forward);
	check('POST user comes from the session', strpos($cmd, "\$body['user'] = \$userId") !== false);
	check('POST args forwarded as an object', strpos($cmd, "\$body['args'] = (object) \$body['args']") !== false);
	foreach (['workboardPreview', 'workboardAudit'] as $name) {
		$body = $method($name);
		$g = strpos($body, 'requireGroupAccess()');
		$f = strpos($body, 'getJson(');
		check("$name: admin gate before forwarding", $g !== false && $f !== false && $g < $f);
		check("$name: no request body or POST", strpos($body, 'requestJson') === false && strpos($body, 'jsonBody') === false);
	}
	check('route: preview is GET', strpos($routes, "['name' => 'tower#workboardPreview', 'url' => '/tower/workboard/preview', 'verb' => 'GET']") !== false);
	check('route: audit is GET', strpos($routes, "['name' => 'tower#workboardAudit', 'url' => '/tower/workboard/audit', 'verb' => 'GET']") !== false);
	check('route: command stays POST', strpos($routes, "['name' => 'tower#workboardCommand', 'url' => '/tower/workboard/command', 'verb' => 'POST']") !== false);
	check('no new state-changing route', substr_count($routes, "'url' => '/tower/workboard") === 5);

	echo "\n$pass passed, $fail failed\n";
	exit($fail === 0 ? 0 : 1);
}
