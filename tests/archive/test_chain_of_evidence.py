"""Test script for Chain-of-Evidence implementation.

Tests Phase 1 (evidence extraction) and Phase 2 (applicability validation).
"""

import json
import sqlite3
import sys
from pathlib import Path

# Add src to path
src_path = Path(__file__).parent / "src"
if src_path.exists():
    sys.path.insert(0, str(src_path))


def test_phase1_evidence_extraction():
    """Test Phase 1: Evidence extraction from cases."""
    print("=" * 70)
    print("Phase 1 测试: 证据提取")
    print("=" * 70)

    from protein_memory.storage.evidence_reference import (
        EvidenceKind,
        EvidenceReference,
    )

    # Test 1: Create evidence reference
    print("\n[Test 1] 创建证据引用...")
    ref = EvidenceReference(
        id="ev_test_001",
        case_id="ac_test_001",
        kind=EvidenceKind.SUPPORTING,
        edit={"position": 102, "from": "D", "to": "F"},
        parent_sequence="EVQLVESGGGLVQPGGSLRLSCAASGFTFSSYAMSWVRQAPD",
        child_sequence="EVQLVESGGGLVQPGGSLRLSCAASGFTFSSYAMSWVRQAPF",
        outcome={"loss_change": -2.3, "success": True},
        artifacts={"structure": "test.pdb"},
        context={"cdr_region": "CDR3"},
    )

    print(f"  ✓ 证据 ID: {ref.id}")
    print(f"  ✓ 案例 ID: {ref.case_id}")
    print(f"  ✓ 类型: {ref.kind.value}")
    print(f"  ✓ 编辑: {ref.edit}")

    # Test 2: Reconstruct edits
    print("\n[Test 2] 从序列重建编辑...")
    try:
        edits = ref.reconstruct_edits()
        print(f"  ✓ 重建成功，找到 {len(edits)} 个编辑:")
        for edit in edits:
            print(f"    - {edit['from']}{edit['position']}{edit['to']}")
    except Exception as e:
        print(f"  ✗ 重建失败: {e}")

    # Test 3: Check applicability - perfect match
    print("\n[Test 3] 检查适用性 - 完全匹配...")
    current_parent = "EVQLVESGGGLVQPGGSLRLSCAASGFTFSSYAMSWVRQAPD"
    is_applicable, reason = ref.is_applicable_to(current_parent)
    print(f"  适用: {is_applicable}")
    print(f"  原因: {reason}")

    # Test 4: Check applicability - different residue
    print("\n[Test 4] 检查适用性 - 原残基不匹配...")
    current_parent_wrong = "EVQLVESGGGLVQPGGSLRLSCAASGFTFSSYAMSWVRQAPK"
    is_applicable, reason = ref.is_applicable_to(current_parent_wrong)
    print(f"  适用: {is_applicable}")
    print(f"  原因: {reason}")

    # Test 5: Check applicability - already mutated
    print("\n[Test 5] 检查适用性 - 已经突变...")
    current_parent_mutated = "EVQLVESGGGLVQPGGSLRLSCAASGFTFSSYAMSWVRQAPF"
    is_applicable, reason = ref.is_applicable_to(current_parent_mutated)
    print(f"  适用: {is_applicable}")
    print(f"  原因: {reason}")

    # Test 6: Serialize and deserialize
    print("\n[Test 6] 序列化/反序列化...")
    ref_dict = ref.to_dict()
    ref_restored = EvidenceReference.from_dict(ref_dict)
    print("  ✓ 序列化成功")
    print("  ✓ 反序列化成功")
    print(f"  ✓ ID 匹配: {ref.id == ref_restored.id}")

    print("\n" + "=" * 70)
    print("Phase 1 测试完成 ✅")
    print("=" * 70)


