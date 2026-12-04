<?php

declare(strict_types=1);

namespace OCA\NcTower\Controller;

use OCP\AppFramework\Controller;
use OCP\AppFramework\Http\Attribute\NoCSRFRequired;
use OCP\AppFramework\Http\DataResponse;
use OCA\NcTower\Service\EndpointConfigService;
use OCP\IConfig;
use OCP\IGroupManager;
use OCP\IRequest;
use OCP\IUserSession;
use Psr\Log\LoggerInterface;

/**
 * Proxies NC Tower sidecar (RO + allowlisted mutators).
 * Docker engine access is only via the sidecar HTTP API.
 */
class TowerController extends Controller {
	// Covers systemd submission. The job runs independently of this request.
	private const OPS_JOB_LAUNCH_TIMEOUT = 40;

	public function __construct(
		string $appName,
		IRequest $request,
		private IConfig $config,
		private LoggerInterface $logger,
		private EndpointConfigService $endpoints,
		private IUserSession $userSession,
		private IGroupManager $groupManager,
	) {
		parent::__construct($appName, $request);
	}

	/**
	 * Test seam for the command rate limit. Not a constructor argument:
	 * Nextcloud would autowire an optional service param (trap 70).
	 *
	 * @param callable(string):bool $limiter
	 */
	public function setWorkboardRateLimit(callable $limiter): void {
		$this->workboardRateLimit = $limiter;
	}

	/** @var callable(string):bool|null */
	private $workboardRateLimit = null;

	private function sidecarBase(): string {
		return $this->endpoints->getSidecarUrl();
	}

	private function sidecarToken(): string {
		// Empty default — fail closed if unset in config.php
		return $this->config->getSystemValueString('nc_tower_sidecar_token', '');
	}

	/** @param array<string,string> $extraHeaders */
	private function requestJson(string $method, string $path, ?array $body = null, int $timeout = 0, array $extraHeaders = []): DataResponse {
		$url = $this->sidecarBase() . $path;
		$token = $this->sidecarToken();
		$headers = array_merge(['Accept: application/json'], $extraHeaders);
		if ($token !== '') {
			$headers[] = 'X-Ops-Token: ' . $token;
		}
		if ($body !== null) {
			$headers[] = 'Content-Type: application/json';
		}

		$ch = curl_init($url);
		if ($ch === false) {
			return new DataResponse(['error' => 'curl_init failed', 'ok' => false], 502);
		}
		if ($timeout <= 0) {
			$timeout = ($method === 'POST' ? 130 : 25);
		}
		$opts = [
			CURLOPT_RETURNTRANSFER => true,
			CURLOPT_TIMEOUT => $timeout,
			CURLOPT_HTTPHEADER => $headers,
			CURLOPT_CUSTOMREQUEST => $method,
		];
		if ($body !== null) {
			$opts[CURLOPT_POSTFIELDS] = json_encode($body);
		}
		$etag = null;
		$opts[CURLOPT_HEADERFUNCTION] = static function ($c, string $line) use (&$etag): int {
			if (stripos($line, 'etag:') === 0) {
				$etag = trim(substr($line, 5));
			}
			return strlen($line);
		};
		curl_setopt_array($ch, $opts);
		$respBody = curl_exec($ch);
		$code = (int) curl_getinfo($ch, CURLINFO_HTTP_CODE);
		$err = curl_error($ch);

		if ($code === 304 && $respBody !== false) {
			// Conditional GET hit: no body, hand the validator back.
			$notModified = new DataResponse([], 304);
			if ($etag !== null && $etag !== '') {
				$notModified->addHeader('ETag', $etag);
			}
			return $notModified;
		}

		if ($respBody === false || $code < 200 || $code >= 300) {
			$this->logger->warning('NC Tower sidecar error', [
				'url' => $url,
				'http' => $code,
				'err' => $err,
				'method' => $method,
			]);
			$data = [];
			if (is_string($respBody) && $respBody !== '') {
				$decoded = json_decode($respBody, true);
				if (is_array($decoded)) {
					$data = $decoded;
				}
			}
			return new DataResponse(array_merge([
				'ok' => false,
				'error' => 'sidecar_unavailable',
				'http' => $code,
				'detail' => $err !== '' ? $err : 'non-2xx',
			], $data), $code >= 400 ? $code : 502);
		}

		$data = json_decode($respBody, true);
		if (!is_array($data)) {
			return new DataResponse(['ok' => false, 'error' => 'invalid_json'], 502);
		}
		$response = new DataResponse($data, $code ?: 200);
		if ($etag !== null && $etag !== '') {
			$response->addHeader('ETag', $etag);
		}
		return $response;
	}

