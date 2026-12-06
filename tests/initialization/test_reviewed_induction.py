import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from hikari.backends.mock import MockReasoningBackend
from hikari.initialization.design_review import DesignReviewOptions
from hikari.initialization.elicitation import Elicitation, IntakeInput
from hikari.initialization.guided import build_guided_workflow
from hikari.initialization.workflow_feasibility import require_candidate_workflow_review, review_candidate_workflow
from test_workflow_feasibility import assessment, plan, step

FIXTURES = Path(__file__).resolve().parents[2] / 'benchmarks' / 'synthetic' / 'reviewed_induction'


def station_extraction(request):
    if request.request_id.startswith('semantic-validation-'):
        return {'supported': True, 'outcome': 'supported', 'reasons': ['Fixture contains the scoped value.'],
                'qualifiers_preserved': True, 'misleading': False}
    assert 'induction_design_review' not in request.project_knowledge['extensions']
    fragment = request.context['evidence_fragments'][0]
    field, value, unit = (('conductance', '65', 'uS/cm') if 'conductance' in fragment['content']
                          else ('temperature', '12', 'C'))
    station = 'Pine' if 'Station Pine' in fragment['content'] else 'Cedar'
    return {'observations': [{
        'observation_id': f'{station.lower()}-{field}', 'entity_id': f'station-{station.lower()}', 'entity_label': f'Station {station}',
        'entity_type': 'station', 'attribute_id': field, 'value_json': value, 'unit': unit,
        'missing_reason': '', 'conflict_group': '', 'geographic_context_json': '',
        'evidence_fragment_ids': [fragment['fragment_id']],
    }]}


