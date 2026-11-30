"""Bind selected retrieval passages to checks of a leaf package's actual edits."""
from nbt_agent import protocol
from nbt_composition.object_scene import inside
from nbt_composition.working_model import point, value_at
from nbt_model import AIR_NAMES, state
from nbt_project.authoring_runs import identifier


def read_passages(workspace, binding):
    from nbt_knowledge.retrieval import read_bundle
    if not isinstance(binding, dict) or set(binding) != {'workflow', 'id', 'sha256'}:
        raise ValueError('参考集合须提供 workflow、id 和 sha256')
    try:
        bundle = read_bundle(workspace, binding, audience='external_agent')
    except (ValueError, OSError) as failure:
        protocol.error('KNOWLEDGE_SOURCE_CHANGED', str(failure), details={'bundle_id': binding['id']})
    return {row['citation']: row for row in bundle['knowledge']}


def delegated_knowledge(workspace, parent, spec, components, views, required_read_boxes):
    from nbt_agent.authoring_tasks import fields
    if parent['depth'] == 1:
        if 'knowledge_checks' in spec:
            raise ValueError('知识检查由区域负责人绑定到第三级工作包')
        if 'knowledge_bundle' not in spec:
            return {}
        binding = spec['knowledge_bundle']
        if not read_passages(workspace, binding):
            raise ValueError('已选参考集合须包含知识摘录')
        return {'knowledge_bundle': binding}
    if 'knowledge_bundle' in spec:
        protocol.error('REFERENCE_OUT_OF_SCOPE', '叶子包只能使用上级授权的参考集合')
    if 'knowledge_checks' not in spec:
        return {}
    binding = parent.get('knowledge_bundle')
    if not binding:
        protocol.error('REFERENCE_OUT_OF_SCOPE', '区域工作包没有获准的参考集合')
    raw = spec['knowledge_checks']
    if not isinstance(raw, list) or not 1 <= len(raw) <= 12:
        raise ValueError('每个局部工作包可绑定 1～12 条知识检查')
    passages = read_passages(workspace, binding)
    component_ids = {row['id'] for row in components}
    checks = {}
    for row in raw:
        fields(row, 'id citation component_id instruction cells view')
        key = identifier(row['id'])
        instruction = row['instruction']
        if (key in checks or row['component_id'] not in component_ids or row['citation'] not in passages or
                not isinstance(instruction, str) or not 1 <= len(instruction.strip()) <= 400 or
                ('cells' in row) == ('view' in row)):
            raise ValueError('知识检查须有唯一 ID、已授权的摘录和构件、简短要求及一种检查方式')
        check = dict(row, instruction=instruction.strip())
        if 'view' in row:
            if row['view'] not in views:
                raise ValueError('视觉知识要求须引用包内的必看机位')
        else:
            cells = row['cells']
            if not isinstance(cells, list) or not 1 <= len(cells) <= 32:
                raise ValueError('每条方块检查须指定 1～32 个格点')
            expected = {}
            for cell in cells:
                fields(cell, 'pos value')
                p = point(cell['pos'])
                value = cell['value']
                if (p in expected or not any(inside(p, box) for box in required_read_boxes) or
                        not isinstance(value, list) or len(value) != 2 or not isinstance(value[0], str) or
                        type(value[1]) is not bool):
                    raise ValueError('检查格点须唯一、位于必读页内，并指定 [方块状态, 墙层]')
                block = state(value[0])
                if block in AIR_NAMES and (block != 'minecraft:air' or value[1]):
                    raise ValueError('空格检查使用 [minecraft:air, false]')
                expected[p] = [block, value[1]]
            check['cells'] = [dict(pos=list(p), value=value) for p, value in expected.items()]
        checks[key] = check
    return dict(knowledge_bundle=binding, knowledge_checks=list(checks.values()))


def projection(workspace, package):
    binding = package.get('knowledge_bundle')
    if not binding:
        return {}
    passages = read_passages(workspace, binding)
    checks = package.get('knowledge_checks', [])
    selected = dict.fromkeys(row['citation'] for row in checks) if checks else passages
    return dict(knowledge_bundle=binding, knowledge_checks=checks,
                knowledge_passages=[passages[citation] for citation in selected])


def evaluate(workspace, package, working, patches):
    checks = package.get('knowledge_checks')
    if not checks:
        return None
    binding = package['knowledge_bundle']
    passages = read_passages(workspace, binding)
    previous = {tuple(row['pos']): row['before'] for row in patches}
    results = []
    for check in checks:
        passage = passages[check['citation']]
        result = {key: check[key] for key in ('id', 'component_id', 'citation')}
        result['source_sha256'] = passage['sha256']
        if 'view' in check:
            result.update(status='pending_visual', view=check['view'])
        else:
            failures, updated = [], 0
            for cell in check['cells']:
                p = tuple(cell['pos'])
                actual = value_at(working.model, working.walls, p)
                if actual != cell['value']:
                    failures.append(dict(pos=cell['pos'], expected=cell['value'], actual=actual))
                elif p in previous and previous[p] != actual:
                    updated += 1
            result.update(status='failed' if failures else 'passed', checked=len(check['cells']),
                          failed=len(failures), updated=updated, mismatches=failures[:4])
        results.append(result)
    return dict(bundle=binding, checks=results)
