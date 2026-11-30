<?php

declare(strict_types=1);

/**
 * Standalone exercise for WorkboardCommandRateLimit::allowApcu.
 *
 * WorkboardCommandRateLimit has no Nextcloud parent. It shares a file with
 * TowerController, which extends OCP\AppFramework\Controller, so a stub of
 * that parent is declared before the require. No Nextcloud bootstrap, and no
 * APCu extension: setApcuSeam() injects the lock, fetch, and store.
 *
 * How the race is closed:
 * allowApcu used to fetch the hit list, prune it, and store it with no lock.
 * Two concurrent POSTs could both snapshot 9 hits and both store a 10th, so
 * 11 requests passed in one window. The method now takes a short-lived lock
 * with apcu_add (atomic add-if-absent) before the fetch and releases it in
 * a finally block. A contended or missing lock returns false (fail closed).
 *
 * This test overlaps the second allow() inside the first call's fetch, after
 * the hit list has been snapshotted and before that snapshot is returned.
 * That is the lost-update window. With the exclusive lock only one call
 * succeeds. With a non-exclusive seam (the old bug) both succeed.
 *
 * Run: php tests/unit/WorkboardCommandRateLimitTest.php
 */

namespace OCP\AppFramework {
	class Controller {
		public function __construct(string $appName, $request) {
		}
	}
}

namespace {
	use OCA\NcTower\Controller\WorkboardCommandRateLimit;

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

	/** @var array<string,array<int|string,mixed>> $store */
	$store = [];
	/** @var array<string,bool> $locked */
	$locked = [];

	$fetch = static function (string $key, bool &$ok) use (&$store): mixed {
		$ok = array_key_exists($key, $store);
		return $ok ? $store[$key] : false;
	};
	$storeFn = static function (string $key, array $value, int $ttl) use (&$store): bool {
		$store[$key] = $value;
		return true;
	};
	// Real APCu locks are not reentrant. A held key returns false so the
	// fail-closed path and the overlapping race are both testable.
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

	function clearLimit(array &$store, array &$locked): void {
		$store = [];
		$locked = [];
		WorkboardCommandRateLimit::resetMemory();
	}

	function installPlainSeam(array &$store, array &$locked): void {
		global $fetch, $storeFn, $lockFn, $unlockFn;
		$store = [];
		$locked = [];
		WorkboardCommandRateLimit::resetMemory();
		WorkboardCommandRateLimit::setApcuSeam($lockFn, $unlockFn, $storeFn, $fetch);
	}

	// 1. Ten allowed, eleventh denied, all within the window.
	installPlainSeam($store, $locked);
	$allowed = 0;
	for ($i = 0; $i < 11; $i++) {
		if (WorkboardCommandRateLimit::allow('alice', 1000)) {
			$allowed++;
		}
	}
	check('limit allows exactly 10 of 11', $allowed === 10);
	check('lock released after the burst', $locked === []);

	// 2. Window slides: a hit older than WINDOW stops counting.
	installPlainSeam($store, $locked);
	for ($i = 0; $i < 10; $i++) {
		WorkboardCommandRateLimit::allow('bob', 1000);
	}
	check('11th in window denied', WorkboardCommandRateLimit::allow('bob', 1000 + 59) === false);
	check('first after window allowed', WorkboardCommandRateLimit::allow('bob', 1000 + 60) === true);

	// 3. Fail closed when the lock cannot be taken (concurrent holder).
	installPlainSeam($store, $locked);
	WorkboardCommandRateLimit::setApcuSeam(
		static fn (string $key): bool => false,
		$unlockFn,
		$storeFn,
		$fetch
	);
	check('lock unavailable fails closed', WorkboardCommandRateLimit::allow('carol', 2000) === false);
	installPlainSeam($store, $locked);
	check('lock released after contended call', WorkboardCommandRateLimit::allow('carol', 2000) === true);