def reviewed_case(tmp_path, *, revise=True, invalid=False, unchanged=False, design_backend=None,
                  methods_provider=None, design_replay=None, objective_text=None, premature_clearance=False,
                  confirm_fields=False, review_options=None, unresolved_across_revisions=False,
                  development_suite=None, observe_request=lambda request: None,
                  extraction=station_extraction, methods_require_collection=True, evidence_route='replay',
                  scoped=False, prepare_history=None, candidate_population=None, hypothesis_strategy="predefined",
                  invalid_initial_formulation=False):
    calls = []

    def respond(request):
        observe_request(request)
        identifier = request.request_id
        if '-feasibility-' in identifier:
            if evidence_route == 'local':
                return plan(step('parse', 'document_parsing'), step('read', 'evidence_extraction', 'parse'),
                            evidence_mode='local')
            return plan(
                step('discover', 'information_discovery'), step('fetch', 'information_acquisition', 'discover'),
                step('parse', 'document_parsing', 'fetch'), step('read', 'evidence_extraction', 'parse'),
                evidence_mode=evidence_route,
            )
        if identifier.startswith('methods-'):
            calls.append('research')
            assert 'feasibility' not in request.context['brief']
            assert 'candidate' not in request.context and not request.available_tools
            return {'summary': 'Use bounded collection keyed by station and required field.',
                'domain_summary': 'Use instrument readings from dated station reports.', 'geographic_search': 'not_material',
                'collection_requirement': 'complete_rows' if methods_require_collection and not unchanged else 'single_pass_or_unspecified',
                'modules': [{
                'module_id': 'complete-records', 'purpose': 'Complete cited station rows.',
                'capabilities': (['coverage_assessment', 'information_discovery']
                                 if evidence_route != 'local' else ['evidence_extraction']),
                'inputs': ['Station report', 'Required fields'], 'outputs': ['Complete rows'],
                'failure_behavior': 'Report a shortfall after bounded searches.',
                'source_ids': [item['source_id'] for item in request.context['methods_sources']['sources']],
                'checks': [{'check_id': 'follow-up', 'scenario': 'First source omits conductance.',
                            'expected': 'Search for the missing field on the discovered station.'}],
            }]}
        if identifier.startswith('critique-'):
            calls.append('review')
            assert not request.available_tools and request.prior_reasoning_state is None
            assert any(step['capability_id'] == 'evidence_extraction' for step in request.context['compiled']['operations'])
            policy = request.context['compiled'].get('collection_policy')
            if design_replay:
                assert request.context['development_rehearsal']['stop_reason'] == ('row_quota_reached' if policy else 'single_pass')
                assert 'fixture:replay' in request.context['available_references']
            review = {'checks': [{'check_id': 'invented' if invalid else 'follow-up',
                'disposition': 'satisfied' if (policy or premature_clearance) and not unresolved_across_revisions else 'revision',
                'reason': 'Complete-row collection is configured.' if policy else 'The draft can stop after one search.',
                'references': ['fixture:replay'] if design_replay else ['policy:collection'] if policy else ['graph:compiled'],
            }]}
            scored = request.context.get('development_evaluation')
            failed = [case for case in scored['cases'] if not case['passed']] if scored else []
            if failed:
                review['counterexamples'] = [{
                    'case': case['case'], 'cause': 'The draft stops before completing the required row.',
                    'revision': 'Configure bounded complete-row follow-up.',
                } for case in failed]
            return review
        if identifier.startswith('formulation-'):
            calls.append('design')
            methods = request.context['reviewed_induction']
            assert methods['methods']['modules'][0]['module_id'] == 'complete-records'
            if methods['previous_review'] and methods['previous_review']['checks']:
                assert (methods['previous_review']['checks'][0]['disposition'] == 'revision'
                        or development_suite)
            needs_follow_up = bool(methods['previous_review']) and (not development_suite or any(
                check['code'] == 'unreached_evidence'
                for case in methods['previous_review']['development_evaluation']['cases'] for check in case['failures']))
            return {
                'formulation': {
                    'project_summary': 'Collect water-quality measurements.',
                    'scientific_objectives': ['Collect cited readings.'],
                    'target_entities': [{'entity_type': 'station',
                        'description': f'Monitoring station. Draft {calls.count("design")}.'
                        if unresolved_across_revisions else 'Monitoring station.'}],
                    'attributes': [{'attribute_id': item, 'description': item, 'json_type': ('invalid-unit-proposal' if invalid_initial_formulation and calls.count('design') == 1
                                                  else 'number'), 'required': True}
                                   for item in ('temperature', 'conductance')],
                    'evidence_requirements': ['Cite each reported measurement.'],
                    'source_categories': ['Station field reports'], 'search_terminology': ['station'],
                    'validation_requirements': ['Check measurement scope against the source.'],
                    'methodology_alternatives': [{'alternative_id': 'direct', 'description': 'Use cited readings.',
                                                  'tradeoffs': ['Limited by reported evidence.']},
                                                 {'alternative_id': 'abstain', 'description': 'Report missing values.',
                                                  'tradeoffs': ['Lower row coverage.']}],
                    'required_capabilities': (['evidence_extraction', 'entity_resolution']
                                              if evidence_route != 'local' else ['evidence_extraction']),
                },
                'collection_policy': {'max_rounds': 3, 'max_requests': 8}
                if needs_follow_up and not unchanged and not scoped else None,
            }
        if identifier.startswith('adapt-') and scoped:
            assert len(request.context['demonstrations']) == 2
            methods = request.context['reviewed_induction']
            return {
                'adaptation': {
                    'project_summary': 'Collect readings by survey type.',
                    'scientific_objective': 'Collect the cited reading for the requested survey.',
                    'entity_types': ['station'],
                    'attribute_definitions': [{'name': field, 'description': field}
                                              for field in ('temperature', 'conductance')],
                    'knowledge_assertions': [],
                    'task_variables': [{'input_path': 'survey', 'description': 'Survey type.', 'data_type': 'string'}],
                    'conditional_requirements': [], 'unresolved_requirements': [],
                    'required_capabilities': ['evidence_extraction', 'entity_resolution'],
                    'additional_capability_gaps': [],
                },
                'collection_policy': {
                    'max_rounds': 3, 'max_requests': 8, 'completion_rules': [
                        {'case_values': ['thermal'], 'required_fields': ['temperature']},
                        {'case_values': ['chemical'], 'any_of': [['conductance']]},
                    ],
                } if methods['previous_review'] else None,
            }
        if identifier.startswith(('extract-', 'semantic-validation-')):
            return extraction(request)
        return assessment()

    backend = MockReasoningBackend(respond)
    engine = Elicitation(tmp_path / 'intake', backend)
    session = engine.start(IntakeInput(project_id='stations', workflow_id='readings',
        objective=objective_text or 'Collect complete temperature and conductance rows from station reports.'))
    if scoped:
        from hikari.initialization.elicitation_models import IntakeResource

        for survey, field, value in (('thermal', 'temperature', 12), ('chemical', 'conductance', 65)):
            for role, name, content in (
                ('historical_input', f'{survey}.json', json.dumps({'survey': survey}).encode()),
                ('historical_output', f'{survey}.csv', (
                    f'{field},source_url\n{value},https://reports.example/{survey}\n'
                    if prepare_history else f'{field}\n{value}\n').encode()),
            ):
                session = engine.attach(session.session_id, IntakeResource(
                    name=name, roles=(role,), pair=survey, transfer_allowed=True,
                ), content)
        session = engine.set_example_scope(session.session_id, ('survey',), revision=session.revision)
    if prepare_history:
        prepare_history(engine, session)
    session = engine.advance(session.session_id, authorized=True)
    if confirm_fields:
        from hikari.projects.output_design import OutputDesign

        session = engine.confirm_output_design(session.session_id, OutputDesign.model_validate({
            'entity_id_column': 'station_id', 'fields': [
                {'name': field, 'data_type': 'number', 'include_source': True, 'required': True}
                for field in ('temperature', 'conductance')],
        }), revision=session.revision)
    session = engine.set_evidence_route(session.session_id, evidence_route, revision=session.revision)
    session = engine.assess_feasibility(session.session_id, authorized=True)
    output = tmp_path / 'candidate'
    outcome, _ = build_guided_workflow(
        engine, session.session_id, project_name='Synthetic stations', authorized=True,
        acknowledge_pilot_assumptions=False, output=output, backend=design_backend or backend,
        design_review_options=review_options if review_options is not None else {'max_revisions': int(revise)},
        research_provider=methods_provider,
        design_replay=design_replay,
        candidate_population=candidate_population, hypothesis_strategy=hypothesis_strategy,
        **({'development_suite': development_suite} if development_suite else {}),
    )
    return outcome.package, calls, json.loads((output / 'induction-review.json').read_text(encoding='utf-8'))


