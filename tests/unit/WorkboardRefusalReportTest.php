<?php
declare(strict_types=1);

/**
 * WP-S1 fix R6d: a PHP-layer refusal is reported to the sidecar
 * (POST /ops/workboard/refusal), which writes it through _audit_refusal into
 * the mirror the host runner ingests into the canonical audit log.
 *
 * Only three fields leave PHP: a safe verb token, the session user if it is a
 * plain token, and a safe reason word. A forged verb is sent as "invalid".
 * The send is best effort: a sink that throws changes nothing.
 *
 * No Nextcloud bootstrap: the static sink seam replaces curl (trap 70 style).
 *
 * Run: php tests/unit/WorkboardRefusalReportTest.php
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

	// ---- the report: three safe fields, nothing else ----
	$report = TowerController::workboardRefusalReport('sarge', 'approve_overage', 'never_account');
	check('report has exactly verb, user, reason', array_keys($report) === ['verb', 'user', 'reason']);
	check('safe values pass through', $report === ['verb' => 'approve_overage', 'user' => 'sarge', 'reason' => 'never_account']);

	$forged = TowerController::workboardRefusalReport('bad user!', '<script>alert(1)</script>', 'extra_arg:../../x y');
	check('forged verb text is replaced by invalid', $forged['verb'] === 'invalid');
	check('unsafe user is dropped', $forged['user'] === '');
	check('unsafe reason keeps only the word', $forged['reason'] === 'extra_arg');

	check('non-string verb is invalid', TowerController::workboardRefusalReport('sarge', ['merge'], 'x')['verb'] === 'invalid');
	check('verb with newline is invalid', TowerController::workboardRefusalReport('sarge', "merge\n", 'x')['verb'] === 'invalid');
	check('free-text reason becomes invalid',
		TowerController::workboardRefusalReport('sarge', 'merge', 'please deploy now')['reason'] === 'invalid');

	// ---- the send: fixed path, the three fields only, failures swallowed ----
	$seen = [];
	TowerController::setWorkboardRefusalSink(static function (string $path, array $body) use (&$seen): void {
		$seen[] = [$path, $body];
	});
	TowerController::workboardSendRefusal('http://sidecar.invalid:8080', 'tok-FAKE', $forged + ['note' => 'free text', 'args' => ['account' => 'p1']]);
	check('one report sent', count($seen) === 1);
	check('to the refusal endpoint', ($seen[0][0] ?? '') === '/ops/workboard/refusal');
	check('only verb, user, reason are sent', array_keys($seen[0][1] ?? []) === ['verb', 'user', 'reason']);
	$json = json_encode($seen[0][1] ?? []);
	check('no free text in the body', is_string($json) && strpos($json, 'free text') === false && strpos($json, 'p1') === false
		&& strpos($json, 'script') === false);

	TowerController::setWorkboardRefusalSink(static function (string $path, array $body): void {
		throw new \RuntimeException('sidecar down');
	});
	$threw = false;
	try {
		TowerController::workboardSendRefusal('http://sidecar.invalid:8080', 'tok-FAKE', $report);
	} catch (\Throwable $e) {
		$threw = true;
	}
	check('a failing send never throws', $threw === false);

	// No token configured and no sink: nothing is attempted, nothing throws.
	TowerController::setWorkboardRefusalSink(null);
	$threw = false;
	try {
		TowerController::workboardSendRefusal('http://sidecar.invalid:8080', '', $report);
	} catch (\Throwable $e) {
		$threw = true;
	}
	check('empty token is a no-op', $threw === false);

	// ---- fix r2 S8 (F9): repeated_key at preview is reported like every other preview refusal ----
	$rk = TowerController::workboardRefusalReport('sarge', 'approve_overage', 'repeated_key');
	check('repeated_key report keeps the verb token and the reason',
		$rk === ['verb' => 'approve_overage', 'user' => 'sarge', 'reason' => 'repeated_key']);
	check('repeated verb sent as a list is reported as invalid',
		TowerController::workboardRefusalReport('sarge', ['pushdeploy_pause', 'merge'], 'repeated_key')['verb'] === 'invalid');
	check('repeated_key is detected on the raw preview query',
		TowerController::workboardRepeatedKey('verb=approve_overage&account=p2&account=p1') === true);
	$srcPreview = (string) file_get_contents(__DIR__ . '/../../lib/Controller/TowerController.php');
	$previewBody = '';
	if (preg_match('/public function workboardPreview\(\): DataResponse \{(.*?)\n\t\}\n/s', $srcPreview, $m) === 1) {
		$previewBody = $m[1];
	}
	$rkAt = strpos($previewBody, 'workboardRepeatedKey(');
	$rkEnd = $rkAt === false ? false : strpos($previewBody, 'return new DataResponse', $rkAt);
	$rkBranch = ($rkAt === false || $rkEnd === false) ? '' : substr($previewBody, $rkAt, $rkEnd - $rkAt);
	check('preview repeated_key branch logs and reports before the 400',
		strpos($rkBranch, '$this->logWorkboardRefusal(') !== false && strpos($rkBranch, "'repeated_key'") !== false
		&& strpos($rkBranch, "\$params['verb'] ?? null") !== false);
	check('preview repeated_key still answers 400',
		$rkEnd !== false && preg_match("/return new DataResponse\(\['ok' => false, 'error' => 'bad_request', 'reason' => 'repeated_key'\], 400\);/",
			substr($previewBody, (int) $rkEnd, 140)) === 1);

	// ---- trap 74: the refusal POST is server to server, not a NoCSRF route ----
	$src = (string) file_get_contents(__DIR__ . '/../../lib/Controller/TowerController.php');
	$routes = (string) file_get_contents(__DIR__ . '/../../appinfo/routes.php');
	check('no Nextcloud route for the sidecar refusal endpoint', strpos($routes, 'workboard/refusal') === false);
	check('workboardCommand keeps CSRF', preg_match('/#\[NoCSRFRequired\]\s*public function workboardCommand\(/', $src) !== 1);

	echo "\n$pass passed, $fail failed\n";
	exit($fail === 0 ? 0 : 1);
}
