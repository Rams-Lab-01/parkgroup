"""Read-only PGRE client: only whitelisted read methods can be called. Credentials from env vars only."""
import os, xmlrpc.client

READ_ONLY = {'search_read', 'read', 'search', 'search_count', 'fields_get', 'read_group'}


class PGRE:
    def __init__(self):
        self.url = os.environ['PGRE_URL'].rstrip('/')
        self.db, self.user, self.key = os.environ['PGRE_DB'], os.environ['PGRE_LOGIN'], os.environ['PGRE_KEY']
        common = xmlrpc.client.ServerProxy(f'{self.url}/xmlrpc/2/common', allow_none=True)
        self.version = common.version()['server_version']
        self.uid = common.authenticate(self.db, self.user, self.key, {})
        if not self.uid:
            raise SystemExit('authentication failed')
        self.m = xmlrpc.client.ServerProxy(f'{self.url}/xmlrpc/2/object', allow_none=True)

    def call(self, model, method, *args, **kw):
        if method not in READ_ONLY:  # hard stop: this client never writes
            raise PermissionError(f'{method} is not a read method')
        return self.m.execute_kw(self.db, self.uid, self.key, model, method, list(args), kw)


if __name__ == '__main__':
    c = PGRE()
    comps = c.call('res.company', 'search_read', [], fields=['id', 'name'])
    print('server', c.version, 'uid', c.uid, 'companies', len(comps))
    for x in comps: print(' ', x['id'], x['name'])
