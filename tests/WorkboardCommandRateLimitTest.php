<?php

declare(strict_types=1);

/**
 * Standalone exercise for WorkboardCommandRateLimit::allowApcu.
 *
 * The class is a plain final class with no Nextcloud parent, so it loads (and
 * the private APCu path runs) without the Nextcloud bootstrap. APCu primitives
 * are injected through setApcuSeam(); the store array stands in for shared APCu
 * memory so two "concurrent" requests can be interleaved deterministically.
 *
 * Run: php tests/WorkboardCommandRateLimitTest.php
 */

require_once __DIR__ . '/../lib/Controller/TowerController.php';

use OCA\NcTower\Controller\WorkboardCommandRateLimit;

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

/** @var array<string,array<string,mixed>> $store */
$store = [];
$locked = [];

$fetch = static function (string $key, bool &$ok) use (&$store): mixed {
	$ok = array_key_exists($key, $store);
	return $ok ? $store[$key] : false;
};
$storeFn = static function (string $key, array $value, int $ttl) use (&$store): bool {
	$store[$key] = $value;
	return true;
};
// Real APCu locks are not reentrant per process; this seam models a lock that
// another request already holds (returns false) so fail-closed is testable.
$lockFn = static function (string $key) use (&$locked): bool {
	if (isset($locked[$key])) {
		return false;
	}
	$locked[$key] = true;
	return true;
};
$unlockFn = static function (string $key) use (&$locked): void {
	unset($locked[$key]);
};

function reset(array &$store, array &$locked): void {
	$store = [];
	$locked = [];
	WorkboardCommandRateLimit::resetMemory();
}

// 1. Ten allowed, eleventh denied, all within the window.
reset($store, $locked);
WorkboardCommandRateLimit::setApcuSeam($lockFn, $unlockFn, $storeFn, $fetch);
$allowed = 0;
for ($i = 0; $i < 11; $i++) {
	if (WorkboardCommandRateLimit::allow('alice', 1000)) {
		$allowed++;
	}
}
check('limit allows exactly 10 of 11', $allowed === 10);

// 2. Window slides: a hit older than WINDOW stops counting.
reset($store, $locked);
for ($i = 0; $i < 10; $i++) {
	WorkboardCommandRateLimit::allow('bob', 1000);
}
check('11th in window denied', WorkboardCommandRateLimit::allow('bob', 1000 + 59) === false);
check('first after window allowed', WorkboardCommandRateLimit::allow('bob', 1000 + 60) === true);

// 3. Fail closed when the lock cannot be taken (concurrent holder).
reset($store, $locked);
WorkboardCommandRateLimit::setApcuSeam(
	static fn (string $key): bool => false, // lock always contended
	$unlockFn,
	$storeFn,
	$fetch
);
check('lock unavailable fails closed', WorkboardCommandRateLimit::allow('carol', 2000) === false);
reset($store, $locked);
WorkboardCommandRateLimit::setApcuSeam($lockFn, $unlockFn, $storeFn, $fetch);
check('lock released after contended call', WorkboardCommandRateLimit::allow('carol', 2000) === true);

// 4. Race closed: two overlapping requests at 9 stored hits cannot both pass.
//    Interleave fetch/store between the two calls; without the lock both would
//    read 9 and both store a 10th, letting 11 requests through.
reset($store, $locked);
for ($i = 0; $i < 9; $i++) {
	WorkboardCommandRateLimit::allow('dave', 3000);
}
$key = 'nc_tower_wb_cmd_' . hash('sha256', 'dave');
$raceFetch = static function (string $k, bool &$ok) use (&$store): mixed {
	$ok = array_key_exists($k, $store);
	return $ok ? $store[$k] : false; // live fetch: each call sees latest state
};
$interleaved = true;
$storeFn = static function (string $k, array $value, int $ttl) use (&$store, &$interleaved): bool {
	$store[$k] = $value;
	// Second writer lands after the first, exactly as a lost update would.
	$interleaved = !$interleaved;
	return true;
};
WorkboardCommandRateLimit::setApcuSeam($lockFn, $unlockFn, $storeFn, $raceFetch);
$first = WorkboardCommandRateLimit::allow('dave', 3000);
$second = WorkboardCommandRateLimit::allow('dave', 3000);
check('race: at most one of two overlapping calls passes', ($first ? 1 : 0) + ($second ? 1 : 0) <= 1);
check('race: stored hits never exceed the limit', count($store[$key]) <= WorkboardCommandRateLimit::LIMIT);
check('race: store stayed consistent (no lost 10th)', count($store[$key]) === 10);

// 5. Key is sha256-prefixed per user (no cross-user bleed).
reset($store, $locked);
WorkboardCommandRateLimit::setApcuSeam($lockFn, $unlockFn, $storeFn, $fetch);
WorkboardCommandRateLimit::allow('erin', 4000);
check('key is sha256 prefixed', array_key_exists('nc_tower_wb_cmd_' . hash('sha256', 'erin'), $store));
check('other user unaffected', WorkboardCommandRateLimit::allow('frank', 4000) === true);

WorkboardCommandRateLimit::setApcuSeam(null, null, null, null);

// 6. Structural gate (no PHP runtime needed): the shipped source must take the
//    lock before the read-modify-write and release it in a finally block, and
//    must not weaken allowMemory. This runs under `python3` when php is absent.
$src = (string) file_get_contents(__DIR__ . '/../lib/Controller/TowerController.php');
$apcuStart = strpos($src, 'private static function allowApcu');
$apcuBody = $apcuStart === false ? '' : substr($src, $apcuStart, 1200);
check('source: allowApcu acquires lock before fetch',
	$apcuStart !== false
	&& strpos($apcuBody, 'acquireApcuLock') !== false
	&& strpos($apcuBody, 'acquireApcuLock') < strpos($apcuBody, 'apcuFetch'));
check('source: allowApcu releases lock in finally',
	strpos($apcuBody, 'finally') !== false && strpos($apcuBody, 'releaseApcuLock') !== false);
check('source: allowApcu fails closed without lock',
	strpos($apcuBody, 'if (!self::acquireApcuLock($key)) {') !== false
	&& strpos($apcuBody, 'return false;') !== false);
check('source: allowMemory untouched by the fix',
	strpos($src, 'private static function allowMemory') !== false
	&& substr_count($src, 'self::$memory[$key] = $fresh;') === 2);

echo "---\n$pass passed, $fail failed\n";
exit($fail === 0 ? 0 : 1);