def test_review_defaults_to_five_revisions_and_stops_after_six_drafts(tmp_path):
    with pytest.raises(ValidationError):
        DesignReviewOptions(max_revisions=6)
    _, calls, trace = reviewed_case(tmp_path, review_options=DesignReviewOptions(), unresolved_across_revisions=True)
    assert trace['max_revisions'] == 5
    assert len(trace['attempts']) == calls.count('design') == calls.count('review') == 6
    assert trace['status'] == 'blocked' and trace['stop_reason'] == 'revision_limit'


def test_research_precedes_design_and_review_revises_the_compiled_candidate(tmp_path):
    package, calls, trace = reviewed_case(tmp_path)
    assert calls == ['research', 'design', 'review', 'design', 'review']
    assert trace['status'] == 'ready_for_scientist'
    assert [item['compiled']['collection_policy'] is not None for item in trace['attempts']] == [False, True]
    review = review_candidate_workflow(package)
    completion, = review["completion_rules"]
    assert completion["required_fields"] == ["temperature", "conductance"]
    assert completion["verification"]["status"] == "verified_controller"
    assert completion["verification"]["partial"]["missing"] == ["conductance"]
    assert completion["verification"]["complete"]["counts_toward_target"]
    assert require_candidate_workflow_review(package, review['digest'])
    changed = package.model_copy(update={'objective': 'An unrelated objective.'})
    with pytest.raises(ValueError, match='stale'):
        require_candidate_workflow_review(changed, review_candidate_workflow(changed)['digest'])


