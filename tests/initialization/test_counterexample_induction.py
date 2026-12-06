import json

import pytest
from pydantic import ValidationError
from test_reviewed_induction import FIXTURES, reviewed_case, station_extraction

from hikari.backends.mock import MockReasoningBackend
from hikari.initialization.counterexamples import (
    DevelopmentSuite,
    evaluate_development_suite,
)
from hikari.initialization.design_replay import validate_replay
from hikari.initialization.workflow_feasibility import (
    require_candidate_workflow_review,
    review_candidate_workflow,
)
from hikari.projects.loader import load_project_package


def suite():
    return DevelopmentSuite.model_validate_json((FIXTURES / 'station-development-suite.json').read_text(encoding='utf-8'))


@pytest.mark.parametrize('evidence_route', ['replay', 'live'])
def test_development_gate_revises_and_reruns_the_whole_suite(tmp_path, evidence_route):
    seen = []
    package, _, trace = reviewed_case(tmp_path, premature_clearance=True,
        development_suite=(suite(), FIXTURES / 'station-replay.json'), observe_request=seen.append,
        methods_require_collection=False, evidence_route=evidence_route)

    assert trace['status'] == 'ready_for_scientist'
    assert review_candidate_workflow(package)['evidence_mode'] == evidence_route
    before, after = [item['development_evaluation'] for item in trace['attempts']]
    assert trace['attempts'][0]['review']['checks'][0]['disposition'] == 'satisfied'
    # The single-pass run supports temperature. Conductance still needs follow-up.
    assert [item['case'] for item in trace['attempts'][0]['review']['counterexamples']] == [2]
    assert [case['passed'] for case in before['cases']] == [True, False, True]
    assert [item['code'] for item in before['cases'][1]['failures']] == ['unreached_evidence', 'stop_mismatch']
    assert after['passed_cases'] == 3 and after['supports_clearance']
    assert [case['rounds'] for case in after['cases'][:2]] == [2, 2]
    candidate = tmp_path / 'candidate'
    detail = json.loads((candidate / 'development-2' / 'case-2' / 'evaluation.json').read_text(encoding='utf-8'))
    assert detail['checks'][0]['observations'][0]['value'] == 65
    assert detail['checks'][0]['observations'][0]['citations'][0]['source_uri'] == 'https://station.example/conductance'
    outgoing = '\n'.join(request.model_dump_json() for request in seen
                         if request.request_id.startswith(('formulation-', 'methods-', 'critique-')))
    assert 'unreached_evidence' in outgoing
    assert 'https://station.example/conductance' not in outgoing
    assert 'temperature 12 C' not in outgoing
    assert '"value":65' not in outgoing
    assert 'stop_mismatch' in outgoing
    assert require_candidate_workflow_review(package, review_candidate_workflow(package)['digest'])


def test_wrong_value_and_a_false_positive_block_clearance(tmp_path):
    def wrong_extraction(request):
        proposal = station_extraction(request)
        if 'observations' in proposal:
            row = proposal['observations'][0]
            row['value_json'] = '999'
            if row['entity_label'] == 'Station Pine':
                proposal['observations'].append({**row, 'observation_id': 'pine-unreported',
                    'attribute_id': 'conductance', 'unit': 'uS/cm'})
        return proposal

    package, _, trace = reviewed_case(tmp_path, revise=False, premature_clearance=True, methods_require_collection=False,
        development_suite=(suite(), FIXTURES / 'station-replay.json'), extraction=wrong_extraction)
    assert trace['status'] == 'blocked'
    assert not trace['attempts'][0]['compiled']['blockers']
    cases = trace['attempts'][0]['development_evaluation']['cases']
    assert cases[0]['failures'] == [{'attribute': 'temperature', 'code': 'value_or_unit_mismatch'}]
    assert cases[2]['failures'] == [{'attribute': 'conductance', 'code': 'expected_abstention'}]
    with pytest.raises(ValueError):
        require_candidate_workflow_review(package, review_candidate_workflow(package)['digest'])
    with pytest.raises(ValidationError):
        load_project_package(tmp_path / 'candidate' / 'candidate-attempt-1.json')


