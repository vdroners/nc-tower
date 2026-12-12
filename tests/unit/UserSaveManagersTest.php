<?php
declare(strict_types=1);

/**
 * P-TWR-MGR (ALF-51 Tower F7): saveuser must not replace a user's manager
 * UIDs when the request carries no managerids.
 *
 * The Edit user dialog has no manager field, so its POST omits managerids.
 * Nextcloud then passes null for the missing parameter. Before the fix,
 * saveuser compared the stored list with null and wrote [null] over any
 * non-empty manager list.
 *
 * No Nextcloud bootstrap: minimal OCP stubs, a recording fake user (trap 70
 * style).
 *
 * Run: php tests/unit/UserSaveManagersTest.php
 */

namespace OCP\AppFramework {
	class Controller {
		public function __construct(string $appName, $request) {
		}
	}
	class Http {
		public const STATUS_BAD_REQUEST = 400;
	}
}

namespace OCP\AppFramework\Http {
	class JSONResponse {
		public $data;
		public $status;
		public function __construct($data = [], $status = 200) {
			$this->data = $data;
			$this->status = $status;
		}
		public function getData() {
			return $this->data;
		}
	}
	class DataResponse extends JSONResponse {
	}
}

namespace OCP {
	interface IRequest {
	}
	interface IConfig {
	}
	interface IL10N {
		public function t(string $text, $parameters = []): string;
	}
	interface IUserSession {
	}
	interface IUserManager {
		public function get(string $uid);
	}
	interface IGroupManager {
		public function getUserGroupIds($user): array;
		public function get($gid);
	}
	interface IAppConfig {
		public function getValueString(string $app, string $key, string $default = '', bool $lazy = false): string;
	}
}

namespace OCP\App {
	interface IAppManager {
	}
}

namespace Psr\Log {
	interface LoggerInterface {
	}
}

namespace OCA\NcTower\Service {
	class MyService {
		public function admingroup($uid): array {
			return [];
		}
	}
}

namespace {
	use OCA\NcTower\Controller\UserController;

	require_once __DIR__ . '/../../lib/Controller/UserController.php';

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

	class FakeUser {
		public array $managers;
		public array $managerWrites = [];
		public function __construct(array $managers) {
			$this->managers = $managers;
		}
		public function getDisplayName() { return 'Fixture'; }
		public function setDisplayName($v) { }
		public function getEMailAddress() { return 'fixture@example.test'; }
		public function setEMailAddress($v) { }
		public function getQuota() { return '5 GB'; }
		public function setQuota($v) { }
		public function setPassword($p, $k) { return true; }
		public function getManagerUids(): array { return $this->managers; }
		public function setManagerUids(array $uids): void {
			$this->managerWrites[] = $uids;
			$this->managers = $uids;
		}
	}

	function controllerFor(FakeUser $user): UserController {
		$userManager = new class($user) implements \OCP\IUserManager {
			private $user;
			public function __construct($user) { $this->user = $user; }
			public function get(string $uid) { return $this->user; }
		};
		$groupManager = new class implements \OCP\IGroupManager {
			public function getUserGroupIds($user): array { return []; }
			public function get($gid) { return null; }
		};
		$l10n = new class implements \OCP\IL10N {
			public function t(string $text, $parameters = []): string { return $text; }
		};
		$appConfig = new class implements \OCP\IAppConfig {
			public function getValueString(string $app, string $key, string $default = '', bool $lazy = false): string { return $default; }
		};
		return new UserController(
			'nc_tower',
			new class implements \OCP\IRequest {},
			new \OCA\NcTower\Service\MyService(),
			new class implements \Psr\Log\LoggerInterface {},
			new class implements \OCP\IConfig {},
			new class implements \OCP\App\IAppManager {},
			$userManager,
			$groupManager,
			new class implements \OCP\IUserSession {},
			$l10n,
			$appConfig
		);
	}

	function save(FakeUser $user, $managerids) {
		return controllerFor($user)->saveuser('alice', 'Fixture', '', 'fixture@example.test', [], [], '5 GB', $managerids);
	}

	// 1. Missing field (Edit dialog): two managers stay exactly as stored.
	$user = new FakeUser(['mgr-one', 'mgr-two']);
	$res = save($user, null);
	check('missing managerids: no manager write (two managers)', $user->managerWrites === [], json_encode($user->managerWrites));
	check('missing managerids: two managers kept', $user->managers === ['mgr-one', 'mgr-two'], json_encode($user->managers));
	check('missing managerids: save still ok', ($res->getData()['ok'] ?? null) === true);
	check('missing managerids: response does not claim a manager value', !array_key_exists('managerids', $res->getData()) || $res->getData()['managerids'] === null, json_encode($res->getData()));

	// 2. Missing field, one manager.
	$user = new FakeUser(['mgr-one']);
	save($user, null);
	check('missing managerids: no manager write (one manager)', $user->managerWrites === [], json_encode($user->managerWrites));
	check('missing managerids: one manager kept', $user->managers === ['mgr-one']);

	// 3. Missing field, no managers: nothing written, never [null] or [""].
	$user = new FakeUser([]);
	save($user, null);
	check('missing managerids: no manager write (none)', $user->managerWrites === [], json_encode($user->managerWrites));
	check('missing managerids: still no managers', $user->managers === []);

	// 4. New-user path unchanged: newuser sends [] for a fresh account with [] stored.
	$user = new FakeUser([]);
	save($user, []);
	check('explicit [] on a user with none: no manager write', $user->managerWrites === [], json_encode($user->managerWrites));

	// 5. A caller that does send a single uid still sets it (existing behaviour kept).
	$user = new FakeUser([]);
	save($user, 'mgr-new');
	check('explicit uid: written as a one-element list', $user->managerWrites === [['mgr-new']], json_encode($user->managerWrites));

	echo "\n$pass passed, $fail failed\n";
	exit($fail === 0 ? 0 : 1);
}
