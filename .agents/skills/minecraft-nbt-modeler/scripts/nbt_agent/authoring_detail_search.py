
"""A read-only construction search scoped to a component package and its current evidence."""
from functools import partial

from nbt_agent import protocol
from nbt_agent.authoring_tasks import boxes, fields, overlaps
from nbt_building.detail_effect import verify_variant_geometry
from nbt_building.detail_generation import GENERATED_VARIANTS
from nbt_building.detail_requirements import compile_detail_checks
from nbt_building.detail_search import search_bound_details
from nbt_composition.large_assembly import _workspace_path
from nbt_composition.object_scene import inside
from nbt_composition.working_model import point
from nbt_refine import read_master
from nbt_review.authoring_supervision import _checkpoint, check_evidence, read_diagnostics
from nbt_review.blind_review import _render
from nbt_review.detail_diagnostics import hidden_changes
from nbt_review.detail_feedback import view_votes
from nbt_review.detail_relief import BASIS as RELIEF_BASIS, FINE_SCALES, node_relief
from nbt_review.regional_geometry import verify_variant_shape_preservation
from nbt_project.batches import sha
from nbt_project.authoring_runs import identifier


def _feedback(workspace, package, team, request, nodes):
    fields(request, 'checkpoint_sha256 evidence_sha256 nodes')
    checkpoint = _checkpoint(team, request)
    evidence = checkpoint.get('evidence')
    if (not evidence or evidence['sha256'] != request['evidence_sha256']
            or not (evidence.get('diagnostic') or evidence.get('diagnostics'))):
        protocol.error('EVIDENCE_INVALID', '细部搜索需要当前检查点已绑定的细节报告')
    if not isinstance(request['nodes'], dict) or not request['nodes'] or request['nodes'].keys() - nodes.keys():
        raise ValueError('Feedback mappings must name planned nodes')
    projected_inputs = {} if any(isinstance(row, dict) and row.get('relief_scope') == 'node'
                                 for row in request['nodes'].values()) else None
    regional_geometry = {}
    check_evidence(workspace, package, checkpoint, evidence, verify_levels=True,
                   projected_inputs=projected_inputs,regional_results=regional_geometry)
    reports = {report['view']: (report, target) for _, report, target, _ in read_diagnostics(workspace, evidence)}
    multiview = 'diagnostics' in evidence
    preferred, applied, geometry_checks = {}, [], {}
    for part, mapping in sorted(request['nodes'].items()):
        fields(mapping, 'region variants views relief_scope')
        relief_scope = mapping.get('relief_scope', 'region')
        if relief_scope not in ('region', 'node'):
            raise ValueError('Relief feedback scope must be region or node')
        selected_views = mapping.get('views', list(reports))
        if (not isinstance(selected_views, list) or not selected_views or
                any(not isinstance(view, str) or view not in reports for view in selected_views)
                or len(set(selected_views)) != len(selected_views)):
            raise ValueError('Feedback views must name unique registered diagnostics')
        regions = []
        for view in selected_views:
            report, target = reports[view]
            found = next((row for row in report['regions'] if row['id'] == mapping['region']), None)
            if found:
                fixture = regional_geometry[view].get(found['id'],{}).get('fixture_visibility')
                if fixture is not None:
                    found = dict(found,fixture_visibility=fixture)
                regions.append((view, found, bool(target and target.get('kind') != 'concept'
                                                  and not found.get('projection_clipped'))))
            elif 'views' in mapping:
                raise ValueError('The selected diagnostic view is missing the feedback region')
        if not regions or not overlaps(nodes[part]['box'], dict(zip(('lo', 'hi'), regions[0][1]['bounds']))):
            raise ValueError('Feedback must map a node to an intersecting diagnostic region')
        level = regions[0][1]['detail_level']
        channels = {'appearance': ('detail_level', 'same_render_lighting', 'too_little', 'too_much'),
                    'relief': ('relief', RELIEF_BASIS, 'less_relief', 'more_relief'),
                    'fine_relief': ('fine_relief', RELIEF_BASIS, 'less_relief', 'more_relief')}
        used, decisions, local, check_geometry, preserve_geometry = {}, {}, {}, set(), set()
        options = mapping['variants']
        if not isinstance(options, dict) or options.keys() - nodes[part]['variants']:
            raise ValueError('Feedback may prioritize only declared variants')
        for variant, hint in options.items():
            fields(hint, 'bands action channel verify_geometry')
            action = hint['action']
            bands = hint['bands']
            channel = hint.get('channel', 'appearance')
            if not isinstance(channel,str) or channel not in channels:
                raise ValueError('A feedback hint channel must be appearance, relief or fine_relief')
            allowed = ([list(pair) for pair in zip(FINE_SCALES,FINE_SCALES[1:])] if channel=='fine_relief'
                       else ([1,2],[2,4],[4,8]))
            if (action not in ('add', 'reduce') or not isinstance(bands, list) or not 1 <= len(bands) <= 3
                    or any(band not in allowed for band in bands)):
                raise ValueError('A feedback hint needs add/reduce and known block scales')
            verify_geometry = hint.get('verify_geometry', False)
            if type(verify_geometry) is not bool or (verify_geometry and
                    (channel=='appearance' or relief_scope!='node')):
                raise ValueError('Geometry confirmation requires node relief feedback')
            field, basis, less, more = channels[channel]
            desired, opposite = (less, more) if action == 'add' else (more, less)
            sources = []
            for view, region, reference_ok in regions:
                record = region.get(field, {})
                visible = not hidden_changes(region)
                if channel!='appearance' and relief_scope=='node':
                    measured = local.setdefault(view,{})
                    if field not in measured and 'status' not in measured:
                        measured.update(_node_relief(view,region,reference_ok,projected_inputs,nodes[part]['box'],
                                                     fine=channel=='fine_relief'))
                    record = measured.get(field,{})
                sources.append(dict(view=view, basis=record.get('basis'), bands=record.get('bands', []),
                                    usable=bool(reference_ok and visible and record.get('basis') == basis),
                                    geometry=regional_geometry[view].get(region['id'],{}).get('status')))
            decision, votes = view_votes(sources, bands, desired, opposite)
            usable = decision != 'advisory'
            if not multiview and channel == 'appearance':
                usable = sources[0]['usable']
            source = next((item for item in sources if item['usable']), sources[0])
            use = used.setdefault(channel, dict(basis=source['basis'], bands=source['bands'], usable=False))
            use['usable'] |= usable
            decisions[variant] = dict(status=decision, channel=channel, bands=votes)
            if decision == 'prioritized':
                preferred.setdefault(part, []).append(variant)
                if verify_geometry:
                    check_geometry.add(variant)
                if channel=='appearance' and any(r['usable'] and r['geometry'] in ('shape_equivalent','unverified')
                                                 for r in sources):
                    preserve_geometry.add(variant)
        usable = (any(row['usable'] for row in used.values()) if used else
                  any(ok and record['detail_level']['basis'] == 'same_render_lighting'
                      and not hidden_changes(record) for _, record, ok in regions))
        conflict = any(row['status'] == 'conflicting_views' for row in decisions.values())
        status = ('prioritized' if part in preferred else 'conflicting_views' if conflict else
                  'no_matching_action' if usable else 'advisory')
        result = dict(part=part, region=mapping['region'], basis=level['basis'], status=status,
                      preferred=sorted(preferred.get(part, ())), bands=level['bands'])
        if {'relief','fine_relief'} & used.keys():
            result['channels'] = used
        if local:
            result.update(relief_scope=relief_scope, node_relief=local)
        if multiview or check_geometry or preserve_geometry or 'fine_relief' in used:
            result['variant_decisions'] = decisions
        if check_geometry:
            view, measurement = next((name, row) for name, row in local.items() if 'bounds' in row)
            reference = reports[view][0]['reference_input']
            geometry_checks.setdefault(part,{})['relief'] = dict(
                bounds=measurement['bounds'],variants=check_geometry,
                reference={key:reference[key] for key in ('manifest','sha256')})
        if preserve_geometry:
            geometry_checks.setdefault(part,{})['appearance'] = dict(
                bounds=[nodes[part]['box']['lo'],nodes[part]['box']['hi']],variants=preserve_geometry)
        applied.append(result)
    binding = (dict(diagnostic_sha256s=[row['sha256'] for row in evidence['diagnostics']]) if multiview else
               dict(diagnostic_sha256=evidence['diagnostic']['sha256']))
    return preferred, dict(checkpoint_sha256=checkpoint['sha256'], evidence_sha256=evidence['sha256'],
                           mappings=applied, **binding), geometry_checks