	/** @param array<string,string> $extraHeaders */
	private function getJson(string $path, int $timeout = 25, array $extraHeaders = []): DataResponse {
		return $this->requestJson('GET', $path, null, $timeout, $extraHeaders);
	}

	/** @return array<string,mixed> */
	private function jsonBody(): array {
		$raw = file_get_contents('php://input');
		if (!is_string($raw) || $raw === '') {
			return [];
		}
		$data = json_decode($raw, true);
		return is_array($data) ? $data : [];
	}

	#[NoCSRFRequired]
	public function health(): DataResponse {
		return $this->getJson('/health');
	}

	#[NoCSRFRequired]
	public function hostSummary(): DataResponse {
		return $this->getJson('/host/summary');
	}

	#[NoCSRFRequired]
	public function hostGpu(): DataResponse {
		return $this->getJson('/host/gpu');
	}

	#[NoCSRFRequired]
	public function hostSmart(): DataResponse {
		return $this->getJson('/host/smart', 60);
	}

	#[NoCSRFRequired]
	public function hostSmartAttributes(): DataResponse {
		$dev = (string) $this->request->getParam('dev', $this->request->getParam('device', ''));
		return $this->getJson('/host/smart/attributes?dev=' . rawurlencode($dev), 60);
	}

	#[NoCSRFRequired]
	public function hostFan(): DataResponse {
		return $this->getJson('/host/fan');
	}

	#[NoCSRFRequired]
	public function hostChassisFan(): DataResponse {
		return $this->getJson('/host/chassis-fan');
	}

	#[NoCSRFRequired]
	public function hostChassisFanHistory(): DataResponse {
		$minutes = (int) $this->request->getParam('minutes', '60');
		$minutes = max(1, min($minutes, 1440));
		return $this->getJson('/host/chassis-fan/history?minutes=' . $minutes, 30);
	}

	#[NoCSRFRequired]
	public function hostMounts(): DataResponse {
		return $this->getJson('/host/mounts');
	}

	#[NoCSRFRequired]
	public function hostPackages(): DataResponse {
		return $this->getJson('/host/packages', 60);
	}

	#[NoCSRFRequired]
	public function hostProc(): DataResponse {
		return $this->getJson('/host/proc');
	}

	#[NoCSRFRequired]
	public function hostNet(): DataResponse {
		return $this->getJson('/host/net');
	}

	#[NoCSRFRequired]
	public function hostNetwork(): DataResponse {
		return $this->getJson('/host/network', 40);
	}

	#[NoCSRFRequired]
	public function hostHardware(): DataResponse {
		return $this->getJson('/host/hardware', 45);
	}

	#[NoCSRFRequired]
	public function hostStorage(): DataResponse {
		return $this->getJson('/host/storage', 60);
	}

	#[NoCSRFRequired]
	public function hostTemperatures(): DataResponse {
		return $this->getJson('/host/temperatures', 45);
	}

	#[NoCSRFRequired]
	public function hostTemperaturesHistory(): DataResponse {
		$hours = (int) $this->request->getParam('hours', '24');
		$hours = max(1, min($hours, 168));
		return $this->getJson('/host/temperatures/history?hours=' . $hours, 30);
	}

