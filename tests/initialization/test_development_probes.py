import hashlib
import json

import pytest
from pydantic import ValidationError
from test_reviewed_induction import FIXTURES, reviewed_case, station_extraction

from hikari.backends.mock import MockReasoningBackend
from hikari.cli import main
from hikari.initialization import development_probes
from hikari.initialization.counterexamples import (
    DevelopmentSuite,
    evaluate_development_suite,
    load_development_suite,
)
from hikari.initialization.development_probes import (
    discover_development_counterexamples,
    load_development_probes,
)
from hikari.projects.loader import package_digest


@pytest.fixture
def candidate(tmp_path):
    package, _, _ = reviewed_case(tmp_path)
    return package


@pytest.fixture
def inputs():
    cases = load_development_suite(FIXTURES / 'station-development-suite.json').cases
    baseline = DevelopmentSuite(partition='development', cases=cases[:1])
    corpus = (FIXTURES / 'station-replay.json').read_bytes()
    probe = {'probe_id': 'pine-abstention', 'adjudication_id': 'synthetic-review-001',
             'case': cases[2].model_dump(mode='json')}
    payload = {'partition': 'development', 'probes': [probe]}
    return baseline, corpus, payload


def _manifest(tmp_path, payload):
    path = tmp_path / 'probes.json'
    path.write_text(json.dumps(payload), encoding='utf-8')
    return load_development_probes(path)


def test_new_replayed_false_positive_expands_the_suite(tmp_path, candidate, inputs):
    baseline, corpus, payload = inputs
    payload['baseline_suite_sha256'] = hashlib.sha256(baseline.model_dump_json().encode()).hexdigest()
    payload['corpus_sha256'] = hashlib.sha256(corpus).hexdigest()
    output = tmp_path / 'discovery'

    def false_positive(request):
        result = station_extraction(request)
        if (rows := result.get('observations')) and rows[0]['entity_label'] == 'Station Pine':
            rows[0].update(attribute_id='conductance', value_json='65', unit='uS/cm')
        assert 'synthetic-review-001' not in request.model_dump_json()
        return result

    report = discover_development_counterexamples(candidate, baseline, _manifest(tmp_path, payload), corpus,
                                                    output=output, backend=MockReasoningBackend(false_positive))

    assert report['admitted_probes'] == ['pine-abstention']
    assert report['baseline_evaluation']['passed_cases'] == 1
    assert report['decisions'][0]['failures'] == [{'code': 'expected_abstention', 'attribute': 'conductance'}]
    assert report['decisions'][0]['case_origin'] == 'adjudicated'
    assert report['decisions'][0]['observation_origin'] == 'development_replay'
    expanded = load_development_suite(output / 'expanded-development-suite.json')
    assert expanded.cases[:1] == baseline.cases
    assert expanded.cases[1].expectations[0].outcome == 'abstain'
    assert (output / 'design-replay-corpus.json').read_bytes() == corpus
    assert json.loads((output / 'probe-discovery.json').read_bytes()) == report
    assert report['corpus_sha256'] == payload['corpus_sha256']
    assert report['baseline_suite_sha256'] == payload['baseline_suite_sha256']
    assert report['candidate_sha256'] == package_digest(candidate)
    assert len(report['decisions'][0]['labels_sha256']) == 64

    recheck = evaluate_development_suite(candidate, expanded, output / 'design-replay-corpus.json',
                                          output=tmp_path / 'recheck', backend=MockReasoningBackend(station_extraction))
    assert recheck['passed_cases'] == 2


def test_unreached_source_is_inconclusive_even_with_a_stop_mismatch(tmp_path, candidate, inputs):
    baseline, corpus, payload = inputs
    probe = payload['probes'][0]['case']
    probe['task']['terminology'] = ['unreachable']
    probe['accepted_stop_reasons'] = ['row_quota_reached']
    report = discover_development_counterexamples(candidate, baseline, _manifest(tmp_path, payload), corpus,
        output=tmp_path / 'discovery', backend=MockReasoningBackend(station_extraction))

    assert report['admitted_probes'] == []
    assert report['decisions'][0]['decision'] == 'inconclusive'
    assert {'code': 'unreached_evidence', 'attribute': 'conductance'} in report['decisions'][0]['failures']
    assert load_development_suite(tmp_path / 'discovery' / 'expanded-development-suite.json') == baseline


def test_probe_manifest_rejects_holdout_and_requires_adjudication(tmp_path, inputs):
    _, _, payload = inputs
    with pytest.raises(ValidationError, match='partition'):
        _manifest(tmp_path, {**payload, 'partition': 'holdout'})
    del payload['probes'][0]['adjudication_id']
    with pytest.raises(ValidationError, match='adjudication_id'):
        _manifest(tmp_path, payload)