	/**
	 * Overlap two allow() calls at $preload hits.
	 * The second call runs after the first has copied the hit list and before
	 * that copy is returned, which is the window where an unlocked
	 * read-modify-write loses an update.
	 *
	 * @return array{0:bool,1:?bool,2:int}
	 */
	function overlapAt(string $user, int $preload, bool $exclusive): array {
		global $store, $locked;
		installPlainSeam($store, $locked);
		for ($i = 0; $i < $preload; $i++) {
			WorkboardCommandRateLimit::allow($user, 3000);
		}
		$started = false;
		$inner = null;
		$raceLock = static function (string $key) use (&$locked, $exclusive): bool {
			if ($exclusive && isset($locked[$key])) {
				return false;
			}
			$locked[$key] = true;
			return true;
		};
		$raceFetch = static function (string $key, bool &$ok) use (&$store, &$started, &$inner, $user): mixed {
			$ok = array_key_exists($key, $store);
			$snapshot = $ok ? $store[$key] : false;
			if (!$started) {
				$started = true;
				// interleave the second request while the first still holds
				// the pre-store snapshot.
				$inner = WorkboardCommandRateLimit::allow($user, 3000);
			}
			return $snapshot;
		};
		$raceStore = static function (string $key, array $value, int $ttl) use (&$store): bool {
			$store[$key] = $value;
			return true;
		};
		$raceUnlock = static function (string $key) use (&$locked): void {
			unset($locked[$key]);
		};
		WorkboardCommandRateLimit::setApcuSeam($raceLock, $raceUnlock, $raceStore, $raceFetch);
		$outer = WorkboardCommandRateLimit::allow($user, 3000);
		$key = 'nc_tower_wb_cmd_' . hash('sha256', $user);
		$stored = isset($store[$key]) && is_array($store[$key]) ? count($store[$key]) : 0;
		return [$outer, $inner, $stored];
	}

	// 4. At 9 stored hits the exclusive lock lets only one of the two
	//    overlapping calls take the 10th slot.
	[$outer, $inner, $stored] = overlapAt('dave', 9, true);
	$winners = ($outer ? 1 : 0) + ($inner ? 1 : 0);
	check('race: second call overlapped the first', $inner !== null);
	check('race: at most one of two overlapping calls passes', $winners <= 1);
	check('race: exactly one overlapping call passes', $winners === 1);
	check('race: stored hits never exceed the limit', $stored <= WorkboardCommandRateLimit::LIMIT);
	check('race: the winner stored the 10th hit', $stored === 10);

	// The same overlap without an exclusive lock is the bug: both calls
	// snapshot 9 hits and both return true. The stored list is still length
	// 10 because the second store overwrites the first.
	[$outer, $inner, $stored] = overlapAt('dave', 9, false);
	$winners = ($outer ? 1 : 0) + ($inner ? 1 : 0);
	check('race: unlocked overlap lets both calls pass', $winners === 2);
	check('race: unlocked overlap still stores only 10 timestamps', $stored === 10);

	// 5. Key is sha256-prefixed per user (no cross-user bleed).
	installPlainSeam($store, $locked);
	WorkboardCommandRateLimit::allow('erin', 4000);
	check('key is sha256 prefixed', array_key_exists('nc_tower_wb_cmd_' . hash('sha256', 'erin'), $store));
	check('other user unaffected', WorkboardCommandRateLimit::allow('frank', 4000) === true);

	WorkboardCommandRateLimit::setApcuSeam(null, null, null, null);

	// 6. The shipped source must take the apcu_add lock before the
	//    read-modify-write, release it in finally, fail closed when the lock
	//    is unavailable, and must not weaken allowMemory.
	$src = (string) file_get_contents(__DIR__ . '/../../lib/Controller/TowerController.php');
	$apcuStart = strpos($src, 'private static function allowApcu');
	$apcuBody = $apcuStart === false ? '' : substr($src, $apcuStart);
	$acquireStart = strpos($src, 'private static function acquireApcuLock');
	$acquireBody = $acquireStart === false ? '' : substr($src, $acquireStart);
	check('source: allowApcu acquires lock before fetch',
		$apcuStart !== false
		&& strpos($apcuBody, 'acquireApcuLock') !== false
		&& strpos($apcuBody, 'acquireApcuLock') < strpos($apcuBody, 'apcuFetch'));
	check('source: allowApcu releases lock in finally',
		strpos($apcuBody, 'finally') !== false && strpos($apcuBody, 'releaseApcuLock') !== false);
	check('source: allowApcu fails closed without lock',
		strpos($apcuBody, 'if (!self::acquireApcuLock($key)) {') !== false
		&& strpos($apcuBody, 'return false;') !== false);
	check('source: native lock is atomic apcu_add',
		strpos($acquireBody, 'apcu_add(') !== false);
	check('source: native lock does not call a missing lock function',
		strpos($src, 'apcu_lock(') === false && strpos($src, 'apcu_unlock(') === false);
	check('source: allowMemory untouched by the fix',
		strpos($src, 'private static function allowMemory') !== false
		&& substr_count($src, 'self::$memory[$key] = $fresh;') === 2);
	check('source: limit and window unchanged',
		strpos($src, 'const LIMIT = 10;') !== false
		&& strpos($src, 'const WINDOW = 60;') !== false
		&& strpos($src, "const PREFIX = 'nc_tower_wb_cmd_';") !== false);

	echo "---\n$pass passed, $fail failed\n";
	exit($fail === 0 ? 0 : 1);
}