	#[NoCSRFRequired]
	public function hostPosture(): DataResponse {
		return $this->getJson('/host/posture', 45);
	}

	#[NoCSRFRequired]
	public function hostKernelLog(): DataResponse {
		$minutes = (int) $this->request->getParam('minutes', '60');
		$minutes = max(1, min($minutes, 1440));
		return $this->getJson('/host/kernel-log?minutes=' . $minutes, 40);
	}

	#[NoCSRFRequired]
	public function smartHistory(): DataResponse {
		$hours = (int) $this->request->getParam('hours', '24');
		$hours = max(1, min($hours, 168));
		return $this->getJson('/host/smart/history?hours=' . $hours, 30);
	}

	#[NoCSRFRequired]
	public function hostOllama(): DataResponse {
		return $this->getJson('/host/ollama', 30);
	}

	#[NoCSRFRequired]
	public function hostSystemd(): DataResponse {
		return $this->getJson('/host/systemd');
	}

	#[NoCSRFRequired]
	public function hostCron(): DataResponse {
		return $this->getJson('/host/cron');
	}

	#[NoCSRFRequired]
	public function containers(): DataResponse {
		return $this->getJson('/containers');
	}

	#[NoCSRFRequired]
	public function containerLogs(string $name): DataResponse {
		$tail = (int) $this->request->getParam('tail', '200');
		$tail = max(1, min($tail, 2000));
		$since = (string) $this->request->getParam('since', '');
		$q = '/containers/' . rawurlencode($name) . '/logs?tail=' . $tail;
		if ($since !== '') {
			$q .= '&since=' . rawurlencode($since);
		}
		return $this->getJson($q);
	}

	#[NoCSRFRequired]
	public function containerInspect(string $name): DataResponse {
		return $this->getJson('/containers/' . rawurlencode($name) . '/inspect');
	}

	#[NoCSRFRequired]
	public function containerStats(string $name): DataResponse {
		return $this->getJson('/containers/' . rawurlencode($name) . '/stats', 30);
	}

	#[NoCSRFRequired]
	public function dockerInfo(): DataResponse {
		return $this->getJson('/docker/info');
	}

	#[NoCSRFRequired]
	public function dockerDf(): DataResponse {
		return $this->getJson('/docker/df');
	}

	#[NoCSRFRequired]
	public function dockerEvents(): DataResponse {
		$since = (string) $this->request->getParam('since', '15m');
		$probes = (string) $this->request->getParam('probes', '0');
		return $this->getJson(
			'/docker/events?since=' . rawurlencode($since) . '&probes=' . ($probes === '1' ? '1' : '0'),
			40
		);
	}

	#[NoCSRFRequired]
	public function dockerImages(): DataResponse {
		return $this->getJson('/docker/images', 40);
	}

	#[NoCSRFRequired]
	public function dockerVolumes(): DataResponse {
		$name = (string) $this->request->getParam('name', '');
		$path = '/docker/volumes';
		if ($name !== '') {
			$path .= '?name=' . rawurlencode($name);
		}
		return $this->getJson($path);
	}

	#[NoCSRFRequired]
	public function dockerNetworks(): DataResponse {
		$name = (string) $this->request->getParam('name', '');
		$path = '/docker/networks';
		if ($name !== '') {
			$path .= '?name=' . rawurlencode($name);
		}
		return $this->getJson($path);
	}

	#[NoCSRFRequired]
	public function stacks(): DataResponse {
		return $this->getJson('/stacks');
	}

	#[NoCSRFRequired]
	public function opsInbox(): DataResponse {
		return $this->getJson('/ops/inbox-summary');
	}