def test_replayed_methods_research_captures_retrieval_and_keeps_queries_public(tmp_path):
    from hikari.acquisition.models import AcquisitionBudget
    from hikari.acquisition.replay import ReplayAcquisitionProvider

    provider = ReplayAcquisitionProvider(FIXTURES / 'methods-replay.json', cache_root=tmp_path / 'methods-cache',
                                         budget=AcquisitionBudget(max_requests=4, max_results=6, max_bytes=65536))
    _, _, trace = reviewed_case(tmp_path, methods_provider=provider)
    sources = trace['research']['sources']
    assert sources[0]['status'] == 'retrieved' and len(sources[0]['content_sha256']) == 64
    assert trace['methods']['modules'][0]['source_ids'] == [sources[0]['source_id']]
    assert all('station' not in row['query'] for row in trace['research']['searches'])
    assert provider.budget.requests == 3


def test_induction_rehearses_each_draft_and_exposes_real_results_to_critique(tmp_path):
    from hikari.initialization.design_replay import DesignReplayCase

    _, _, trace = reviewed_case(tmp_path, design_replay=(DesignReplayCase(
        terminology=('station',), expected_stop_reason='row_quota_reached'), FIXTURES / 'station-replay.json'))
    assert trace['status'] == 'ready_for_scientist'
    before, after = [item['rehearsal'] for item in trace['attempts']]
    assert before['stop_reason'] == 'single_pass' and not before['matches_expectation']
    assert [value['attribute'] for value in before['draft_observations']] == ['temperature']
    assert after['stop_reason'] == 'row_quota_reached' and after['matches_expectation']
    assert after['complete_rows'] == 1 and len(after['rounds']) == 2
    assert [item['complete_rows'] for item in after['rounds']] == [0, 1]
    assert after['rounds'][1]['target_entity'] == 'Station Cedar'
    assert after['rounds'][1]['targeted_fields'] == ['conductance']


def test_method_requirement_blocks_a_positive_review_without_a_compiled_policy(tmp_path):
    package, _, trace = reviewed_case(tmp_path, revise=False, premature_clearance=True)
    assert trace['attempts'][0]['review']['checks'][0]['disposition'] == 'satisfied'
    assert 'no typed collection policy compiled' in trace['attempts'][0]['compiled']['blockers'][0]
    assert review_candidate_workflow(package)['status'] == 'blocked'


def test_provisional_design_can_rehearse_with_bounded_replay_pilot_controls(tmp_path):
    from hikari.initialization.design_replay import DesignReplayCase, rehearse_design
    from hikari.projects.models import ProjectPackage

    reviewed_case(tmp_path)
    diagnostic = json.loads((tmp_path / 'candidate' / 'candidate-attempt-2.json').read_text(encoding='utf-8'))
    package = ProjectPackage.model_validate(diagnostic['candidate'])
    package = package.model_copy(update={'extensions': {**package.extensions, 'scientific_intent': {
        **package.extensions['scientific_intent'], 'pilot_only': True,
    }}})
    report = rehearse_design(package, DesignReplayCase(terminology=('station',), expected_stop_reason='pilot_target_reached'),
        FIXTURES / 'station-replay.json', output=tmp_path / 'provisional', backend=MockReasoningBackend(station_extraction))
    assert report['matches_expectation'] and report['complete_rows'] == 1 and len(report['rounds']) == 2


def test_replay_preflight_missing_task_variable_spends_no_acquisition(tmp_path):
    from hikari.initialization.design_replay import DesignReplayCase, rehearse_design
    from hikari.projects.models import TaskVariable

    package, _, _ = reviewed_case(tmp_path)
    package = package.model_copy(update={'task_variables': (TaskVariable(variable_id='period', input_path='period',
        description='The study period.', data_type='string', required=True),)})
    report = rehearse_design(package, DesignReplayCase(terminology=('station',)), FIXTURES / 'station-replay.json',
        output=tmp_path / 'missing-parameter', backend=MockReasoningBackend(station_extraction))
    assert report['provider_requests'] == 0 and not report['supports_clearance']
    assert 'Missing required task variable: period' in report['diagnostic']


@pytest.mark.parametrize(('options', 'stop'), [({'revise': False}, 'revision_limit'),
                                               ({'invalid': True}, 'invalid_critique'),
                                               ({'unchanged': True}, 'unchanged_candidate')])