def _node_relief(view, region, reference_ok, inputs, node, *, fine=False):
    if region.get('projection_clipped'):
        return dict(status='projection_clipped')
    if hidden_changes(region):
        return dict(status='changed_geometry_unseen')
    if not reference_ok or view not in inputs or 'projected_crop' not in region:
        return dict(status='projected_target_required')
    lo, hi = region['bounds']
    bounds = [[max(a, b) for a, b in zip(lo, node['lo'])], [min(a, b) for a, b in zip(hi, node['hi'])]]
    field = 'fine_relief' if fine else 'relief'
    return dict(bounds=bounds,**{field:node_relief(*inputs[view],region,bounds,fine=fine)})


def _checked_model(path, expected):
    if sha(path) != expected:
        protocol.error('EVIDENCE_INVALID', '用于几何复核的制作源已有变化')
    model, _ = read_master(path)
    if sha(path) != expected:
        protocol.error('EVIDENCE_INVALID', '用于几何复核的制作源已有变化')
    return model


def _confirm_geometry(workspace, checkpoint, working, feedback, checks, domains, preferred, *, readable=None):
    source = checkpoint['candidate']
    current = _checked_model(_workspace_path(workspace, source['source']), source['source_sha256'])
    targets, filtered = {}, dict(preferred)
    for mapping in feedback['mappings']:
        part = mapping['part']
        if part not in checks:
            continue
        denied = set()
        for channel,check in checks[part].items():
            options = {row['id']:row['edits'] for row in domains[part] if row['id'] in check['variants']}
            if channel=='appearance':
                effects = verify_variant_shape_preservation(working.model,current,check['bounds'],options,readable=readable)
                expected = 'shape_equivalent'
            else:
                binding = check['reference']
                key = binding['sha256']
                if key not in targets:
                    render = _render(workspace,binding)
                    targets[key] = _checked_model(render['source'],render['report']['source_sha256'])
                effects = verify_variant_geometry(working.model,current,targets[key],check['bounds'],options,readable=readable)
                expected = 'toward_target'
            for variant in sorted(check['variants']):
                effect = effects.get(variant,dict(status='variant_unavailable'))
                decision = mapping['variant_decisions'][variant]
                decision['geometry_effect'] = effect
                if effect['status']!=expected:
                    denied.add(variant)
                    decision['status'] = 'geometry_not_confirmed'
        allowed = [name for name in preferred[part] if name not in denied]
        mapping['preferred'] = sorted(allowed)
        if allowed:
            filtered[part] = allowed
        else:
            filtered.pop(part, None)
            mapping['status'] = 'no_matching_action'
    return filtered