	#[NoCSRFRequired]
	public function workboard(): DataResponse {
		// Every incoming param goes to the whitelist so an unknown key is a 400,
		// not silently dropped. Only framework-internal keys are exempt.
		$params = [];
		foreach ($this->request->getParams() as $key => $value) {
			if ($key === '_route' || $key === 'requesttoken') {
				continue;
			}
			$params[$key] = $value;
		}
		// getParams() collapses repeated keys; check multiplicity on the raw query.
		$query = self::workboardRepeatedKey((string) ($_SERVER['QUERY_STRING'] ?? ''))
			? null : self::workboardQuery($params);
		if ($query === null) {
			return new DataResponse(['ok' => false, 'error' => 'bad_view'], 400);
		}
		$headers = [];
		$inm = $this->request->getHeader('If-None-Match');
		if (is_string($inm) && $inm !== '' && preg_match('/^[\x20-\x7e]{1,200}$/D', $inm) === 1) {
			$headers[] = 'If-None-Match: ' . $inm;
		}
		return $this->getJson('/ops/workboard' . $query, 15, $headers);
	}

	public const WORKBOARD_VIEWS = ['summary', 'pipeline', 'freeroute', 'queue', 'ship', 'digest', 'accounts'];
	public const WORKBOARD_QUERY_KEYS = ['view', 'stage', 'limit', 'cursor'];

	/**
	 * True when the raw query string repeats a parameter name (view=a&view=b,
	 * view[]=a&view=b). PHP's parsed map keeps only the last value, so the
	 * check has to run on the raw string before normalization.
	 */
	public static function workboardRepeatedKey(string $rawQuery): bool {
		$seen = [];
		foreach (explode('&', $rawQuery) as $pair) {
			if ($pair === '') {
				continue;
			}
			$name = urldecode(explode('=', $pair, 2)[0]);
			$bracket = strpos($name, '[');
			if ($bracket !== false) {
				$name = substr($name, 0, $bracket);
			}
			$name = str_replace(['.', ' '], '_', $name);
			if (isset($seen[$name])) {
				return true;
			}
			$seen[$name] = true;
		}
		return false;
	}

	/**
	 * Whitelist the Work page query. Returns '' (no query: full schema-1
	 * document), '?view=...' or null when anything is outside the whitelist
	 * (the caller answers 400). Nothing the client sends is forwarded raw.
	 *
	 * @param array<string,mixed> $params
	 */
	public static function workboardQuery(array $params): ?string {
		foreach ($params as $key => $_) {
			if (!in_array($key, self::WORKBOARD_QUERY_KEYS, true)) {
				return null;
			}
		}
		if (!array_key_exists('view', $params)) {
			// stage/limit/cursor only make sense with a view.
			return count($params) === 0 ? '' : null;
		}
		$view = $params['view'];
		if (!is_string($view) || !in_array($view, self::WORKBOARD_VIEWS, true)) {
			return null;
		}
		$out = ['view' => $view];
		if ($view !== 'pipeline') {
			return count($params) === 1 ? '?view=' . $view : null;
		}
		if (array_key_exists('stage', $params)) {
			if (!is_string($params['stage']) || preg_match('/^[a-z0-9_.-]{1,40}$/D', $params['stage']) !== 1) {
				return null;
			}
			$out['stage'] = $params['stage'];
		}
		foreach (['limit' => [1, 500], 'cursor' => [0, 1000000]] as $key => [$min, $max]) {
			if (array_key_exists($key, $params)) {
				$v = $params[$key];
				if (!is_string($v) && !is_int($v)) {
					return null;
				}
				$v = (string) $v;
				if (preg_match('/^[0-9]{1,7}$/D', $v) !== 1 || (int) $v < $min || (int) $v > $max) {
					return null;
				}
				$out[$key] = (string) (int) $v;
			}
		}
		return '?' . http_build_query($out);
	}