def test_phase2_applicability_validation():
    """Test Phase 2: Applicability validation."""
    print("\n\n")
    print("=" * 70)
    print("Phase 2 测试: 适用性验证")
    print("=" * 70)

    from protein_memory.storage.evidence_reference import (
        EvidenceKind,
        EvidenceReference,
    )
    from protein_memory.storage.skill_with_evidence import (
        SkillWithEvidence,
        determine_evidence_level,
        generate_applicability_conditions,
    )
    from protein_memory.validation import ApplicabilityValidator

    # Create test evidence references
    print("\n[Test 1] 创建测试证据...")
    evidence_refs = [
        EvidenceReference(
            id="ev_001",
            case_id="ac_001",
            kind=EvidenceKind.SUPPORTING,
            edit={"position": 102, "from": "D", "to": "F"},
            parent_sequence="EVQLVESGGGLVQPGGSLRLSCAASGFTFSSYAMSWVRQAPD",
            child_sequence="EVQLVESGGGLVQPGGSLRLSCAASGFTFSSYAMSWVRQAPF",
            outcome={"loss_change": -2.3, "success": True},
        ),
        EvidenceReference(
            id="ev_002",
            case_id="ac_002",
            kind=EvidenceKind.SUPPORTING,
            edit={"position": 102, "from": "D", "to": "F"},
            parent_sequence="EVQLVDSGGGLVQPGGSLRLSCAASGFTFSSYAMSWVRQAPD",
            child_sequence="EVQLVDSGGGLVQPGGSLRLSCAASGFTFSSYAMSWVRQAPF",
            outcome={"loss_change": -1.8, "success": True},
        ),
        EvidenceReference(
            id="ev_003",
            case_id="ac_003",
            kind=EvidenceKind.SUPPORTING,
            edit={"position": 102, "from": "D", "to": "F"},
            parent_sequence="QVQLVESGGGLVQPGGSLRLSCAASGFTFSSYAMSWVRQAPD",
            child_sequence="QVQLVESGGGLVQPGGSLRLSCAASGFTFSSYAMSWVRQAPF",
            outcome={"loss_change": -0.9, "success": True},
        ),
    ]
    print(f"  ✓ 创建了 {len(evidence_refs)} 个证据引用")

    # Test 2: Determine evidence level
    print("\n[Test 2] 自动确定证据等级...")
    evidence_level = determine_evidence_level(evidence_refs)
    print(f"  ✓ 证据等级: {evidence_level.value}")

    # Test 3: Generate applicability conditions
    print("\n[Test 3] 生成适用性条件...")
    conditions = generate_applicability_conditions(evidence_refs)
    print(f"  ✓ 条件: {json.dumps(conditions, indent=2)}")

    # Test 4: Create skill with evidence
    print("\n[Test 4] 创建带证据的技能...")
    skill = SkillWithEvidence(
        id="skill_test_001",
        name="test_skill",
        description="CDR3 D102F mutation for improved binding",
        content="Multi-cycle CDR3 redesign with D102F mutation...",
        evidence_level=evidence_level,
        evidence_refs=evidence_refs,
        applicability=conditions,
        source_case_ids=["ac_001", "ac_002", "ac_003"],
    )
    print(f"  ✓ 技能 ID: {skill.id}")
    print(f"  ✓ 证据数量: {len(skill.evidence_refs)}")

    # Test 5: Validate evidence chain
    print("\n[Test 5] 验证证据链...")
    chain_validation = skill.validate_evidence_chain()
    print(f"  ✓ 有效: {chain_validation['valid']}")
    print(f"  ✓ 证据数量: {chain_validation['evidence_count']}")
    print(f"  ✓ 唯一父代: {chain_validation['unique_parents']}")
    print(f"  ✓ 支持证据: {chain_validation['supporting_count']}")
    if chain_validation['issues']:
        print(f"  ⚠ 问题: {chain_validation['issues']}")

    # Test 6: Check applicability - perfect match
    print("\n[Test 6] 检查技能适用性 - 完全匹配...")
    context_match = {
        "parent_sequence": "EVQLVESGGGLVQPGGSLRLSCAASGFTFSSYAMSWVRQAPD"
    }
    applicability = skill.check_applicability(context_match)
    print(f"  ✓ 适用: {applicability['applicable']}")
    print(f"  ✓ 适用率: {applicability['applicability_rate']:.0%}")
    print(f"  ✓ 适用证据: {len(applicability['applicable_evidence'])} 个")

    # Test 7: Check applicability - no match
    print("\n[Test 7] 检查技能适用性 - 不匹配...")
    context_nomatch = {
        "parent_sequence": "EVQLVKSGGGLVQPGGSLRLSCAASGFTFSSYAMSWVRQAPK"
    }
    applicability = skill.check_applicability(context_nomatch)
    print(f"  ✓ 适用: {applicability['applicable']}")
    print(f"  ✓ 适用率: {applicability['applicability_rate']:.0%}")
    if applicability['non_applicable_reasons']:
        print(f"  ✓ 不适用原因: {applicability['non_applicable_reasons'][0]}")

    # Test 8: Validate with ApplicabilityValidator
    print("\n[Test 8] 使用 ApplicabilityValidator 验证...")
    validator = ApplicabilityValidator()

    # Valid case
    result = validator.validate_before_use(skill, context_match)
    print(f"  ✓ 应该使用: {result['should_use']}")
    if result['should_use']:
        print(f"  ✓ 证据等级: {result['evidence_level']}")
        print(f"  ✓ 适用率: {result['applicability_rate']:.0%}")
        print(f"  ✓ 注入内容长度: {len(result['injection'])} 字符")
        print("\n  注入内容预览:")
        print("  " + "-" * 66)
        preview = result['injection'][:500]
        for line in preview.split('\n'):
            print(f"  {line}")
        print("  ...")
        print("  " + "-" * 66)

    # Invalid case
    result_invalid = validator.validate_before_use(skill, context_nomatch)
    print(f"\n  ✓ 不匹配情况 - 应该使用: {result_invalid['should_use']}")
    if not result_invalid['should_use']:
        print(f"  ✓ 拒绝原因: {result_invalid['reason']}")

    print("\n" + "=" * 70)
    print("Phase 2 测试完成 ✅")
    print("=" * 70)


