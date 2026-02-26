# -*- coding: utf-8 -*-
"""Tests for user relationships and analysis groups."""
import os, sys, sqlite3, pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


class TestRelationshipConstants:
    def test_family_relationship_types_exist(self):
        from constants import RelationshipType
        assert '父親' in RelationshipType.FAMILY
        assert '母親' in RelationshipType.FAMILY
        assert '配偶' in RelationshipType.FAMILY
        assert '兒子' in RelationshipType.FAMILY
        assert '女兒' in RelationshipType.FAMILY
        assert '兄弟' in RelationshipType.FAMILY
        assert '姊妹' in RelationshipType.FAMILY
        assert len(RelationshipType.FAMILY) == 7


class TestRelationshipTables:
    def test_user_relationships_table_exists(self, patch_db):
        from db_config import get_db_connection
        conn = get_db_connection()
        cursor = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='user_relationships'")
        assert cursor.fetchone() is not None
        conn.close()

    def test_analysis_groups_table_exists(self, patch_db):
        from db_config import get_db_connection
        conn = get_db_connection()
        cursor = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='analysis_groups'")
        assert cursor.fetchone() is not None
        conn.close()

    def test_analysis_group_members_table_exists(self, patch_db):
        from db_config import get_db_connection
        conn = get_db_connection()
        cursor = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='analysis_group_members'")
        assert cursor.fetchone() is not None
        conn.close()


class TestRelationshipCRUD:
    def test_add_relationship(self, patch_populated_db):
        from db_operations import add_relationship, get_relationships
        # populated_db has Alice (id=1) and Bob (id=2)
        success, msg = add_relationship(1, 2, '配偶')
        assert success
        rels = get_relationships(1)
        assert len(rels) == 1
        assert rels[0]['related_user_name'] == 'Bob'
        assert rels[0]['relationship_type'] == '配偶'

    def test_add_duplicate_relationship_fails(self, patch_populated_db):
        from db_operations import add_relationship
        add_relationship(1, 2, '配偶')
        success, msg = add_relationship(1, 2, '兄弟')
        assert not success

    def test_delete_relationship(self, patch_populated_db):
        from db_operations import add_relationship, delete_relationship, get_relationships
        add_relationship(1, 2, '配偶')
        rels = get_relationships(1)
        delete_relationship(rels[0]['id'])
        assert len(get_relationships(1)) == 0

    def test_self_relationship_fails(self, patch_populated_db):
        from db_operations import add_relationship
        success, msg = add_relationship(1, 1, '配偶')
        assert not success


class TestGroupCRUD:
    def test_create_group(self, patch_populated_db):
        from db_operations import create_analysis_group, get_analysis_groups
        success, msg, group_id = create_analysis_group('退休規劃組', '退休相關成員')
        assert success
        assert group_id is not None
        groups = get_analysis_groups()
        assert len(groups) == 1
        assert groups[0]['name'] == '退休規劃組'

    def test_duplicate_group_fails(self, patch_populated_db):
        from db_operations import create_analysis_group
        create_analysis_group('退休規劃組')
        success, msg, gid = create_analysis_group('退休規劃組')
        assert not success

    def test_add_group_member(self, patch_populated_db):
        from db_operations import create_analysis_group, add_group_member, get_group_members
        _, _, group_id = create_analysis_group('家庭')
        success, msg = add_group_member(group_id, 1)  # Alice
        assert success
        members = get_group_members(group_id)
        assert len(members) == 1
        assert members[0]['name'] == 'Alice'

    def test_remove_group_member(self, patch_populated_db):
        from db_operations import create_analysis_group, add_group_member, remove_group_member, get_group_members
        _, _, group_id = create_analysis_group('家庭')
        add_group_member(group_id, 1)
        remove_group_member(group_id, 1)
        assert len(get_group_members(group_id)) == 0

    def test_delete_group(self, patch_populated_db):
        from db_operations import create_analysis_group, delete_analysis_group, get_analysis_groups
        _, _, group_id = create_analysis_group('測試組')
        delete_analysis_group(group_id)
        assert len(get_analysis_groups()) == 0

    def test_update_group(self, patch_populated_db):
        from db_operations import create_analysis_group, update_analysis_group, get_analysis_groups
        _, _, group_id = create_analysis_group('舊名稱')
        success, msg = update_analysis_group(group_id, name='新名稱', description='更新描述')
        assert success
        groups = get_analysis_groups()
        assert groups[0]['name'] == '新名稱'
        assert groups[0]['description'] == '更新描述'

    def test_get_groups_with_members(self, patch_populated_db):
        from db_operations import create_analysis_group, add_group_member, get_groups_with_members
        _, _, gid = create_analysis_group('家庭')
        add_group_member(gid, 1)  # Alice
        add_group_member(gid, 2)  # Bob
        groups = get_groups_with_members()
        assert len(groups) == 1
        assert len(groups[0]['members']) == 2