@pytest.mark.parametrize('second_repeat,eligible,coverage,completion,technical', [
    ('incomplete', True, 0.5, 0.5, 0), ('contradicts_reference', False, 0.5, 1, 0),
    ('technical_failure', True, 1, 0.5, 0.5),
])
def test_repeated_replay_separates_incomplete_scientific_and_technical_outcomes(
    tmp_path, second_repeat, eligible, coverage, completion, technical,
):
    corpus = FIXTURES / 'station-replay.json'
    package, _, _ = reviewed_case(tmp_path / 'build', premature_clearance=True, methods_require_collection=False,
                                  development_suite=(suite(), corpus))
    payload = suite().model_dump(mode='json')
    payload['cases'] = payload['cases'][:1]
    payload['evaluation'] = {'execution_replicates': 2}
    calls = 0

    def extraction(request):
        nonlocal calls
        result = station_extraction(request)
        if request.request_id.startswith('extract-') and 'temperature' in result['observations'][0]['observation_id']:
            calls += 1
            if calls == 2 and second_repeat == 'incomplete':
                return {'observations': []}
            if calls == 2 and second_repeat == 'technical_failure':
                raise TimeoutError('Simulated execution timeout')
            if calls == 2:
                result['observations'][0]['value_json'] = '999'
        return result

    cases = DevelopmentSuite.model_validate_json(json.dumps(payload))
    output = tmp_path / 'evaluation'
    evaluation = evaluate_development_suite(package, cases, corpus, output=output, backend=MockReasoningBackend(extraction))
    assert not evaluation['supports_clearance']
    score = evaluation['scientific_evaluation']
    assert score['supports_selection'] is eligible
    assert score['integrity_failure_rate'] == (0 if eligible else 0.5)
    assert score['correct_coverage'] == coverage
    assert score['completion_rate'] == completion
    assert score['technical_failure_rate'] == technical
    assert score['unstable_cases'] == [1]
    assert score['cost']['reasoning_calls'] >= 2
    assert (output / 'case-1/replicate-2/evaluation.json').is_file()


def test_absent_evidence_does_not_pass_an_abstention_check(tmp_path):
    cases = suite()
    _, _, trace = reviewed_case(tmp_path, premature_clearance=True, development_suite=(
        cases.model_copy(update={'cases': (*cases.cases[:2], cases.cases[2].model_copy(update={
            'task': cases.cases[2].task.model_copy(update={'terminology': ('unreachable',)}),
        }))}), FIXTURES / 'station-replay.json'), methods_require_collection=False)
    evaluation = trace['attempts'][1]['development_evaluation']
    assert evaluation['passed_cases'] == 2 and trace['status'] == 'blocked'
    assert evaluation['cases'][2]['failures'] == [{'attribute': 'conductance', 'code': 'unreached_evidence'}]
    assert evaluation['cases'][2]['reasoning_calls'] == 0


def test_expected_citation_is_checked_locally_and_private_labels_are_not_forwarded(tmp_path):
    cases = suite().model_dump(mode='json')
    cases['cases'] = cases['cases'][:1]
    checks = cases['cases'][0]['expectations']
    checks[0]['citations'][0]['quote'] = 'private-reference-only-quote'
    checks.append({**checks[0], 'attribute_id': 'private-reference-only-field', 'value': 906714})
    seen = []
    _, _, trace = reviewed_case(tmp_path, revise=False, premature_clearance=True, methods_require_collection=False,
        development_suite=(DevelopmentSuite.model_validate_json(json.dumps(cases)), FIXTURES / 'station-replay.json'),
        observe_request=seen.append)
    assert trace['status'] == 'blocked'
    assert trace['attempts'][0]['development_evaluation']['cases'][0]['failures'] == [
        {'attribute': 'temperature', 'code': 'citation_mismatch'}, {'code': 'missing_workflow_field'}]
    for request in seen:
        assert 'private-reference-only' not in request.model_dump_json()
        assert '906714' not in request.model_dump_json()


def test_development_suite_rejects_other_partitions():
    with pytest.raises(ValidationError):
        DevelopmentSuite.model_validate({**suite().model_dump(), 'partition': 'holdout'})


def test_development_replay_rejects_invalid_tables_before_running():
    with pytest.raises(ValueError, match='searches table'):
        validate_replay(b'{"searches":[]}')


def test_design_replay_rejects_marked_holdout_corpus():
    with pytest.raises(ValueError, match="development corpus"):
        validate_replay(b'{"partition":"holdout","searches":{},"documents":{}}')


def test_frozen_development_replay_rejects_an_untyped_reference_blob():
    with pytest.raises(ValueError, match="recognized search and document tables"):
        validate_replay(b'{"holdout_records":[]}', strict_shape=True)