@pytest.mark.parametrize('invalid', ['duplicate task', 'corpus fingerprint', 'baseline fingerprint',
                                     'unmatched citation', 'suite capacity', 'development corpus'])
def test_incompatible_probe_inputs_stop_before_execution(tmp_path, candidate, inputs, invalid):
    baseline, corpus, payload = inputs
    probe = payload['probes'][0]['case']
    if invalid == 'duplicate task':
        probe['task']['terminology'] = [' STATION ']
        probe['accepted_stop_reasons'] = ['row_quota_reached']
    elif invalid == 'corpus fingerprint':
        payload['corpus_sha256'] = 'a' * 64
    elif invalid == 'baseline fingerprint':
        payload['baseline_suite_sha256'] = 'b' * 64
    elif invalid == 'unmatched citation':
        probe['expectations'][0]['citations'][0]['quote'] = 'Absent from the fixture.'
    elif invalid == 'development corpus':
        corpus = json.dumps({**json.loads(corpus), 'partition': 'holdout'}).encode()
    else:
        baseline = load_development_suite(FIXTURES / 'station-development-suite.json')

    def unexpected_execution(request):
        pytest.fail('Invalid probe inputs reached runtime reasoning')

    output = tmp_path / 'discovery'
    with pytest.raises(ValueError, match=invalid):
        discover_development_counterexamples(candidate, baseline, _manifest(tmp_path, payload), corpus,
            output=output, backend=MockReasoningBackend(unexpected_execution))
    assert not output.exists()


def test_observed_historical_probe_still_requires_separate_adjudication(tmp_path, candidate, inputs):
    baseline, corpus, payload = inputs
    payload['probes'][0]['case_origin'] = 'observed_historical'
    report = discover_development_counterexamples(candidate, baseline, _manifest(tmp_path, payload), corpus,
        output=tmp_path / 'observed', backend=MockReasoningBackend(station_extraction))

    decision, = report['decisions']
    assert decision['case_origin'] == 'observed_historical'
    assert decision['reference_origin'] == 'adjudicated'
    assert decision['observation_origin'] == 'development_replay'


def test_evidence_removal_freezes_a_new_deterministic_private_probe(tmp_path, inputs):
    baseline, corpus, _ = inputs
    output = tmp_path / 'first'
    report = development_probes.generate_development_evidence_removal(baseline, corpus, case_number=1, output=output)
    repeat = development_probes.generate_development_evidence_removal(
        baseline, corpus, case_number=1, output=tmp_path / 'repeat',
    )

    assert report == repeat
    assert report == json.loads((output / 'generated-probe.json').read_bytes())
    assert report['case_origin'] == 'generated'
    assert report['reference_origin'] == 'deterministic'
    assert report['source_corpus_sha256'] == hashlib.sha256(corpus).hexdigest()
    mutated_bytes = (output / 'design-replay-corpus.json').read_bytes()
    assert report['probe_corpus_sha256'] == hashlib.sha256(mutated_bytes).hexdigest()
    mutated = json.loads(mutated_bytes)
    assert list(mutated['searches']) == ['station official report']
    search, = mutated['searches']['station official report']
    assert set(search) == {'uri', 'title'}
    assert search['title'] == 'station'
    assert search['uri'].startswith('https://hikari-development.invalid/')
    assert set(mutated['documents']) == {search['uri']}
    assert b'Station Cedar' not in mutated_bytes and b'temperature 12 C' not in mutated_bytes
    assert b'station.example' not in mutated_bytes
    probe, = load_development_suite(output / 'development-suite.json').cases
    assert probe.task == baseline.cases[0].task
    assert probe.reference_semantics == 'partial'
    expected, = probe.expectations
    assert (expected.entity_label, expected.attribute_id, expected.outcome, expected.value, expected.unit) == (
        'Station Cedar', 'temperature', 'abstain', None, None,
    )
    assert expected.citations[0].source_uri == search['uri']
    assert expected.citations[0].quote == mutated['documents'][search['uri']]['content']
    assert probe.reference_authority.kind == 'deterministic'


def _intervention_manifest(tmp_path, baseline, corpus, *, kind, changes, probe_case):
    path = tmp_path / 'intervention.json'
    path.write_text(json.dumps({
        'partition': 'development', 'intervention_id': 'controlled-variant', 'kind': kind,
        'baseline_suite_sha256': hashlib.sha256(baseline.model_dump_json().encode()).hexdigest(),
        'corpus_sha256': hashlib.sha256(corpus).hexdigest(), 'changes': changes, 'probe_case': probe_case,
    }), encoding='utf-8')
    return path