class TestAIGroupIntegration:
    def test_gather_data_for_group(self, patch_populated_db, tmp_path, monkeypatch):
        import db_operations
        config_path = str(tmp_path / "test_config.json")
        monkeypatch.setattr(db_operations, "CONFIG_FILE", config_path)

        from db_operations import create_analysis_group, add_group_member, load_config
        # populated_db has Alice=1, Bob=2
        _, _, group_id = create_analysis_group('家庭')
        add_group_member(group_id, 1)
        add_group_member(group_id, 2)

        from ai_advisor import gather_comprehensive_data
        config = load_config()
        data = gather_comprehensive_data(config, group_id=group_id)
        assert data is not None
        assert 'group_info' in data

    def test_format_prompt_with_group_info(self, patch_populated_db, tmp_path, monkeypatch):
        import db_operations
        config_path = str(tmp_path / "test_config.json")
        monkeypatch.setattr(db_operations, "CONFIG_FILE", config_path)

        from ai_advisor import format_comprehensive_prompt
        data = {
            'stocks': {'holdings_list': [], 'total_cost': 0, 'total_value': 0, 'dca_plans': []},
            'bank_assets': {'assets_list': [], 'total_twd': 0},
            'liabilities': {'items_list': [], 'total_twd': 0},
            'personal_loans': {'loans_list': [], 'lend_total': 0, 'borrow_total': 0, 'overdue_list': []},
            'credit_cards': {'cards_list': [], 'unpaid_total': 0},
            'summary': {'total_assets_twd': 0, 'total_liabilities_twd': 0, 'net_worth_twd': 0},
            'group_info': {
                'name': '家庭',
                'members': [
                    {'name': 'Alice', 'relationship': '基準人'},
                    {'name': 'Bob', 'relationship': '配偶'},
                ]
            },
        }
        prompt = format_comprehensive_prompt(data)
        assert '群組分析' in prompt
        assert '家庭' in prompt
        assert 'Alice' in prompt


class TestRelationshipConfig:
    def test_config_has_relationship_types(self, patch_populated_db, tmp_path, monkeypatch):
        import db_operations
        config_path = str(tmp_path / "test_config.json")
        monkeypatch.setattr(db_operations, "CONFIG_FILE", config_path)
        # Save empty config, then load — should have defaults
        db_operations.save_config({})
        config = db_operations.load_config()
        assert 'relationship_types' in config
        assert '父親' in config['relationship_types']['family']
        assert isinstance(config['relationship_types']['custom'], list)


class TestFullIntegration:
    def test_relationship_and_group_workflow(self, patch_populated_db, tmp_path, monkeypatch):
        """End-to-end: create users, add relationships, create group, gather AI data"""
        import db_operations
        config_path = str(tmp_path / "test_config.json")
        monkeypatch.setattr(db_operations, "CONFIG_FILE", config_path)

        from db_operations import (
            add_relationship, get_relationships,
            create_analysis_group, add_group_member, get_groups_with_members,
            load_config,
        )

        # Add relationships (Alice=1 is parent of Bob=2)
        success, _ = add_relationship(1, 2, '兒子')
        assert success
        rels = get_relationships(1)
        assert len(rels) == 1

        # Create group with both
        _, _, gid = create_analysis_group('家庭財務')
        add_group_member(gid, 1)
        add_group_member(gid, 2)

        groups = get_groups_with_members()
        assert len(groups) == 1
        assert len(groups[0]['members']) == 2

        # Verify AI data gathering works
        from ai_advisor import gather_comprehensive_data
        config = load_config()
        data = gather_comprehensive_data(config, group_id=gid)
        assert data['group_info']['name'] == '家庭財務'
        assert len(data['group_info']['members']) == 2