def search_package_details(workspace, working, package, team, request):
    search = request['search']
    if isinstance(search,dict) and 'approach_repair' in search:
        from nbt_agent.authoring_approach_repair import search_approach_repair
        return search_approach_repair(working,package,team,request)
    if isinstance(search,dict) and 'worktop_relocation' in search:
        from nbt_agent.authoring_worktop_relocation import search_worktop_relocation
        return search_worktop_relocation(working,package,team,request)
    if isinstance(search, dict) and search.keys()&{'eave_repair','window_repair','profile_repair'}:
        from nbt_agent.authoring_profile_repair import search_profile_repair
        return search_profile_repair(working,package,team,request)
    if isinstance(search, dict) and 'material_repair' in search:
        from nbt_agent.authoring_material_repair import search_material_repair
        return search_material_repair(workspace,working,package,team,request)
    if isinstance(search, dict) and search.keys()&{
            'alignment_repair','missing_repair','shape_repair','reference_repair','excess_repair'}:
        from nbt_agent.authoring_alignment_repair import search_alignment_repair
        return search_alignment_repair(workspace,working,package,team,request)
    if isinstance(search, dict) and search.keys() & {'roof_repair','roof_finish'}:
        from nbt_agent.authoring_roof_repair import search_roof_repair
        return search_roof_repair(working, package, team, request)
    if isinstance(search, dict) and 'worktop_trim' in search:
        from nbt_agent.authoring_worktop_trim import search_worktop_trim
        return search_worktop_trim(working,package,team,request)
    if isinstance(search, dict) and 'worktop_step' in search:
        from nbt_agent.authoring_worktop_step import search_worktop_step
        return search_worktop_step(working,package,team,request)
    if isinstance(search, dict) and 'worktop_level' in search:
        from nbt_agent.authoring_worktop_level import search_worktop_level
        return search_worktop_level(working,package,team,request)
    if isinstance(search, dict) and 'seam_repair' in search:
        from nbt_agent.authoring_seam_repair import search_seam_repair
        return search_seam_repair(working,package,team,request)
    if isinstance(search, dict) and 'fixture_repair' in search:
        from nbt_agent.authoring_fixture_repair import search_fixture_repair
        return search_fixture_repair(working,package,team,request)
    if isinstance(search, dict) and 'stair_edit' in search:
        from nbt_agent.authoring_stair_edit import search_stair_edit
        return search_stair_edit(working,package,team,request)
    if isinstance(search, dict) and 'stair_relocation' in search:
        from nbt_agent.authoring_stair_edit import search_stair_relocation
        return search_stair_relocation(working,package,team,request)
    if isinstance(search, dict) and 'support_bridge' in search:
        from nbt_agent.authoring_support_bridge import search_support_bridge
        return search_support_bridge(working,package,team,request)
    fields(search, 'nodes hosts contacts mode allow_material_variants match_variants use_stops selection objectives compositions design_checks work_surface_checks operation_route_checks focus_visibility_checks contact_seam_checks')
    search = dict(search)
    layout_rows = []
    for kind in ('work_surface','operation_route','focus_visibility','contact_seam'):
        ids = search.pop(f'{kind}_checks',[])
        rows = {row['id']:row for row in package.get('detail_checks',[]) if kind in row}
        if (not isinstance(ids,list) or any(not isinstance(name,str) for name in ids)
                or len(set(ids))!=len(ids) or set(ids)-rows.keys()):
            raise ValueError(f'{kind}_checks must name unique checks signed by this package')
        layout_rows.extend(rows[name] for name in ids)
    model_box = dict(lo=[0,0,0],hi=[n-1 for n in working.model.size])
    layout_checks = compile_detail_checks(layout_rows,package['write_boxes'],package['read_boxes'],model_box)
    task_map = request['task_map']
    source_nodes = search['nodes']
    if not isinstance(source_nodes, list) or not 1 <= len(source_nodes) <= 12:
        raise ValueError('Expected 1 to 12 detail nodes')
    nodes = {}
    for node in source_nodes:
        fields(node, 'id box variants replace')
        part = identifier(node['id'])
        task = team['tasks'].get(task_map.get(part))
        if part in nodes or task is None:
            raise ValueError('Each unique node needs an existing execution task')
        bounds, = boxes([dict(zip(('lo', 'hi'), node['box'], strict=True))], [task['write_box']])
        variants = node['variants']
        if not isinstance(variants, list) or not 1 <= len(variants) <= 32:
            raise ValueError('A node requires 1 to 32 variants')
        option_ids = set()
        for variant in variants:
            fields(variant, ' '.join(['id', 'blocks', *sorted(GENERATED_VARIANTS)]))
            option_ids.add(identifier(variant['id']))
            if len(variant.keys() & ({'blocks'} | GENERATED_VARIANTS)) != 1 or (
                    'blocks' in variant and not isinstance(variant['blocks'], list)):
                raise ValueError('Scoped search variants need inline blocks or a supported generated component')
        nodes[part] = dict(box=bounds, variants=option_ids)
    if task_map.keys() != nodes.keys():
        raise ValueError('Task assignments must cover exactly the searched nodes')
    # The response can include diagnostic coordinates, so host access is bound to this lease's read scopes.
    grants = [task['write_box'] for task in team['tasks'].values()]
    scopes = dict(write_boxes=[[row['lo'], row['hi']] for row in grants],
                  read_boxes=[[row['lo'], row['hi']] for row in package['read_boxes']],
                  protected_boxes=[[row['lo'], row['hi']] for row in package['protected_boxes']])
    preferred, feedback, checks = (_feedback(workspace, package, team, request['feedback'], nodes)
                                   if 'feedback' in request else ({}, None, {}))
    def readable(pos):
        return any(inside(pos,box) for box in package['read_boxes'])

    validate_geometry = (partial(_confirm_geometry,workspace,team['checkpoint'],working,feedback,checks,readable=readable)
                         if checks else None)
    revisions = {key: task['revision'] for key, task in team['tasks'].items()}
    report = search_bound_details(working, dict(search, **scopes), limits=request.get('limits'),
                                  preferred=preferred, inline_block_limit=8192, check_preferred=validate_geometry,
                                  allow_fixture_anchors=False,
                                  layout_checks=layout_checks,package_id=package['id'])
    if feedback:
        check_evidence(workspace, package, team['checkpoint'], team['checkpoint']['evidence'])
    binding = [package['source_binding'], package['id'], package['revision'], team['fence']]

    def scoped_id(candidate_id):
        return protocol.fingerprint('scoped_detail_search',[binding,revisions,candidate_id,feedback])

    for candidate in report['candidates']:
        by_task = {}
        for patch in candidate['patches']:
            pos = point(patch['pos'])
            task = next(row for row in team['tasks'].values() if inside(pos, row['write_box']))
            by_task.setdefault(task['id'], []).append(patch)
        candidate['task_patches'] = by_task
        candidate['candidate_sha256'] = scoped_id(candidate['candidate_sha256'])
    selection = report.get('selection',{})
    if selection.get('strategy')=='pareto':
        for entry in selection['entries']:
            entry['candidate_sha256'] = scoped_id(entry['candidate_sha256'])
            if entry['dominated_by'] is not None:
                entry['dominated_by'] = scoped_id(entry['dominated_by'])
    return dict(report, package_id=package['id'], package_revision=package['revision'],
                task_revisions=revisions, feedback=feedback, proposal_created=False, approval_created=False)
