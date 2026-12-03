"""domains.cf_account 列迁移与回填测试"""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from src.database import DomainDatabase
from src.database_migration import migrate_database, check_migration_needed


class TestDatabaseCfAccount(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self._tmpdir.name) / 'domains.db')

    def tearDown(self):
        self._tmpdir.cleanup()

    def _create_legacy_schema(self):
        """模拟迁移前无 cf_account 列的库。"""
        conn = sqlite3.connect(self.db_path)
        conn.execute('''
            CREATE TABLE domains (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                domain_name TEXT UNIQUE NOT NULL,
                registrar TEXT DEFAULT 'godaddy',
                purchase_date DATE,
                cloudflare_added BOOLEAN DEFAULT FALSE,
                cloudflare_zone_id TEXT,
                last_sync_attempt TIMESTAMP,
                sync_status TEXT DEFAULT 'pending',
                error_message TEXT,
                ns_updated BOOLEAN DEFAULT FALSE,
                ns_update_date TIMESTAMP,
                original_nameservers TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        conn.executemany(
            '''INSERT INTO domains (domain_name, cloudflare_added, cloudflare_zone_id, sync_status)
               VALUES (?, ?, ?, ?)''',
            [
                ('synced1.com', 1, 'zone-1', 'synced'),
                ('synced2.com', 1, 'zone-2', 'synced'),
                ('pending.com', 0, None, 'pending'),
                ('zone-only.com', 0, 'zone-3', 'pending'),
            ],
        )
        conn.commit()
        conn.close()

    def test_domain_database_migrates_and_backfills(self):
        self._create_legacy_schema()

        db = DomainDatabase(self.db_path)

        with db.get_connection() as conn:
            cols = [row[1] for row in conn.execute('PRAGMA table_info(domains)').fetchall()]
            self.assertIn('cf_account', cols)

            rows = {
                r['domain_name']: r['cf_account']
                for r in conn.execute('SELECT domain_name, cf_account FROM domains').fetchall()
            }

        self.assertEqual(rows['synced1.com'], 'old')
        self.assertEqual(rows['synced2.com'], 'old')
        self.assertEqual(rows['zone-only.com'], 'old')
        self.assertIsNone(rows['pending.com'])

    def test_update_sync_status_writes_cf_account(self):
        db = DomainDatabase(self.db_path)
        domain_id = db.add_domain('fresh.com')
        db.update_sync_status(domain_id, 'synced', zone_id='z-new', cf_account='new')

        record = db.get_domain_by_name('fresh.com')
        self.assertEqual(record['cf_account'], 'new')
        self.assertEqual(record['cloudflare_zone_id'], 'z-new')
        self.assertTrue(record['cloudflare_added'])

    def test_stats_include_by_cf_account(self):
        db = DomainDatabase(self.db_path)
        a = db.add_domain('a.com')
        b = db.add_domain('b.com')
        db.update_sync_status(a, 'synced', zone_id='za', cf_account='old')
        db.update_sync_status(b, 'synced', zone_id='zb', cf_account='new')

        stats = db.get_stats()
        self.assertEqual(stats['by_cf_account']['old'], 1)
        self.assertEqual(stats['by_cf_account']['new'], 1)

    def test_standalone_migrate_script(self):
        self._create_legacy_schema()
        self.assertTrue(check_migration_needed(self.db_path))
        self.assertTrue(migrate_database(self.db_path))

        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cols = [r[1] for r in conn.execute('PRAGMA table_info(domains)').fetchall()]
        self.assertIn('cf_account', cols)
        synced = conn.execute(
            "SELECT cf_account FROM domains WHERE domain_name='synced1.com'"
        ).fetchone()['cf_account']
        pending = conn.execute(
            "SELECT cf_account FROM domains WHERE domain_name='pending.com'"
        ).fetchone()['cf_account']
        conn.close()

        self.assertEqual(synced, 'old')
        self.assertIsNone(pending)


if __name__ == '__main__':
    unittest.main()