	/**
	 * Peer admin gate. requireGroupAccess() plus groupManager->isAdmin($userId)
	 * returns 403. The session user is the only identity; the body is not.
	 */
	private function requireGroupAccess(): ?DataResponse {
		$user = $this->userSession->getUser();
		if ($user === null) {
			return new DataResponse([
				'ok' => false,
				'error' => 'forbidden',
				'message' => 'administrator access required',
			], 403);
		}
		$userId = $user->getUID();
		if (!$this->groupManager->isAdmin($userId)) {
			return new DataResponse([
				'ok' => false,
				'error' => 'forbidden',
				'message' => 'administrator access required',
			], 403);
		}
		return null;
	}

	private function workboardCommandAllowed(string $userId): bool {
		if ($this->workboardRateLimit !== null) {
			return (bool) ($this->workboardRateLimit)($userId);
		}
		return WorkboardCommandRateLimit::allow($userId);
	}

	/**
	 * CSRF required — enqueues one allowlisted command. The sidecar writes a
	 * file; this method does not shell out.
	 */
	public function workboardCommand(): DataResponse {
		$denied = $this->requireGroupAccess();
		if ($denied !== null) {
			return $denied;
		}
		$user = $this->userSession->getUser();
		if ($user === null) {
			return new DataResponse([
				'ok' => false,
				'error' => 'forbidden',
				'message' => 'administrator access required',
			], 403);
		}
		$userId = $user->getUID();
		if (!$this->workboardCommandAllowed($userId)) {
			return new DataResponse(['ok' => false, 'error' => 'rate_limited'], 429);
		}
		$body = $this->jsonBody();
		unset($body['user']);
		$body['user'] = $userId;
		return $this->requestJson('POST', '/ops/workboard/command', $body, 30);
	}

	#[NoCSRFRequired]
	public function workboardCommandStatus(string $id): DataResponse {
		$denied = $this->requireGroupAccess();
		if ($denied !== null) {
			return $denied;
		}
		if (preg_match('/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/', $id) !== 1) {
			return new DataResponse(['ok' => false, 'error' => 'bad_id'], 400);
		}
		return $this->getJson('/ops/workboard/command/' . rawurlencode($id), 15);
	}

	/** CSRF required — mutator */
	public function opsInboxArchiveStale(): DataResponse {
		$body = $this->jsonBody();
		$hours = isset($body['max_age_hours']) ? (float) $body['max_age_hours'] : 48.0;
		return $this->requestJson('POST', '/ops/inbox/archive-stale', [
			'max_age_hours' => $hours,
		], 60);
	}

	#[NoCSRFRequired]
	public function opsAudit(): DataResponse {
		$limit = (int) $this->request->getParam('limit', '200');
		$limit = max(1, min($limit, 2000));
		return $this->getJson('/ops/audit?limit=' . $limit, 30);
	}

	#[NoCSRFRequired]
	public function backupInventory(): DataResponse {
		return $this->getJson('/ops/backup', 40);
	}

	/** CSRF required — mutator */
	public function containerAction(string $name, string $action): DataResponse {
		$action = strtolower($action);
		if (!in_array($action, ['start', 'stop', 'restart', 'kill'], true)) {
			return new DataResponse(['ok' => false, 'error' => 'invalid_action'], 400);
		}
		return $this->requestJson('POST', '/containers/' . rawurlencode($name) . '/' . $action, []);
	}

	/** CSRF required */
	public function containerRecreate(string $name): DataResponse {
		$body = $this->jsonBody();
		$payload = [
			'pull' => (bool) ($body['pull'] ?? false),
		];
		foreach (['env_set', 'env_unset', 'memory', 'cpus', 'restart_policy'] as $key) {
			if (array_key_exists($key, $body)) {
				$payload[$key] = $body[$key];
			}
		}
		return $this->requestJson('POST', '/containers/' . rawurlencode($name) . '/recreate', $payload, 180);
	}

	/** CSRF required */
	public function containerExec(string $name): DataResponse {
		$body = $this->jsonBody();
		return $this->requestJson('POST', '/containers/' . rawurlencode($name) . '/exec', $body, 90);
	}