def test_new_failure_on_a_previously_passing_case_is_recorded_as_regression(tmp_path):
    cases = suite()
    _, _, trace = reviewed_case(tmp_path, premature_clearance=True, development_suite=(
        cases.model_copy(update={'cases': (*cases.cases[:2], cases.cases[2].model_copy(update={
            'accepted_stop_reasons': ('single_pass',),
        }))}), FIXTURES / 'station-replay.json'), methods_require_collection=False)
    evaluation = trace['attempts'][1]['development_evaluation']
    assert trace['status'] == 'blocked'
    assert evaluation['regressions'] == [3]
    assert evaluation['cases'][2]['failures'] == [{'code': 'stop_mismatch'}]


@pytest.mark.parametrize("semantics,clears", [("partial", True), ("exact", False)])
def test_reference_completeness_controls_unlisted_observations(tmp_path, semantics, clears):
    # The Pine report contains an unlisted temperature and explicitly states
    # that conductance was not measured, which is the adjudicated expectation.
    case = suite().cases[2].model_dump(mode='json')
    case['reference_semantics'] = semantics
    cases = DevelopmentSuite.model_validate_json(json.dumps({'partition': 'development', 'cases': [case]}))
    _, _, trace = reviewed_case(
        tmp_path, revise=False, premature_clearance=True, methods_require_collection=False,
        development_suite=(cases, FIXTURES / 'station-replay.json'),
    )
    record = trace['attempts'][0]['development_evaluation']
    assert record['supports_clearance'] is clears
    detail = json.loads((tmp_path / 'candidate/development-1/case-1/evaluation.json').read_text(encoding='utf-8'))
    if not clears:
        assert record['cases'][0]['failures'] == [{'code': 'unexpected_observation'}]
        assert len(detail['unlisted_observations']) == 1
        assert detail['unassessed_observations'] == []
    else:
        assert detail['unlisted_observations'] == []
        assert len(detail['unassessed_observations']) == 1


@pytest.mark.parametrize('criterion,unit,clears', [
    ({'kind': 'set_valued', 'options': [{'value': 53.6, 'unit': 'F'}, {'value': 12, 'unit': 'C'}]}, None, True),
    ({'kind': 'set_valued', 'options': [{'value': 12, 'unit': 'F'}, {'value': 53.6, 'unit': 'C'}]}, None, False),
    ({'kind': 'constraint_based', 'minimum': 11, 'maximum': 12}, 'C', True),
    ({'kind': 'constraint_based', 'minimum': 13}, 'C', False),
    ({'kind': 'constraint_based', 'maximum': 12}, 'F', False),
])
def test_development_scores_referenced_alternatives_and_constraints(tmp_path, criterion, unit, clears):
    cases = suite().model_dump(mode='json')
    case = cases['cases'][0]
    case['expectations'][0].update(value=criterion, unit=unit)
    case['reference_authority'] = {
        'kind': 'expert_adjudicated', 'reference_id': 'private-adjudication-73', 'reviewer_id': 'scientist-1',
    }
    cases = DevelopmentSuite.model_validate_json(json.dumps(cases))
    requests = []
    _, _, trace = reviewed_case(
        tmp_path, premature_clearance=True, methods_require_collection=False,
        development_suite=(cases, FIXTURES / 'station-replay.json'), observe_request=requests.append,
    )
    score = trace['attempts'][1]['development_evaluation']['cases'][0]
    assert score['passed'] is clears
    assert score['failures'] == ([] if clears else [{'attribute': 'temperature', 'code': 'value_or_unit_mismatch'}])
    detail = json.loads((tmp_path / 'candidate/development-2/case-1/evaluation.json').read_text(encoding='utf-8'))
    assert detail['reference_authority'] == case['reference_authority']
    assert all('private-adjudication-73' not in request.model_dump_json() for request in requests)


@pytest.mark.parametrize('value,authority', [
    ({'kind': 'constraint_based'}, {'kind': 'deterministic', 'reference_id': 'numeric-specification'}),
    ({'kind': 'constraint_based', 'minimum': 13, 'maximum': 12}, {'kind': 'deterministic', 'reference_id': 'spec'}),
    ({'kind': 'set_valued', 'options': [{'value': 12, 'unit': 'C'}]}, None),
    (12, {'kind': 'expert_adjudicated', 'reference_id': 'decision-without-expert'}),
])
def test_development_rejects_invalid_open_world_references(value, authority):
    case = suite().cases[0].model_dump(mode='json')
    case['expectations'][0]['value'] = value
    if isinstance(value, dict) and value['kind'] == 'set_valued':
        case['expectations'][0]['unit'] = None
    if authority is not None:
        case['reference_authority'] = authority
    with pytest.raises(ValidationError):
        DevelopmentSuite.model_validate_json(json.dumps({'partition': 'development', 'cases': [case]}))