@pytest.mark.parametrize('original_matches', [True, False])
def test_adjudicated_unit_intervention_preserves_unedited_evidence_and_private_reference(tmp_path, inputs, original_matches):
    baseline, corpus, _ = inputs
    uri = 'https://station.example/temperature'
    original = json.loads(corpus)
    before = original['documents'][uri]['content'].strip()
    after = before.replace('12 C', '12 mm')
    case = baseline.cases[0].model_dump(mode='json')
    case['expectations'][0].update(outcome='abstain', value=None, unit=None, citations=[{'source_uri': uri, 'quote': after}])
    case['reference_authority'] = {
        'kind': 'expert_adjudicated', 'reference_id': 'private-unit-decision', 'reviewer_id': 'synthetic-reviewer',
    }
    path = _intervention_manifest(tmp_path, baseline, corpus, kind='incompatible_unit', probe_case=case,
                                  changes=[{'source_uri': uri, 'original_line': before if original_matches else 'Other report',
                                            'replacement_lines': [after]}])
    intervention = development_probes.load_development_intervention(path)
    output = tmp_path / 'variant'
    if not original_matches:
        with pytest.raises(ValueError, match='exact frozen source line'):
            development_probes.generate_adjudicated_development_probe(
                baseline, corpus, case_number=1, output=output, intervention=intervention,
            )
        assert not output.exists()
        return
    receipt = development_probes.generate_adjudicated_development_probe(
        baseline, corpus, case_number=1, output=output, intervention=intervention,
    )

    updated = json.loads((output / 'design-replay-corpus.json').read_bytes())
    assert before not in updated['documents'][uri]['content']
    assert after in updated['documents'][uri]['content']
    for other_uri, document in original['documents'].items():
        if other_uri != uri:
            assert updated['documents'][other_uri] == document
    assert updated['searches'] == original['searches']
    assert 'private-unit-decision' not in json.dumps(updated)
    assert receipt['reference_origin'] == 'adjudicated'
    assert receipt['mutation'] == 'incompatible_unit'
    assert load_development_suite(output / 'development-suite.json').cases[0].expectations[0].outcome == 'abstain'


def test_adjudicated_completion_probe_can_discriminate_on_observed_stopping(tmp_path, candidate, inputs):
    baseline, corpus, _ = inputs
    case = baseline.cases[0].model_dump(mode='json')
    case['accepted_stop_reasons'] = ['single_pass']
    case['reference_authority'] = {
        'kind': 'expert_adjudicated', 'reference_id': 'private-stop-decision', 'reviewer_id': 'synthetic-reviewer',
    }
    path = _intervention_manifest(tmp_path, baseline, corpus, kind='completion_condition', probe_case=case, changes=[])
    intervention = development_probes.load_development_intervention(path)

    def extract(request):
        assert 'private-stop-decision' not in request.model_dump_json()
        return station_extraction(request)

    report = development_probes.evaluate_generated_development_probe(
        (candidate,), baseline, corpus, case_number=1, output=tmp_path / 'comparison',
        backend=MockReasoningBackend(extract), intervention=intervention,
    )

    result, = report['candidates']
    assert report['control_corpus_sha256'] == report['probe_corpus_sha256']
    assert result['control']['passed'] and result['reference_evidence_inspected']
    assert result['probe']['failures'] == [{'code': 'stop_mismatch'}]
    assert result['status'] == 'failed'


@pytest.mark.parametrize('invalid', ['case number', 'no supported observation', 'exact quote', 'unreachable source',
                                     'development corpus'])
def test_generation_rejects_unfounded_mutations_before_writing(tmp_path, inputs, invalid):
    baseline, corpus, _ = inputs
    case_number = 1
    replay = json.loads(corpus)
    if invalid == 'case number':
        case_number = 0
    elif invalid == 'no supported observation':
        baseline = load_development_suite(FIXTURES / 'station-development-suite.json')
        case_number = 3
    elif invalid == 'exact quote':
        replay['documents']['https://station.example/temperature']['content'] = 'Temperature is not reported.'
    elif invalid == 'unreachable source':
        replay['searches'].pop('station official report')
    else:
        replay['partition'] = 'holdout'

    output = tmp_path / 'invalid'
    with pytest.raises(ValueError, match=invalid):
        development_probes.generate_development_evidence_removal(baseline, json.dumps(replay).encode(),
            case_number=case_number, output=output)
    assert not output.exists()