	/** CSRF required */
	public function containerRename(string $name): DataResponse {
		$body = $this->jsonBody();
		return $this->requestJson('POST', '/containers/' . rawurlencode($name) . '/rename', [
			'name' => (string) ($body['name'] ?? $body['new_name'] ?? ''),
		]);
	}

	/** CSRF required */
	public function stackAction(string $action): DataResponse {
		$action = strtolower($action);
		if (!in_array($action, ['up', 'down', 'restart', 'pull', 'rebuild'], true)) {
			return new DataResponse(['ok' => false, 'error' => 'invalid_action'], 400);
		}
		$body = $this->jsonBody();
		$file = (string) ($body['file'] ?? $this->request->getParam('file', ''));
		return $this->requestJson('POST', '/stacks/' . $action, ['file' => $file], self::OPS_JOB_LAUNCH_TIMEOUT);
	}

	/** CSRF required */
	public function fanSet(): DataResponse {
		$body = $this->jsonBody();
		$op = (string) ($body['op'] ?? $this->request->getParam('op', ''));
		$payload = ['op' => $op];
		$speed = $body['speed'] ?? $this->request->getParam('speed');
		$fan = $body['fan'] ?? $this->request->getParam('fan');
		if ($speed !== null && $speed !== '') {
			$payload['speed'] = (int) $speed;
		}
		if ($fan !== null && $fan !== '') {
			$payload['fan'] = (int) $fan;
		}
		return $this->requestJson('POST', '/host/fan', $payload);
	}

	/** CSRF required — chassis PWM / profiles (body forwarded as-is) */
	public function chassisFanSet(): DataResponse {
		return $this->requestJson('POST', '/host/chassis-fan', $this->jsonBody());
	}

	/** CSRF required */
	public function packageHold(): DataResponse {
		$body = $this->jsonBody();
		return $this->requestJson('POST', '/host/packages/hold', [
			'package' => (string) ($body['package'] ?? ''),
			'hold' => (bool) ($body['hold'] ?? true),
		]);
	}

	/** CSRF required */
	public function cronSave(): DataResponse {
		$body = $this->jsonBody();
		return $this->requestJson('POST', '/host/cron', [
			'crontab' => (string) ($body['crontab'] ?? ''),
		]);
	}

	/** CSRF required */
	public function ollamaModels(): DataResponse {
		$body = $this->jsonBody();
		return $this->requestJson('POST', '/host/ollama/models', $body, 60);
	}

	/** CSRF required */
	public function imagePull(): DataResponse {
		$body = $this->jsonBody();
		return $this->requestJson('POST', '/docker/images/pull', [
			'image' => (string) ($body['image'] ?? ''),
		], self::OPS_JOB_LAUNCH_TIMEOUT);
	}

	/** CSRF required */
	public function imageRemove(): DataResponse {
		$body = $this->jsonBody();
		return $this->requestJson('POST', '/docker/images/remove', [
			'ref' => (string) ($body['ref'] ?? $body['image'] ?? ''),
		], 120);
	}

	/** CSRF required */
	public function backupRun(): DataResponse {
		return $this->requestJson('POST', '/ops/backup/run', [], self::OPS_JOB_LAUNCH_TIMEOUT);
	}

	/** CSRF required */
	public function backupDelete(): DataResponse {
		$body = $this->jsonBody();
		return $this->requestJson('POST', '/ops/backup/delete', [
			'file' => (string) ($body['file'] ?? $body['name'] ?? ''),
		]);
	}

	/** CSRF required */
	public function systemdRestart(): DataResponse {
		$body = $this->jsonBody();
		return $this->requestJson('POST', '/host/systemd/restart', [
			'unit' => (string) ($body['unit'] ?? ''),
		]);
	}

	#[NoCSRFRequired]
	public function services(): DataResponse {
		return $this->getJson('/services/probe', 60);
	}

