import logging
import re
import time
from typing import Any, Generator, Optional, Sequence

import requests

_logger = logging.getLogger(__name__)

# Regexes for field access error parsing (mirrored from pgre_client.py)
_ACCESS_RIGHTS_RE = re.compile(r'access the fields ["\']([^"\']+)["\']', re.IGNORECASE)
_INVALID_FIELD_RE = re.compile(r"Invalid field '?([A-Za-z_][A-Za-z0-9_.]*)'?")

FIELD_ERROR_KEEP = 20_000


class PgreRemoteError(Exception):
    """Raised when a remote call fails irrecoverably."""
    pass


def _is_field_error(message: str) -> bool:
    return bool(_ACCESS_RIGHTS_RE.search(message) or _INVALID_FIELD_RE.search(message))


def _extract_inaccessible_fields(message: str) -> list[str]:
    """Pull offending field names out of an Odoo error message."""
    found: list[str] = []
    for m in _ACCESS_RIGHTS_RE.finditer(message):
        found.extend(f.strip() for f in m.group(1).split(",") if f.strip())
    for m in _INVALID_FIELD_RE.finditer(message):
        found.append(m.group(1).strip())
    # Deduplicate, preserve order, drop 'id'
    seen = set()
    out = []
    for f in found:
        if f and f != 'id' and f not in seen:
            seen.add(f)
            out.append(f)
    return out


