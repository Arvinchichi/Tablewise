"""The HTTP shell: session cookie, request header, and static assets."""
import io
import json
import unittest

import app
from support import ApiCase


class HttpTests(ApiCase):
    def request(self, path, data=None, cookie='', header=True, method=None):
        raw = json.dumps(data or {}).encode()
        env = {'PATH_INFO': path,
               'REQUEST_METHOD': method or ('POST' if data is not None else 'GET'),
               'wsgi.input': io.BytesIO(raw),
               'CONTENT_LENGTH': str(len(raw)),
               'HTTP_COOKIE': cookie}
        if header:
            env['HTTP_X_REQUESTED_WITH'] = 'TableWise'
        captured = []
        body = b''.join(app.application(env, lambda status, headers: captured.extend([status, headers])))
        return captured, body

    def test_login_sets_a_session_and_writes_require_the_header(self):
        status, _ = self.request('/api/login', {'email': 'customer@demo.test', 'password': 'wrong'})
        self.assertTrue(status[0].startswith('401'))
        status, body = self.request('/api/login', {'email': 'customer@demo.test', 'password': 'Demo12345!'})
        self.assertEqual(json.loads(body)['user']['id'], 1)
        cookie = dict(status[1])['Set-Cookie'].split(';')[0]
        self.assertIn('HttpOnly', dict(status[1])['Set-Cookie'])
        _, body = self.request('/api/me', cookie=cookie)
        self.assertEqual(json.loads(body)['user']['id'], 1)
        blocked, _ = self.request('/api/logout', {}, cookie, header=False)
        self.assertTrue(blocked[0].startswith('403'))
        self.request('/api/logout', {}, cookie)
        _, body = self.request('/api/me', cookie=cookie)
        self.assertIsNone(json.loads(body)['user'])

    def test_every_declared_asset_exists_and_is_served(self):
        for path, (name, _) in app.STATIC_FILES.items():
            with self.subTest(path=path):
                self.assertTrue((app.ROOT / 'static' / name).exists(), name)
                status, body = self.request(path)
                self.assertTrue(status[0].startswith('200'), path)
                self.assertTrue(body.strip(), path)
        status, _ = self.request('/static/missing.js')
        self.assertTrue(status[0].startswith('404'))

    def test_page_is_a_single_document_with_no_external_assets(self):
        _, body = self.request('/')
        page = body.decode()
        self.assertNotIn('http://', page.replace('http://127.0.0.1', ''))
        self.assertNotIn('https://', page)
        for asset in ('/core.js', '/manager.js', '/customer.js', '/base.css'):
            self.assertIn(asset, page)


if __name__ == '__main__':
    unittest.main()