	#[NoCSRFRequired]
	public function hostUpdates(): DataResponse {
		return $this->getJson('/host/updates', 60);
	}

	#[NoCSRFRequired]
	public function hostHistory(): DataResponse {
		$limit = (int) $this->request->getParam('limit', '900');
		$limit = max(1, min($limit, 5000));
		return $this->getJson('/host/history?limit=' . $limit, 30);
	}

	#[NoCSRFRequired]
	public function opsTimeline(): DataResponse {
		$hours = (int) $this->request->getParam('hours', '24');
		$hours = max(1, min($hours, 336));
		return $this->getJson('/ops/timeline?hours=' . $hours, 30);
	}

	#[NoCSRFRequired]
	public function jobs(): DataResponse {
		return $this->getJson('/jobs');
	}

	#[NoCSRFRequired]
	public function job(string $id): DataResponse {
		return $this->getJson('/jobs/' . rawurlencode($id));
	}

	/**
	 * CSRF required — starts detached work on the host.
	 *
	 * The sidecar hands these to systemd so they outlive both this request and
	 * the sidecar itself; an apt upgrade restarts dockerd and would otherwise
	 * kill the container running it.
	 */
	public function jobStart(string $kind): DataResponse {
		return $this->requestJson('POST', '/jobs/' . rawurlencode($kind), $this->jsonBody(), 60);
	}

	#[NoCSRFRequired]
	public function tools(): DataResponse {
		return new DataResponse($this->endpoints->buildToolsPayload());
	}
}

/**
 * Ten command requests per minute per user.
 * APCu when the extension is loaded, otherwise memory in this process.
 * The controller test seam is setWorkboardRateLimit(), not a constructor param.
 */
final class WorkboardCommandRateLimit {
	public const LIMIT = 10;
	public const WINDOW = 60;
	private const PREFIX = 'nc_tower_wb_cmd_';

	/**
	 * How long a crashed holder may keep the lock. The critical section is one
	 * fetch, a short prune, and one store. The TTL only covers a process that
	 * dies between the atomic add and the delete.
	 */
	private const LOCK_TTL = 5;

	/**
	 * A request under the limit waits out another request's critical section
	 * instead of being denied. When the wait is exhausted the call fails closed.
	 */
	private const LOCK_ATTEMPTS = 20;
	private const LOCK_SPIN_US = 1000;

	/** @var array<string, list<int>> */
	private static array $memory = [];

	public static function allow(string $userId, ?int $now = null): bool {
		$now = $now ?? time();
		$key = self::PREFIX . hash('sha256', $userId);
		if (self::apcuAvailable()) {
			return self::allowApcu($key, $now);
		}
		return self::allowMemory($key, $now);
	}

	/** @var callable(string):bool|null */
	private static $apcuLock = null;

	/** @var callable(string):bool|null */
	private static $apcuUnlock = null;

	/** @var callable(string,array<string,mixed>,int):bool|null */
	private static $apcuStore = null;

	/** @var callable(string,bool&):mixed|null */
	private static $apcuFetch = null;

	/**
	 * Test seam: inject APCu primitives so the lock path is exercised in
	 * process (no APCu extension, no live Nextcloud). Each callable mirrors the
	 * native signature it replaces; pass null to restore the native function.
	 *
	 * @param callable(string):bool|null $lock
	 * @param callable(string):bool|null $unlock
	 * @param callable(string,array<string,mixed>,int):bool|null $store
	 * @param callable(string,bool&):mixed|null $fetch
	 */
	public static function setApcuSeam(?callable $lock, ?callable $unlock, ?callable $store, ?callable $fetch): void {
		self::$apcuLock = $lock;
		self::$apcuUnlock = $unlock;
		self::$apcuStore = $store;
		self::$apcuFetch = $fetch;
		self::$apcuSeamActive = $lock !== null || $unlock !== null || $store !== null || $fetch !== null;
	}