def test_exhausted_or_invalid_review_blocks_scientific_approval(tmp_path, options, stop):
    package, _, trace = reviewed_case(tmp_path, **options)
    assert trace['stop_reason'] == stop
    with pytest.raises(ValueError, match='review'):
        require_candidate_workflow_review(package, review_candidate_workflow(package)['digest'])


def test_approved_induction_uses_targeted_replay_and_enforces_complete_row_policy(tmp_path):
    from hikari.acquisition.models import AcquisitionBudget
    from hikari.acquisition.replay import ReplayAcquisitionProvider
    from hikari.application.services import ResearchApplication
    from hikari.collection.models import CollectionBudget
    from hikari.collection.service import CollectionCoordinator
    from hikari.compiler.models import ExecutionApproval, ScientificTask
    from hikari.discovery.service import DiscoveryObjective
    from hikari.initialization.guided import approve_workflow_candidate
    from hikari.persistence.database import Database
    from hikari.projects.lifecycle import PackageLifecycleRegistry

    package, _, trace = reviewed_case(tmp_path)
    registry = PackageLifecycleRegistry(Database(tmp_path / 'lifecycle.sqlite3'))
    review = review_candidate_workflow(package)
    approve_workflow_candidate(registry, package, actor='synthetic-scientist',
        rationale='Confirm both required fields and collection limits.', workflow_review_digest=review['digest'])
    first = 'https://station.example/temperature'
    second = 'https://station.example/conductance'
    corpus = FIXTURES / 'station-replay.json'

    app = ResearchApplication(tmp_path / 'execution', extraction_backend=MockReasoningBackend(station_extraction),
                              lifecycle_registry=registry)
    provider = ReplayAcquisitionProvider(corpus, cache_root=tmp_path / 'replay-cache',
                                         budget=AcquisitionBudget(max_requests=8, max_results=20, max_bytes=32000))
    task = ScientificTask(task_id='cedar-survey', objective=package.objective, parameters={})
    objective = DiscoveryObjective(scientific_need=task.objective, terminology=('station',))
    with pytest.raises(ValueError, match='complete-row collection'):
        app.execute_discovery(package, task, provider=provider, objective=objective,
                              run_id='one-shot', approval=ExecutionApproval.APPROVED)
    coordinator = CollectionCoordinator(app)
    with pytest.raises(ValueError, match='reviewed complete-row collection round and request limits'):
        coordinator.start(package, task, provider=provider, objective=objective, collection_id='too-many-rounds',
            approval=ExecutionApproval.APPROVED, budget=CollectionBudget(max_rounds=4, max_follow_up_objectives=3,
              max_reasoning_calls=6, max_tool_calls=0, max_acquisition_requests=8), row_quota=1)
    result = coordinator.start(package, task, provider=provider, objective=objective, collection_id='cedar-survey',
        approval=ExecutionApproval.APPROVED, budget=CollectionBudget(max_rounds=3, max_follow_up_objectives=3, max_reasoning_calls=6,
          max_tool_calls=0, max_acquisition_requests=8), row_quota=1)
    assert result.stop_reason == 'row_quota_reached'
    assert result.row_quota_progress.complete_rows == 1
    assert len(result.rounds) == 2
    assert result.rounds[1].queries[0] == 'Station Cedar conductance official report'
    assert [item.acquired_source_uris for item in result.rounds] == [(first,), (second,)]
    assert all(item.artifact_ids for item in result.rounds)
    observations = []
    for item in result.rounds:
        for observation_id in item.observation_ids:
            lineage = app.repository.reconstruct_lineage(observation_id)
            assert lineage.evidence_fragment_ids and lineage.artifact_ids
            assert app.review.status(observation_id).value == 'draft'
            app.review.accept(observation_id, reviewer_id='synthetic-scientist', rationale='Checked the source report.')
            observation = app.repository.get_observation(observation_id)
            observations.append({'attribute': observation.attribute_id, 'value': observation.value, 'unit': observation.unit,
                'observation_id': observation_id, 'evidence_fragment_ids': lineage.evidence_fragment_ids,
                'artifact_ids': lineage.artifact_ids, 'review_status': app.review.status(observation_id).value})
    (tmp_path / 'synthetic-result.json').write_text(json.dumps({
        'reasoning_backend': trace['research_call']['backend'], 'stop_reason': result.stop_reason,
        'complete_rows': result.row_quota_progress.complete_rows, 'acquisition_requests': result.acquisition_requests,
        'rounds': [{'queries': item.queries, 'sources': item.acquired_source_uris,
                    'follow_up_gaps': [gap.model_dump(mode='json') for gap in item.coverage_report.gaps]}
                   for item in result.rounds],
        'induction': {'status': trace['status'], 'policy_after_revision': review['collection_policy'],
                      'draft_checks': [item['review']['checks'] for item in trace['attempts']]},
        'observations': observations,
    }, indent=2), encoding='utf-8')


