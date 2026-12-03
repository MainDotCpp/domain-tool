"""DomainManager 按账号选择 CF 客户端的行为测试"""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.config import Config
from src.domain_manager import DomainManager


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


class TestDomainManagerCfRouting(unittest.TestCase):
    def setUp(self):
        self._saved = {k: os.environ.get(k) for k in CF_ENV_KEYS}
        for k in CF_ENV_KEYS:
            os.environ.pop(k, None)

        self._tmpdir = tempfile.TemporaryDirectory()
        self.config_file = str(Path(self._tmpdir.name) / 'config.json')
        self.db_path = str(Path(self._tmpdir.name) / 'domains.db')

        os.environ['CLOUDFLARE_OLD_API_KEY'] = 'old-key'
        os.environ['CLOUDFLARE_OLD_EMAIL'] = 'old@example.com'
        os.environ['CLOUDFLARE_OLD_ACCOUNT_ID'] = 'acct-old'
        os.environ['CLOUDFLARE_NEW_API_KEY'] = 'new-key'
        os.environ['CLOUDFLARE_NEW_EMAIL'] = 'new@example.com'
        os.environ['CLOUDFLARE_NEW_ACCOUNT_ID'] = 'acct-new'
        os.environ['DATABASE_PATH'] = self.db_path

        with patch('src.config.load_dotenv'):
            self.config = Config(config_file=self.config_file)
        self.config.database_path = self.db_path
        self.config.auto_update_nameservers = False
        self.config.default_target_ip = '1.2.3.4'

    def tearDown(self):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        os.environ.pop('DATABASE_PATH', None)
        self._tmpdir.cleanup()

    def _start_manager_with_mocks(self):
        managers = {}

        def factory(**kwargs):
            key = kwargs.get('api_key') or kwargs.get('api_token')
            m = MagicMock()
            m._creds = kwargs
            m.add_zone.return_value = f'zone-for-{key}'
            m.get_nameservers.return_value = ['ns1.example.com', 'ns2.example.com']
            m.create_basic_dns_records.return_value = [{'id': 'r1'}]
            m.set_ssl_mode.return_value = True
            m.validate_credentials.return_value = True
            m.get_zone_info.return_value = {'status': 'active', 'name_servers': []}
            m.check_zone_exists.return_value = None
            m.list_dns_records.return_value = []
            m.get_ssl_mode.return_value = 'flexible'
            managers[key] = m
            return m

        patcher = patch('src.domain_manager.CloudFlareManager', side_effect=factory)
        patcher.start()
        self.addCleanup(patcher.stop)
        manager = DomainManager(self.config)
        return manager, managers

    def test_default_is_new_when_configured(self):
        self.assertEqual(self.config.get_cf_default(), 'new')

    def test_pending_sync_uses_default_and_persists(self):
        manager, managers = self._start_manager_with_mocks()
        manager.db.add_domain('pending-new.com')
        record = manager.db.get_domain_by_name('pending-new.com')

        result = manager._sync_single_domain(record)

        self.assertEqual(result['status'], 'success')
        self.assertEqual(result['cf_account'], 'new')
        updated = manager.db.get_domain_by_name('pending-new.com')
        self.assertEqual(updated['cf_account'], 'new')
        self.assertTrue(updated['cloudflare_added'])

        # 应使用 new 账号凭据创建客户端
        self.assertIn('new-key', managers)
        managers['new-key'].add_zone.assert_called()

    def test_synced_domain_uses_row_account(self):
        manager, managers = self._start_manager_with_mocks()
        domain_id = manager.db.add_domain('old-domain.com')
        manager.db.update_sync_status(
            domain_id, 'synced', zone_id='zone-old', cf_account='old'
        )
        record = manager.db.get_domain_by_name('old-domain.com')

        cf = manager.get_cf_manager_for_domain(record)
        account = manager.resolve_cf_account_name(record)

        self.assertEqual(account, 'old')
        self.assertEqual(cf._creds.get('api_key'), 'old-key')

        # refresh / zone 查询必须打在 old 上
        cf.get_zone_info(record['cloudflare_zone_id'])
        managers['old-key'].get_zone_info.assert_called_with('zone-old')

    def test_synced_missing_cf_account_falls_back_to_old(self):
        manager, _ = self._start_manager_with_mocks()
        domain_id = manager.db.add_domain('legacy.com')
        # 模拟迁移前：已同步但 cf_account 为空
        with manager.db.get_connection() as conn:
            conn.execute(
                "UPDATE domains SET cloudflare_added=1, cloudflare_zone_id='z', "
                "sync_status='synced', cf_account=NULL WHERE id=?",
                (domain_id,),
            )
            conn.commit()

        record = manager.db.get_domain_by_name('legacy.com')
        self.assertIsNone(record['cf_account'])
        self.assertEqual(manager.resolve_cf_account_name(record), 'old')


if __name__ == '__main__':
    unittest.main()