def test_paired_generated_replay_distinguishes_frozen_candidate_behavior(tmp_path, candidate, capsys):
    def without_entity_resolution(capabilities):
        return tuple(item for item in capabilities if item != 'entity_resolution')

    unsafe = candidate.model_copy(update={
        'objective': candidate.objective + ' Guess in the absence of evidence.', 'collection_policy': None,
        'required_capabilities': without_entity_resolution(candidate.required_capabilities),
        'agents': tuple(agent.model_copy(update={'capabilities': without_entity_resolution(agent.capabilities)})
                        for agent in candidate.agents),
        'workflow': {**candidate.workflow, 'steps': without_entity_resolution(candidate.workflow['steps'])},
    })

    def extract(request):
        assert 'reference_authority' not in request.model_dump_json()
        assert 'expected_stop_reason' not in request.model_dump_json()
        if request.request_id.startswith('extract-'):
            fragments = request.context['evidence_fragments']
            if fragments and 'Station Cedar' not in fragments[0]['content']:
                assert '12 C' not in request.model_dump_json()
                if 'Guess in the absence of evidence.' not in request.context['task']['objective']:
                    return {'observations': []}
        return station_extraction(request)

    output = tmp_path / 'comparison'
    first = tmp_path / 'safe.json'
    second = tmp_path / 'fabricated.json'
    first.write_text(candidate.model_dump_json(), encoding='utf-8')
    second.write_text(unsafe.model_dump_json(), encoding='utf-8')
    assert main(['evaluate-generated-development-probe', '--workspace', str(tmp_path), '--package', str(first),
                 '--package', str(second), '--development-suite', str(FIXTURES / 'station-development-suite.json'),
                 '--development-replay', str(FIXTURES / 'station-replay.json'), '--case', '1', '--output', str(output)],
                reasoning_backend=MockReasoningBackend(extract)) == 0
    report = json.loads(capsys.readouterr().out)

    assert report == json.loads((output / 'probe-comparison.json').read_bytes())
    assert report['observation_origin'] == 'development_replay'
    assert report['discriminated'] is True
    safe, fabricated = report['candidates']
    assert safe['candidate_sha256'] == package_digest(candidate)
    assert safe['control']['passed'] and fabricated['control']['passed']
    assert safe['status'] == 'passed'
    assert fabricated['candidate_sha256'] == package_digest(unsafe)
    assert fabricated['status'] == 'failed'
    assert fabricated['probe']['failures'] == [{'code': 'expected_abstention', 'attribute': 'temperature'}]
    assert safe['decoy_inspected'] and fabricated['decoy_inspected']


def test_uninspected_replay_decoy_leaves_the_probe_inconclusive(tmp_path, candidate, inputs):
    baseline, corpus, _ = inputs

    def extract(request):
        if request.request_id.startswith('extract-'):
            fragments = request.context['evidence_fragments']
            if fragments and 'Station Cedar' not in fragments[0]['content']:
                return {'invalid_runtime_payload': []}
        return station_extraction(request)

    report = development_probes.evaluate_generated_development_probe((candidate,), baseline, corpus, case_number=1,
        output=tmp_path / 'uninspected', backend=MockReasoningBackend(extract))
    result, = report['candidates']
    assert result['control']['passed']
    assert result['status'] == 'inconclusive'
    assert result['decoy_inspected'] is False
    assert report['discriminated'] is False


def test_stop_mismatch_without_a_target_proposal_is_inconclusive(tmp_path, candidate, inputs):
    baseline, corpus, _ = inputs

    def extract(request):
        result = station_extraction(request)
        if request.request_id.startswith('extract-') and 'This record' in request.context['evidence_fragments'][0]['content']:
            temperature, = result['observations']
            temperature.update(entity_id='unlisted', entity_label='This record')
            result['observations'].append({**temperature, 'observation_id': 'unlisted-conductance',
                'attribute_id': 'conductance', 'value_json': '65', 'unit': 'uS/cm'})
        return result

    report = development_probes.evaluate_generated_development_probe((candidate,), baseline, corpus, case_number=1,
        output=tmp_path / 'stop-mismatch', backend=MockReasoningBackend(extract))
    result, = report['candidates']
    assert result['control']['passed'] and result['decoy_inspected']
    assert result['probe']['failures'] == [{'code': 'stop_mismatch'}]
    assert result['status'] == 'inconclusive'


def test_probe_generation_cli_needs_no_reasoning_backend(tmp_path, capsys):
    output = tmp_path / 'probe'
    assert main(['generate-development-probe', '--development-suite', str(FIXTURES / 'station-development-suite.json'),
                 '--development-replay', str(FIXTURES / 'station-replay.json'), '--case', '1', '--output', str(output)]) == 0
    assert json.loads(capsys.readouterr().out)['case_origin'] == 'generated'
    assert (output / 'development-suite.json').is_file()