	/** @var bool */
	private static $apcuSeamActive = false;

	public static function resetMemory(): void {
		self::$memory = [];
	}

	private static function apcuAvailable(): bool {
		if (self::$apcuSeamActive) {
			return true;
		}
		// apcu_add is the lock. Without it the shared path cannot be updated
		// safely, so this request uses the in-process limiter instead.
		return function_exists('apcu_fetch')
			&& function_exists('apcu_store')
			&& function_exists('apcu_add')
			&& function_exists('apcu_delete');
	}

	/** @param array<string,mixed> $value */
	private static function apcuStore(string $key, array $value, int $ttl): bool {
		if (self::$apcuStore !== null) {
			return (self::$apcuStore)($key, $value, $ttl);
		}
		return apcu_store($key, $value, $ttl);
	}

	/** @param bool& $ok */
	private static function apcuFetch(string $key, bool &$ok): mixed {
		if (self::$apcuFetch !== null) {
			return (self::$apcuFetch)($key, $ok);
		}
		return apcu_fetch($key, $ok);
	}

	private static function lockKey(string $key): string {
		return $key . ':lock';
	}

	private static function acquireApcuLock(string $key): bool {
		if (self::$apcuLock !== null) {
			return (self::$apcuLock)($key);
		}
		// APCu has no lock function. apcu_add stores only when the key is
		// absent, so two requests cannot both observe the same hit list and
		// both insert. A missing primitive or a lock that stays held fails
		// closed: the caller must not silently allow.
		if (!function_exists('apcu_add')) {
			return false;
		}
		$lockKey = self::lockKey($key);
		for ($attempt = 0; $attempt < self::LOCK_ATTEMPTS; $attempt++) {
			if (apcu_add($lockKey, 1, self::LOCK_TTL)) {
				return true;
			}
			if ($attempt + 1 < self::LOCK_ATTEMPTS) {
				usleep(self::LOCK_SPIN_US);
			}
		}
		return false;
	}

	private static function releaseApcuLock(string $key): void {
		if (self::$apcuUnlock !== null) {
			(self::$apcuUnlock)($key);
			return;
		}
		if (function_exists('apcu_delete')) {
			apcu_delete(self::lockKey($key));
		}
	}

	private static function allowMemory(string $key, int $now): bool {
		$hits = self::$memory[$key] ?? [];
		$fresh = [];
		foreach ($hits as $ts) {
			if (is_int($ts) && ($now - $ts) < self::WINDOW) {
				$fresh[] = $ts;
			}
		}
		if (count($fresh) >= self::LIMIT) {
			self::$memory[$key] = $fresh;
			return false;
		}
		$fresh[] = $now;
		self::$memory[$key] = $fresh;
		return true;
	}

	/** @param list<int> $hits */
	private static function allowApcu(string $key, int $now): bool {
		// fetch / prune / store is a read-modify-write on a shared counter. Two
		// concurrent POSTs could both read 9 hits and both store a 10th, so more
		// than LIMIT requests per WINDOW would pass. apcu_add takes a short-lived
		// lock around the whole update. If that lock cannot be taken, fail closed
		// for this request (never silently allow) and let the caller retry.
		if (!self::acquireApcuLock($key)) {
			return false;
		}
		try {
			$ok = false;
			$hits = self::apcuFetch($key, $ok);
			$fresh = [];
			if ($ok && is_array($hits)) {
				foreach ($hits as $ts) {
					if (is_int($ts) && ($now - $ts) < self::WINDOW) {
						$fresh[] = $ts;
					}
				}
			}
			if (count($fresh) >= self::LIMIT) {
				self::apcuStore($key, $fresh, self::WINDOW);
				return false;
			}
			$fresh[] = $now;
			self::apcuStore($key, $fresh, self::WINDOW);
			return true;
		} finally {
			self::releaseApcuLock($key);
		}
	}
}
