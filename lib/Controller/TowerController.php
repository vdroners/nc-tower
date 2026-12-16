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
	// Sidecar recreate budget without pull: Compose path worst case 378s (compose up 240s + settle 3s + rollback 135s) + 30s margin
	private const CONTAINER_RECREATE_TIMEOUT = 410;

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
	 * View allowlist for board.dispatch. Drops keys this list does not name,
	 * cuts long text, and masks a value shaped like a key. Null stays null
	 * ("no reading"). An empty list stays empty ("none").
	 *
	 * workboard() does not call this. The sidecar already allowlists the block
	 * on the unsliced GET, and rewriting that DataResponse would re-encode the
	 * body under an ETag the sidecar computed. This method does not read the
	 * queue file and does not add a route.
	 *
	 * @return array<string,mixed>|null
	 */
	public static function whitelistDispatch(mixed $block): mixed {
		if ($block === null || !is_array($block) || array_is_list($block)) {
			return null;
		}
		$out = self::dispatchApply($block, ['o', self::dispatchTopSpec()]);
		if ($out === self::dispatchDrop() || !is_array($out)) {
			return null;
		}
		if (isset($block['slices']) && is_array($block['slices']) && count($block['slices']) > 300) {
			$out['truncated'] = true;
		}
		return $out;
	}

	private static function dispatchDrop(): object {
		static $drop;
		return $drop ??= new \stdClass();
	}

	/** @return array<string,mixed> */
	private static function dispatchTopSpec(): array {
		return [
			'schema' => 'i',
			'read_at' => 'ni',
			'queue_mtime' => 'ni',
			'read' => 'nb',
			'count' => 'nn',
			'truncated' => 'b',
			'inputs' => ['o', ['chains' => 'nb', 'tick_state' => 'nb', 'held' => 'nb']],
			'slices' => ['l', self::dispatchSliceSpec(), 300],
			'needs_sarge' => ['r', self::dispatchNeedSpec(), 100],
			'landed' => ['r', self::dispatchLandedSpec(), 50],
			'alerts' => ['r', self::dispatchAlertSpec(), 100],
		];
	}

	/** @return array{0:string,1:array<string,mixed>} */
	private static function dispatchSliceSpec(): array {
		return ['o', [
			'id' => 's:80',
			'column' => 'e:queued,building,review,fix,merging,landed,held',
			'step' => ['o', ['name' => 's:20', 'label' => 's:40', 'round' => 'ni']],
			'round' => 'ni',
			'waiting' => ['o', ['kind' => 's:40', 'text' => 's:140']],
			'priority' => 's:40',
			'repo' => 's:60',
			'branch' => 's:80',
			'chain' => 's:60',
			'land' => ['o', [
				'state' => 's:40',
				'allow_sensitive_land' => 'nb',
				'allow_sensitive_land_by' => 's:80',
				'requires' => 's:120',
				'push_policy' => 's:20',
			]],
			'free_rescue' => ['o', ['id' => 's:80', 'at' => 's:32', 'time' => 's:32', 'why' => 's:120']],
			'self_review' => 'nb',
			'queue_pos' => ['o', ['pos' => 'ni', 'of' => 'ni', 'lane' => 's:40', 'role' => 's:40']],
		]];
	}

	/** @return array{0:string,1:array<string,string>} */
	private static function dispatchNeedSpec(): array {
		return ['o', [
			'id' => 's:100', 'kind' => 's:40', 'slice' => 's:80', 'branch' => 's:80',
			'repo' => 's:60', 'since' => 's:32', 'detail' => 's:160',
		]];
	}

	/** @return array{0:string,1:array<string,string>} */
	private static function dispatchLandedSpec(): array {
		return ['o', [
			'slice' => 's:80', 'outcome' => 's:40', 'branch' => 's:80', 'repo' => 's:60',
			'commit' => 's:40', 'ts' => 's:32', 'note' => 's:120',
		]];
	}

	/** @return array{0:string,1:array<string,string>} */
	private static function dispatchAlertSpec(): array {
		return ['o', [
			'id' => 's:100', 'kind' => 's:40', 'severity' => 's:40',
			'slice' => 's:80', 'ts' => 's:32', 'text' => 's:160',
		]];
	}

	private static function maskDispatchSecret(string $value): string {
		$masked = preg_replace(
			[
				'/(?<![A-Za-z0-9_-])sk-[A-Za-z0-9_-]{4,}/',
				'/(?<![A-Za-z0-9_-])xai-[A-Za-z0-9_-]{4,}/',
				'/(?<![A-Za-z0-9_-])gh[po]_[A-Za-z0-9_]{8,}/',
				'/(?<![A-Za-z0-9_-])AIza[A-Za-z0-9_-]{20,}/',
				'/(?<![A-Za-z0-9_-])nvapi-[A-Za-z0-9_-]{8,}/',
				'/(?i)bearer\s+\S+/',
			],
			'[MASKED]',
			$value
		);
		return is_string($masked) ? $masked : $value;
	}

	private static function dispatchCut(string $value, int $cap): string {
		if (function_exists('mb_substr')) {
			return mb_substr($value, 0, $cap, 'UTF-8');
		}
		return substr($value, 0, $cap);
	}

	private static function dispatchApply(mixed $value, mixed $spec): mixed {
		if ($spec === 'i') {
			return is_int($value) ? $value : self::dispatchDrop();
		}
		if ($spec === 'ni') {
			return $value === null || is_int($value) ? $value : self::dispatchDrop();
		}
		if ($spec === 'nn') {
			return is_int($value) && $value >= 0 ? $value : self::dispatchDrop();
		}
		if ($spec === 'b') {
			return is_bool($value) ? $value : self::dispatchDrop();
		}
		if ($spec === 'nb') {
			return $value === null || is_bool($value) ? $value : self::dispatchDrop();
		}
		if (is_string($spec) && str_starts_with($spec, 's:')) {
			if ($value === null) {
				return null;
			}
			if (!is_string($value)) {
				return self::dispatchDrop();
			}
			return self::dispatchCut(self::maskDispatchSecret($value), (int) substr($spec, 2));
		}
		if (is_string($spec) && str_starts_with($spec, 'e:')) {
			$allowed = explode(',', substr($spec, 2));
			return is_string($value) && in_array($value, $allowed, true) ? $value : self::dispatchDrop();
		}
		if (is_array($spec) && ($spec[0] ?? null) === 'o') {
			if ($value === null) {
				return null;
			}
			if (!is_array($value) || array_is_list($value)) {
				return self::dispatchDrop();
			}
			$out = [];
			foreach ($spec[1] as $key => $sub) {
				if (!array_key_exists($key, $value)) {
					continue;
				}
				$cleaned = self::dispatchApply($value[$key], $sub);
				if ($cleaned === self::dispatchDrop()) {
					continue;
				}
				if ($cleaned === [] && is_array($sub) && ($sub[0] ?? null) === 'o') {
					continue;
				}
				$out[$key] = $cleaned;
			}
			return $out;
		}
		if (is_array($spec) && ($spec[0] ?? null) === 'l') {
			if ($value === null) {
				return null;
			}
			if (!is_array($value) || !array_is_list($value)) {
				return self::dispatchDrop();
			}
			$cap = (int) $spec[2];
			$out = [];
			$seen = 0;
			foreach ($value as $row) {
				if ($seen >= $cap) {
					break;
				}
				$seen++;
				$cleaned = self::dispatchApply($row, $spec[1]);
				if ($cleaned === self::dispatchDrop() || $cleaned === [] || $cleaned === null) {
					continue;
				}
				$out[] = $cleaned;
			}
			return $out;
		}
		if (is_array($spec) && ($spec[0] ?? null) === 'r') {
			if ($value === null) {
				return null;
			}
			if (!is_array($value) || array_is_list($value)) {
				return self::dispatchDrop();
			}
			$cap = (int) $spec[2];
			$out = [];
			if (array_key_exists('read', $value)) {
				$read = self::dispatchApply($value['read'], 'nb');
				if ($read !== self::dispatchDrop()) {
					$out['read'] = $read;
				}
			}
			if (array_key_exists('items', $value)) {
				if ($value['items'] === null) {
					$out['items'] = null;
				} else {
					$items = self::dispatchApply($value['items'], ['l', $spec[1], $cap]);
					if ($items !== self::dispatchDrop()) {
						$out['items'] = $items;
						if (is_array($value['items']) && count($value['items']) > $cap) {
							$out['truncated'] = true;
						}
					}
				}
			}
			if (!array_key_exists('truncated', $out) && array_key_exists('truncated', $value)) {
				$flag = self::dispatchApply($value['truncated'], 'b');
				if ($flag !== self::dispatchDrop()) {
					$out['truncated'] = $flag;
				}
			}
			if (array_key_exists('count', $value)) {
				$count = self::dispatchApply($value['count'], 'nn');
				if ($count !== self::dispatchDrop()) {
					$out['count'] = $count;
				}
			}
			return $out;
		}
		return self::dispatchDrop();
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
		// WP-S1: hard limits and the allowlist run here first. The sidecar and
		// the host runner repeat them; this layer only ever refuses more.
		$refusal = self::workboardCommandRefusal($body, time());
		if ($refusal !== null) {
			$this->logWorkboardRefusal($userId, $body['verb'] ?? null, $refusal);
			return new DataResponse(['ok' => false, 'error' => 'bad_request', 'reason' => $refusal], 400);
		}
		unset($body['user']);
		$body['user'] = $userId;
		// An empty PHP array encodes as a JSON list; args is always an object.
		$body['args'] = (object) $body['args'];
		return $this->requestJson('POST', '/ops/workboard/command', $body, 30);
	}

	/**
	 * Read-only preview (facts, blockers, typed phrase, hash). Writes nothing.
	 * Only `verb` plus that verb's own arg names are forwarded.
	 */
	#[NoCSRFRequired]
	public function workboardPreview(): DataResponse {
		$denied = $this->requireGroupAccess();
		if ($denied !== null) {
			return $denied;
		}
		$params = [];
		foreach ($this->request->getParams() as $key => $value) {
			if ($key === '_route' || $key === 'requesttoken') {
				continue;
			}
			$params[$key] = $value;
		}
		if (self::workboardRepeatedKey((string) ($_SERVER['QUERY_STRING'] ?? ''))) {
			// Fix r2 S8: reported like every other preview refusal (verb token only).
			$this->logWorkboardRefusal($this->userSession->getUser()?->getUID() ?? '', $params['verb'] ?? null, 'repeated_key');
			return new DataResponse(['ok' => false, 'error' => 'bad_request', 'reason' => 'repeated_key'], 400);
		}
		$query = self::workboardPreviewQuery($params, time());
		if (!is_string($query)) {
			$reason = is_array($query) ? $query['reason'] : 'bad_query';
			$this->logWorkboardRefusal($this->userSession->getUser()?->getUID() ?? '', $params['verb'] ?? null, $reason);
			return new DataResponse(['ok' => false, 'error' => 'bad_request', 'reason' => $reason], 400);
		}
		return $this->getJson('/ops/workboard/preview' . $query, 15);
	}

	/** Read-only audit tail (approvals and command history). */
	#[NoCSRFRequired]
	public function workboardAudit(): DataResponse {
		$denied = $this->requireGroupAccess();
		if ($denied !== null) {
			return $denied;
		}
		$params = [];
		foreach ($this->request->getParams() as $key => $value) {
			if ($key === '_route' || $key === 'requesttoken') {
				continue;
			}
			$params[$key] = $value;
		}
		$limit = self::workboardAuditLimit($params);
		if ($limit === null || self::workboardRepeatedKey((string) ($_SERVER['QUERY_STRING'] ?? ''))) {
			return new DataResponse(['ok' => false, 'error' => 'bad_request', 'reason' => 'bad_limit'], 400);
		}
		return $this->getJson('/ops/workboard/audit?limit=' . $limit, 15);
	}

	private function logWorkboardRefusal(string $userId, $verb, string $reason): void {
		$report = self::workboardRefusalReport($userId, $verb, $reason);
		$this->logger->warning('workboard command refused at PHP', [
			'app' => 'nc_tower',
			'user' => $userId,
			'verb' => $report['verb'],
			'reason' => $report['reason'],
		]);
		// Fix R6d: the canonical audit gets PHP-layer refusals too, through the
		// sidecar mirror the host runner ingests. Best effort.
		self::workboardSendRefusal($this->sidecarBase(), $this->sidecarToken(), $report);
	}

	/**
	 * The only fields a PHP refusal report carries: a safe verb token, the
	 * session user (or '' if it is not a plain token), a safe reason word.
	 *
	 * @return array{verb:string,user:string,reason:string}
	 */
	public static function workboardRefusalReport(string $userId, $verb, string $reason): array {
		return [
			'verb' => is_string($verb) && preg_match('/^[a-z0-9_]{1,40}$/D', $verb) === 1 ? $verb : 'invalid',
			'user' => preg_match('/^[A-Za-z0-9][A-Za-z0-9._@-]{0,63}$/D', $userId) === 1 ? $userId : '',
			'reason' => self::workboardSafeReason($reason),
		];
	}

	/** @var (callable(string, array<string,string>): void)|null */
	private static $workboardRefusalSink = null;

	/**
	 * Test seam for the refusal report (static, not a constructor argument:
	 * Nextcloud would autowire an optional service param, trap 70).
	 *
	 * @param (callable(string, array<string,string>): void)|null $sink
	 */
	public static function setWorkboardRefusalSink(?callable $sink): void {
		self::$workboardRefusalSink = $sink;
	}

	/**
	 * POST /ops/workboard/refusal, server to server: same token header as the
	 * other sidecar POSTs, 2 s timeout, every failure ignored. Never throws.
	 *
	 * @param array{verb:string,user:string,reason:string} $report
	 */
	public static function workboardSendRefusal(string $base, string $token, array $report): void {
		$body = [
			'verb' => (string) ($report['verb'] ?? 'invalid'),
			'user' => (string) ($report['user'] ?? ''),
			'reason' => (string) ($report['reason'] ?? 'invalid'),
		];
		try {
			if (self::$workboardRefusalSink !== null) {
				(self::$workboardRefusalSink)('/ops/workboard/refusal', $body);
				return;
			}
			if ($token === '' || !function_exists('curl_init')) {
				return;
			}
			$ch = curl_init($base . '/ops/workboard/refusal');
			if ($ch === false) {
				return;
			}
			curl_setopt_array($ch, [
				CURLOPT_RETURNTRANSFER => true,
				CURLOPT_CONNECTTIMEOUT => 2,
				CURLOPT_TIMEOUT => 2,
				CURLOPT_CUSTOMREQUEST => 'POST',
				CURLOPT_HTTPHEADER => ['Accept: application/json', 'Content-Type: application/json', 'X-Ops-Token: ' . $token],
				CURLOPT_POSTFIELDS => json_encode($body),
			]);
			curl_exec($ch);
			curl_close($ch);
		} catch (\Throwable $e) {
			// Best effort: the Nextcloud log line above already exists.
		}
	}

	// ---- WP-S1 hard limits (Sarge 9:21 and 9:36 AM PT 12/3) ----------------
	// Code, not config. Same table as sidecar/workboard_command.py; both are
	// pinned to tests/fixtures/workboard-hard-limits.json (trap 28).

	public const WORKBOARD_NEVER_VERBS = [
		'aircraft', 'approve_overage_p1', 'arm', 'bump_version', 'container_restart', 'deploy', 'disarm',
		'edit_prompt', 'force_push', 'gate_skip', 'gateway', 'gateway_restart', 'gcs_sitl', 'launch_opus',
		'merge', 'opus', 'overage_p1', 'p1_overage', 'push', 'read_secret', 'rebase', 'release', 'restart',
		'restart_container', 'restart_gateway', 'restart_service', 'run_prompt', 'shell', 'sign',
		'skip_gate', 'vehicle_command', 'version_bump',
	];
	/** Compared after lowercasing and dropping everything but [a-z0-9]. */
	public const WORKBOARD_NEVER_ACCOUNTS = ['claudep1', 'claudeteam', 'p1', 'profile1', 'team'];
	public const WORKBOARD_RETIRED_VERBS = ['approve_deploy', 'fu_queue_pause', 'fu_queue_resume', 'reorder_queue'];
	public const WORKBOARD_OVERAGE_ACCOUNTS = ['p2', 'codex', 'cursor'];
	public const WORKBOARD_TEXT_MAX = 500;
	public const WORKBOARD_OVERAGE_MAX_S = 43200;
	public const WORKBOARD_BODY_FIELDS = [
		'verb', 'args', 'user', 'idempotency_key', 'confirm_text', 'reason', 'note', 'preview_hash', 'preview_at',
	];
	public const WORKBOARD_VERBS = [
		'ack_problem' => ['class' => 'C0', 'args' => ['item' => 'id'], 'optional' => []],
		'mark_grade' => ['class' => 'C1', 'args' => ['item' => 'id', 'grade' => 'grade'], 'optional' => []],
		'answer_needs_sarge' => ['class' => 'C1', 'args' => ['id' => 'id'], 'optional' => []],
		'stop_job' => ['class' => 'C2', 'args' => ['item' => 'id'], 'optional' => []],
		'requeue_findings' => ['class' => 'C2', 'args' => ['item' => 'id'], 'optional' => ['builder' => 'builder']],
		'move_builder' => ['class' => 'C2', 'args' => ['row' => 'id', 'builder' => 'builder'], 'optional' => []],
		'pushdeploy_pause' => ['class' => 'C1', 'args' => [], 'optional' => []],
		'pushdeploy_resume' => ['class' => 'C3', 'args' => [], 'optional' => []],
		'pushdeploy_run_now' => ['class' => 'C3', 'args' => ['repo' => 'repo'], 'optional' => ['mode' => 'pd_mode']],
		'pushdeploy_clear_flag' => ['class' => 'C2', 'args' => ['flag' => 'flag'], 'optional' => []],
		'approve_overage' => ['class' => 'C3', 'args' => ['account' => 'account', 'until' => 'until'], 'optional' => []],
		'revoke_overage' => ['class' => 'C1', 'args' => ['account' => 'account'], 'optional' => []],
		// Plan 6.2: a sooner until is one confirm (fix R7). The sidecar and the
		// runner refuse anything that is not a shortening of an active approval.
		'shorten_overage' => ['class' => 'C1', 'args' => ['account' => 'account', 'until' => 'until'], 'optional' => []],
	];
	private const WORKBOARD_KIND_RE = [
		'id' => '/^[a-z0-9][a-z0-9._-]{0,79}$/D',
		'builder' => '/^(grok|cursor|openclaw)$/D',
		'grade' => '/^[ABCDF]$/D',
		'repo' => '/^(gcs|tower)$/D',
		'pd_mode' => '/^(push-only|deploy-only)$/D',
		'flag' => '/^(stop|pushdeploy)-[a-z0-9][a-z0-9._-]{0,79}$/D',
		'account' => '/^(p2|codex|cursor)$/D',
	];

	public static function workboardNeverAccount($value): bool {
		if (!is_string($value)) {
			return false;
		}
		$folded = preg_replace('/[^a-z0-9]/', '', strtolower($value));
		return in_array($folded, self::WORKBOARD_NEVER_ACCOUNTS, true);
	}

	/** Epoch seconds for the one documented form (YYYY-MM-DDTHH:MM:SSZ), else null. */
	public static function workboardParseUntil($value): ?int {
		if (!is_string($value) || preg_match('/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/D', $value) !== 1) {
			return null;
		}
		$dt = \DateTimeImmutable::createFromFormat('!Y-m-d\TH:i:s\Z', $value, new \DateTimeZone('UTC'));
		if ($dt === false || $dt->format('Y-m-d\TH:i:s\Z') !== $value) {
			return null;
		}
		return $dt->getTimestamp();
	}

	public static function workboardVerbRefusal($verb): ?string {
		if (!is_string($verb)) {
			return 'bad_type:verb';
		}
		if (in_array($verb, self::WORKBOARD_NEVER_VERBS, true) || self::workboardNeverAccount($verb)) {
			return 'never_verb';
		}
		if (in_array($verb, self::WORKBOARD_RETIRED_VERBS, true)) {
			return 'retired_verb';
		}
		if (!array_key_exists($verb, self::WORKBOARD_VERBS)) {
			return 'unknown_verb';
		}
		return null;
	}

	/** Same order and reasons as workboard_command._check_args + check_until. */
	public static function workboardArgsRefusal(string $verb, $args, int $now): ?string {
		if (!is_array($args) || ($args !== [] && array_is_list($args))) {
			return 'bad_type:args';
		}
		$spec = self::WORKBOARD_VERBS[$verb];
		$kinds = $spec['args'] + $spec['optional'];
		foreach ($args as $key => $_) {
			if (!array_key_exists((string) $key, $kinds)) {
				return 'extra_arg:' . $key;
			}
		}
		foreach ($kinds as $key => $kind) {
			if (!array_key_exists($key, $args)) {
				if (array_key_exists($key, $spec['args'])) {
					return 'missing_arg:' . $key;
				}
				continue;
			}
			$value = $args[$key];
			if (!is_string($value)) {
				return 'bad_type:' . $key;
			}
			if ($kind === 'account' && self::workboardNeverAccount($value)) {
				return 'never_account';
			}
			if ($kind === 'until') {
				if (self::workboardParseUntil($value) === null) {
					return 'bad_arg:' . $key;
				}
				continue;
			}
			if (preg_match(self::WORKBOARD_KIND_RE[$kind], $value) !== 1) {
				return 'bad_arg:' . $key;
			}
		}
		if (array_key_exists('until', $args)) {
			$until = (int) self::workboardParseUntil($args['until']);
			if ($until <= $now) {
				return 'until_past';
			}
			if ($until - $now > self::WORKBOARD_OVERAGE_MAX_S) {
				return 'until_over_cap';
			}
		}
		return null;
	}

	private static function workboardTextLength(string $value): int {
		if (function_exists('mb_strlen')) {
			return mb_strlen($value, 'UTF-8');
		}
		return (int) preg_match_all('/./su', $value);
	}

	/**
	 * Null when the POST body may go on to the sidecar, else the refusal word.
	 * The sidecar still checks the user, idempotency key, typed phrase and
	 * preview hash; this layer refuses never-verbs, retired verbs, forged
	 * args, over-long text and an out-of-window `until`.
	 *
	 * @param array<string,mixed> $body
	 */
	public static function workboardCommandRefusal(array $body, int $now): ?string {
		$extra = array_values(array_diff(array_map('strval', array_keys($body)), self::WORKBOARD_BODY_FIELDS));
		if ($extra !== []) {
			sort($extra, SORT_STRING);
			return 'extra_field:' . $extra[0];
		}
		if (!array_key_exists('verb', $body)) {
			return 'missing_field:verb';
		}
		$refusal = self::workboardVerbRefusal($body['verb']);
		if ($refusal !== null) {
			return $refusal;
		}
		if (!array_key_exists('args', $body)) {
			return 'missing_field:args';
		}
		$argsRefusal = self::workboardArgsRefusal($body['verb'], $body['args'], $now);
		foreach (['confirm_text', 'reason', 'note'] as $field) {
			if (!array_key_exists($field, $body) || $body[$field] === null) {
				continue;
			}
			if (!is_string($body[$field])) {
				return $argsRefusal ?? 'bad_type:' . $field;
			}
			if (self::workboardTextLength($body[$field]) > self::WORKBOARD_TEXT_MAX) {
				return $argsRefusal ?? 'text_too_long:' . $field;
			}
		}
		return $argsRefusal;
	}

	/**
	 * '?verb=...&<arg>=...' for the sidecar preview, or ['reason' => ...].
	 *
	 * @param array<string,mixed> $params
	 * @return string|array{reason:string}
	 */
	public static function workboardPreviewQuery(array $params, int $now) {
		if (!array_key_exists('verb', $params)) {
			return ['reason' => 'missing_field:verb'];
		}
		$verb = $params['verb'];
		$refusal = self::workboardVerbRefusal($verb);
		if ($refusal !== null) {
			return ['reason' => $refusal];
		}
		$args = $params;
		unset($args['verb']);
		$refusal = self::workboardArgsRefusal($verb, $args, $now);
		if ($refusal !== null) {
			return ['reason' => $refusal];
		}
		return '?' . http_build_query(['verb' => $verb] + $args, '', '&', PHP_QUERY_RFC3986);
	}

	/** @param array<string,mixed> $params */
	public static function workboardAuditLimit(array $params): ?string {
		foreach ($params as $key => $_) {
			if ($key !== 'limit') {
				return null;
			}
		}
		$v = $params['limit'] ?? '100';
		if ((!is_string($v) && !is_int($v)) || preg_match('/^[0-9]{1,3}$/D', (string) $v) !== 1) {
			return null;
		}
		$n = (int) $v;
		return $n >= 1 && $n <= 500 ? (string) $n : null;
	}

	public static function workboardSafeReason(string $reason): string {
		if (preg_match('/^[a-z0-9_]{1,40}(:[A-Za-z0-9._-]{1,40})?$/D', $reason) === 1) {
			return $reason;
		}
		$head = explode(':', $reason, 2)[0];
		return preg_match('/^[a-z0-9_]{1,40}$/D', $head) === 1 ? $head : 'invalid';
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
		return $this->requestJson('POST', '/containers/' . rawurlencode($name) . '/recreate', $payload, self::CONTAINER_RECREATE_TIMEOUT);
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