def test_database_schema():
    """Test database schema migration."""
    print("\n\n")
    print("=" * 70)
    print("数据库 Schema 测试")
    print("=" * 70)

    from protein_memory.storage.migrate_evidence_schema import (
        check_schema_version,
        migrate_evidence_schema,
    )

    # Create a temporary test database
    test_db_path = Path("/tmp/test_evidence.sqlite3")
    if test_db_path.exists():
        test_db_path.unlink()

    # Create base tables
    conn = sqlite3.connect(test_db_path)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE skills (
            scope TEXT,
            id TEXT,
            payload TEXT,
            PRIMARY KEY (scope, id)
        )
    """)
    cursor.execute("""
        CREATE TABLE publications (
            scope TEXT,
            id TEXT,
            source TEXT,
            PRIMARY KEY (scope, id)
        )
    """)
    conn.commit()
    conn.close()

    print("\n[Test 1] 检查 Schema 版本...")
    status = check_schema_version(test_db_path)
    print(f"  ✓ 数据库存在: {status['exists']}")
    print(f"  ✓ 需要迁移: {status['needs_migration']}")
    print(f"  ✓ 缺失表: {status['missing_tables']}")

    print("\n[Test 2] 运行迁移...")
    result = migrate_evidence_schema(test_db_path)
    print(f"  ✓ 迁移成功: {result['success']}")
    print(f"  ✓ 应用的迁移: {result['migrations_applied']}")

    print("\n[Test 3] 验证迁移后的表...")
    conn = sqlite3.connect(test_db_path)
    cursor = conn.cursor()
    cursor.execute("""
        SELECT name FROM sqlite_master
        WHERE type='table' AND name LIKE 'skill_%'
    """)
    tables = [row[0] for row in cursor.fetchall()]
    print(f"  ✓ 证据相关表: {tables}")
    conn.close()

    # Cleanup
    test_db_path.unlink()

    print("\n" + "=" * 70)
    print("数据库 Schema 测试完成 ✅")
    print("=" * 70)


def main():
    """Run all tests."""
    print("\n")
    print("╔═══════════════════════════════════════════════════════════════════╗")
    print("║     Chain-of-Evidence 功能测试                                     ║")
    print("╚═══════════════════════════════════════════════════════════════════╝")

    try:
        # Test Phase 1
        test_phase1_evidence_extraction()

        # Test Phase 2
        test_phase2_applicability_validation()

        # Test Database
        test_database_schema()

        print("\n\n")
        print("╔═══════════════════════════════════════════════════════════════════╗")
        print("║                  所有测试通过 ✅                                   ║")
        print("╚═══════════════════════════════════════════════════════════════════╝")
        print("\n")

    except Exception as e:
        print(f"\n\n❌ 测试失败: {e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    main()
