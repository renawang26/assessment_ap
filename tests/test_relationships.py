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
