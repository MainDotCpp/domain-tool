"""Config CloudFlare 多账号解析单元测试"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.config import Config


CF_ENV_KEYS = [
    'CLOUDFLARE_API_KEY',
    'CLOUDFLARE_EMAIL',
    'CLOUDFLARE_API_TOKEN',
    'CLOUDFLARE_ACCOUNT_ID',
    'CLOUDFLARE_DEFAULT',
    'CLOUDFLARE_ACCOUNTS_JSON',
    'CLOUDFLARE_OLD_API_KEY',
    'CLOUDFLARE_OLD_EMAIL',
    'CLOUDFLARE_OLD_API_TOKEN',
    'CLOUDFLARE_OLD_ACCOUNT_ID',
    'CLOUDFLARE_NEW_API_KEY',
    'CLOUDFLARE_NEW_EMAIL',
    'CLOUDFLARE_NEW_API_TOKEN',
    'CLOUDFLARE_NEW_ACCOUNT_ID',
]


def _clear_cf_env():
    for key in CF_ENV_KEYS:
        os.environ.pop(key, None)


class TestConfigCfAccounts(unittest.TestCase):
    def setUp(self):
        self._saved = {k: os.environ.get(k) for k in CF_ENV_KEYS}
        _clear_cf_env()
        # 避免加载仓库根目录 .env / config.json
        self._tmpdir = tempfile.TemporaryDirectory()
        self.config_file = str(Path(self._tmpdir.name) / 'config.json')

    def tearDown(self):
        _clear_cf_env()
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmpdir.cleanup()

    def _make_config(self):
        with patch('src.config.load_dotenv'):
            return Config(config_file=self.config_file)

    def test_legacy_single_account_becomes_old_default(self):
        os.environ['CLOUDFLARE_API_KEY'] = 'legacy-key'
        os.environ['CLOUDFLARE_EMAIL'] = 'legacy@example.com'
        os.environ['CLOUDFLARE_ACCOUNT_ID'] = 'acct-legacy'

        cfg = self._make_config()

        self.assertEqual(cfg.get_cf_account_names(), ['old'])
        self.assertEqual(cfg.get_cf_default(), 'old')
        creds = cfg.get_cf_credentials('old')
        self.assertEqual(creds['api_key'], 'legacy-key')
        self.assertEqual(creds['email'], 'legacy@example.com')
        self.assertEqual(creds['account_id'], 'acct-legacy')

    def test_legacy_token_only_becomes_old(self):
        os.environ['CLOUDFLARE_API_TOKEN'] = 'legacy-token'
        os.environ['CLOUDFLARE_ACCOUNT_ID'] = 'acct-token'

        cfg = self._make_config()

        self.assertEqual(cfg.get_cf_default(), 'old')
        creds = cfg.get_cf_credentials('old')
        self.assertEqual(creds['api_token'], 'legacy-token')
        self.assertEqual(creds['account_id'], 'acct-token')

    def test_dual_accounts_default_to_new(self):
        os.environ['CLOUDFLARE_OLD_API_KEY'] = 'old-key'
        os.environ['CLOUDFLARE_OLD_EMAIL'] = 'old@example.com'
        os.environ['CLOUDFLARE_OLD_ACCOUNT_ID'] = 'acct-old'
        os.environ['CLOUDFLARE_NEW_API_KEY'] = 'new-key'
        os.environ['CLOUDFLARE_NEW_EMAIL'] = 'new@example.com'
        os.environ['CLOUDFLARE_NEW_ACCOUNT_ID'] = 'acct-new'

        cfg = self._make_config()

        self.assertCountEqual(cfg.get_cf_account_names(), ['old', 'new'])
        self.assertEqual(cfg.get_cf_default(), 'new')
        self.assertEqual(cfg.get_cf_credentials('old')['api_key'], 'old-key')
        self.assertEqual(cfg.get_cf_credentials('new')['api_key'], 'new-key')

    def test_explicit_default_overrides(self):
        os.environ['CLOUDFLARE_OLD_API_KEY'] = 'old-key'
        os.environ['CLOUDFLARE_OLD_EMAIL'] = 'old@example.com'
        os.environ['CLOUDFLARE_OLD_ACCOUNT_ID'] = 'acct-old'
        os.environ['CLOUDFLARE_NEW_API_KEY'] = 'new-key'
        os.environ['CLOUDFLARE_NEW_EMAIL'] = 'new@example.com'
        os.environ['CLOUDFLARE_NEW_ACCOUNT_ID'] = 'acct-new'
        os.environ['CLOUDFLARE_DEFAULT'] = 'old'

        cfg = self._make_config()
        self.assertEqual(cfg.get_cf_default(), 'old')

    def test_accounts_json_env(self):
        payload = {
            'old': {
                'api_key': 'json-old',
                'email': 'json-old@example.com',
                'account_id': 'acct-json-old',
            },
            'new': {
                'api_token': 'json-new-token',
                'account_id': 'acct-json-new',
            },
        }
        os.environ['CLOUDFLARE_ACCOUNTS_JSON'] = json.dumps(payload)

        cfg = self._make_config()

        self.assertCountEqual(cfg.get_cf_account_names(), ['old', 'new'])
        self.assertEqual(cfg.get_cf_default(), 'new')
        self.assertEqual(cfg.get_cf_credentials('new')['api_token'], 'json-new-token')

    def test_file_cf_accounts(self):
        with open(self.config_file, 'w', encoding='utf-8') as f:
            json.dump({
                'cf_accounts': {
                    'old': {
                        'api_key': 'file-old',
                        'email': 'file-old@example.com',
                        'account_id': 'acct-file-old',
                    },
                    'new': {
                        'api_key': 'file-new',
                        'email': 'file-new@example.com',
                        'account_id': 'acct-file-new',
                    },
                },
                'cf_default': 'new',
            }, f)

        cfg = self._make_config()
        self.assertEqual(cfg.get_cf_default(), 'new')
        self.assertEqual(cfg.get_cf_credentials('old')['api_key'], 'file-old')

    def test_missing_account_raises(self):
        os.environ['CLOUDFLARE_API_KEY'] = 'legacy-key'
        os.environ['CLOUDFLARE_EMAIL'] = 'legacy@example.com'
        os.environ['CLOUDFLARE_ACCOUNT_ID'] = 'acct-legacy'

        cfg = self._make_config()
        with self.assertRaises(KeyError):
            cfg.get_cf_credentials('missing')

    def test_only_old_prefixed_keeps_default_old(self):
        os.environ['CLOUDFLARE_OLD_API_KEY'] = 'old-key'
        os.environ['CLOUDFLARE_OLD_EMAIL'] = 'old@example.com'
        os.environ['CLOUDFLARE_OLD_ACCOUNT_ID'] = 'acct-old'

        cfg = self._make_config()
        self.assertEqual(cfg.get_cf_account_names(), ['old'])
        self.assertEqual(cfg.get_cf_default(), 'old')

    def test_legacy_cf_account_name(self):
        os.environ['CLOUDFLARE_NEW_API_KEY'] = 'new-key'
        os.environ['CLOUDFLARE_NEW_EMAIL'] = 'new@example.com'
        os.environ['CLOUDFLARE_NEW_ACCOUNT_ID'] = 'acct-new'

        cfg = self._make_config()
        # 没有 old 时，回退到已有账号名
        self.assertEqual(cfg.get_legacy_cf_account_name(), 'new')


if __name__ == '__main__':
    unittest.main()
