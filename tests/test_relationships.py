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