class PgreRemote:
    """JSON-RPC client for the remote PGRE Odoo 18 instance."""

    DEFAULT_URL = 'https://pgre.odoo.com'
    DEFAULT_DB = 'pgre-main-23539443'
    DEFAULT_PAGE = 500
    DEFAULT_TIMEOUT = 60
    MAX_RETRIES = 3

    def __init__(
        self,
        url: Optional[str] = None,
        db: Optional[str] = None,
        login: Optional[str] = None,
        api_key: Optional[str] = None,
        timeout: int = DEFAULT_TIMEOUT,
        page: int = DEFAULT_PAGE,
    ):
        self.url = (url or self.DEFAULT_URL).rstrip('/')
        self.db = db or self.DEFAULT_DB
        self.login = login
        self.api_key = api_key
        self.timeout = timeout
        self.page = page
        self._session = requests.Session()
        self._session.headers.update({
            'Content-Type': 'application/json',
            'Accept': 'application/json',
            'User-Agent': 'sgc-pgre-sync/1.0',
        })
        self._uid: Optional[int] = None
        self._jsonrpc_id = 0

    # ----------------------------------------------------------------------
    # Authentication
    # ----------------------------------------------------------------------
    def authenticate(self) -> int:
        """Login via /jsonrpc common.authenticate and cache uid."""
        if self._uid is not None:
            return self._uid

        if not self.login or not self.api_key:
            raise PgreRemoteError('Missing login or api_key for PGRE remote authentication')

        payload = {
            'jsonrpc': '2.0',
            'method': 'call',
            'params': {
                'service': 'common',
                'method': 'authenticate',
                'args': [self.db, self.login, self.api_key, {}],
            },
            'id': self._next_id(),
        }
        resp = self._post(payload)
        uid = resp.get('result')
        if not uid:
            raise PgreRemoteError('Authentication failed: invalid credentials or no access to database')
        self._uid = int(uid)
        _logger.info('PGRE remote authenticated (uid=%s, db=%s)', self._uid, self.db)
        return self._uid

    def _next_id(self) -> int:
        self._jsonrpc_id += 1
        return self._jsonrpc_id

    # ----------------------------------------------------------------------
    # Low-level JSON-RPC call
    # ----------------------------------------------------------------------
    def _post(self, payload: dict) -> dict:
        last_exc = None
        for attempt in range(1, self.MAX_RETRIES + 1):
            try:
                resp = self._session.post(
                    f'{self.url}/jsonrpc',
                    json=payload,
                    timeout=self.timeout,
                )
                resp.raise_for_status()
                data = resp.json()
                if data.get('error'):
                    err = data['error']
                    msg = (err.get('data') or {}).get('message') or err.get('message') or 'unknown error'
                    msg = re.sub(r'\s+', ' ', str(msg)).strip()
                    # Keep full message for field errors (they list all unreadable fields)
                    if _is_field_error(msg):
                        raise PgreRemoteError(f"RPC error: {msg[:FIELD_ERROR_KEEP]}")
                    raise PgreRemoteError(f"RPC error: {msg[:600]}")
                return data
            except requests.exceptions.HTTPError as exc:
                last_exc = exc
                if exc.response.status_code in (401, 403):
                    raise PgreRemoteError(f'HTTP {exc.response.status_code}: authentication failed') from exc
                if exc.response.status_code in (408, 429, 500, 502, 503, 504) and attempt < self.MAX_RETRIES:
                    time.sleep(min(2 ** attempt, 20))
                    continue
                raise PgreRemoteError(f'HTTP {exc.response.status_code}: {exc.response.text[:300]}') from exc
            except (requests.exceptions.RequestException, ValueError) as exc:
                last_exc = exc
                if attempt < self.MAX_RETRIES:
                    time.sleep(min(2 ** attempt, 20))
                    continue
        raise PgreRemoteError(f'Request failed after {self.MAX_RETRIES} attempts: {last_exc}')

    # ----------------------------------------------------------------------
    # High-level ORM wrappers
    # ----------------------------------------------------------------------
    def call(self, model: str, method: str, args: Sequence[Any], kwargs: Optional[dict] = None) -> Any:
        """Generic execute_kw wrapper."""
        self.authenticate()
        payload = {
            'jsonrpc': '2.0',
            'method': 'call',
            'params': {
                'service': 'object',
                'method': 'execute_kw',
                'args': [self.db, self._uid, self.api_key, model, method, list(args), kwargs or {}],
            },
            'id': self._next_id(),
        }
        resp = self._post(payload)
        return resp.get('result')

    def search_read(
        self,
        model: str,
        domain: list,
        fields: Sequence[str],
        order: Optional[str] = None,
        batch: Optional[int] = None,
        context: Optional[dict] = None,
    ) -> Generator[dict, None, None]:
        """Generator paging through search_read results.

        Like :meth:`read`, this trims fields the remote rejects instead of
        failing the call: a single field that does not exist on the source
        model (common when the two instances are on different Odoo majors)
        must never abort a whole poll cycle for that model.
        """
        batch = batch or self.page
        working = list(fields)
        offset = 0
        for _round in range(self.MAX_RETRIES):
            try:
                while True:
                    kwargs = {'domain': domain, 'fields': list(working),
                              'limit': batch, 'offset': offset}
                    if order:
                        kwargs['order'] = order
                    if context:
                        kwargs['context'] = context
                    rows = self.call(model, 'search_read', [], kwargs)
                    if not rows:
                        return
                    yield from rows
                    if len(rows) < batch:
                        return
                    offset += batch
            except PgreRemoteError as exc:
                bad = _extract_inaccessible_fields(str(exc))
                present = [f for f in bad if f in working]
                if not present:
                    raise
                for f in present:
                    working.remove(f)
                _logger.warning(
                    'Dropping %d unreadable field(s) on %s.search_read: %s',
                    len(present), model, ', '.join(present[:8])
                    + ('...' if len(present) > 8 else ''))
                offset = 0

    def search_count(self, model: str, domain: list) -> int:
        return int(self.call(model, 'search_count', [], {'domain': domain}) or 0)

    def read(self, model: str, ids: Sequence[int], fields: Sequence[str]) -> list[dict]:
        """Read with field-trim retry on access-rights errors."""
        if not ids:
            return []
        working = list(fields)
        for _attempt in range(self.MAX_RETRIES):
            try:
                return self.call(model, 'read', [list(ids), working]) or []
            except PgreRemoteError as exc:
                bad = _extract_inaccessible_fields(str(exc))
                if not bad:
                    raise
                present = [f for f in bad if f in working]
                if not present:
                    raise
                for f in present:
                    working.remove(f)
                _logger.warning('Dropping %d unreadable field(s) on %s.read: %s',
                                len(present), model, ', '.join(present[:8]) + ('...' if len(present) > 8 else ''))
        return []

    # ----------------------------------------------------------------------
    # Factory from config parameters
    # ----------------------------------------------------------------------
    @classmethod
    def from_env(cls, env) -> 'PgreRemote':
        """Build PgreRemote from ir.config_parameter (sudo)."""
        get = env['ir.config_parameter'].sudo().get_param
        return cls(
            url=get('pgre_sync.url', cls.DEFAULT_URL),
            db=get('pgre_sync.db', cls.DEFAULT_DB),
            login=get('pgre_sync.login'),
            api_key=get('pgre_sync.api_key'),
            timeout=int(get('pgre_sync.timeout', str(cls.DEFAULT_TIMEOUT))),
            page=int(get('pgre_sync.page', str(cls.DEFAULT_PAGE))),
        )