def test_guided_design_receives_reviewed_quotes_after_feasibility_revision(tmp_path):
    import hashlib

    from hikari.demonstrations.source_linking import link_prepared_sources
    from hikari.demonstrations.source_preparation import write_source_packet
    from hikari.demonstrations.sources import load_source_packet
    from hikari.workbench.browser.source_reviews import prepare_intake_source_packets

    quote = 'The station recorded 12 degrees.'

    def prepare(engine, session):
        corpus = prepare_intake_source_packets(engine, session)
        for folder in corpus.iterdir():
            packet = load_source_packet(folder)
            assert packet is not None
            source, = packet.sources
            if not source.cited_uri.endswith('/thermal'):
                continue
            snapshot = folder / 'evidence' / 'review.txt'
            snapshot.write_text(quote, encoding='utf-8')
            write_source_packet(folder, packet.model_copy(update={'sources': (source.model_copy(update={
                'snapshot_path': 'review.txt', 'content_hash': hashlib.sha256(snapshot.read_bytes()).hexdigest(),
            }),)}))

        def link(request):
            claim, = request.context['claims']
            segment, = request.context['segments']
            return {'links': [{'claim_id': claim['claim_id'], 'source_id': segment['source_id'],
                'segment_id': segment['segment_id'], 'supporting_quote': quote, 'relationship_status': 'supported'}]}

        result = link_prepared_sources(corpus, tmp_path, MockReasoningBackend(link))
        assert result.verified_link_count == 1

    def verify(request):
        if request.request_id.startswith('adapt-'):
            thermal = next(item for item in request.context['demonstrations'] if item['input']['survey'] == 'thermal')
            evidence = thermal['historical_source_evidence']
            assert evidence['operational_readiness']['status'] == 'ready'
            assert evidence['claims'][0]['verified_evidence'][0]['supporting_quote'] == quote

    package, _, _ = reviewed_case(tmp_path, scoped=True, prepare_history=prepare, observe_request=verify)
    assert package.extensions['scientific_intent']['historical_evidence_sha256']



def test_guided_retry_receives_rejected_formulation_and_original_schema_path(tmp_path):
    design_requests = []

    def observe(request):
        if request.request_id.startswith("formulation-"):
            design_requests.append(request)

    _, calls, trace = reviewed_case(
        tmp_path, invalid_initial_formulation=True, observe_request=observe,
    )
    assert calls.count("design") == 2
    assert trace["attempts"][0]["design_error"]
    retry = design_requests[1].context["reviewed_induction"]
    rejected = retry["previous_candidate_proposals"]["formulation"]["formulation"]
    assert rejected["attributes"][0]["json_type"] == "invalid-unit-proposal"
    assert any(
        diagnostic["configuration_field"] == "formulation.attributes.0.json_type"
        and "invalid-unit-proposal" in diagnostic["message"]
        for diagnostic in retry["previous_review"]["technical_diagnostics"]
    )


def test_guided_multi_field_single_pass_does_not_require_complete_row_policy(tmp_path):
    package, calls, trace = reviewed_case(
        tmp_path, confirm_fields=True, methods_require_collection=False,
        unchanged=True, premature_clearance=True, revise=False,
    )
    assert package.collection_policy is None
    assert calls.count("design") == 1
    assert trace["status"] == "ready_for_scientist"
