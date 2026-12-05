import hashlib
import json

import pytest
from pydantic import ValidationError

from hikari.backends.mock import MockReasoningBackend
from hikari.initialization.counterexamples import DevelopmentSuite, evaluate_development_suite, load_development_suite
from hikari.initialization.development_probes import discover_development_counterexamples, load_development_probes
from hikari.projects.loader import package_digest
from test_reviewed_induction import FIXTURES, reviewed_case, station_extraction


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
        if rows := result.get('observations'):
            if rows[0]['entity_label'] == 'Station Pine':
                rows[0].update(attribute_id='conductance', value_json='65', unit='uS/cm')
        assert 'synthetic-review-001' not in request.model_dump_json()
        return result

    report = discover_development_counterexamples(candidate, baseline, _manifest(tmp_path, payload), corpus,
                                                    output=output, backend=MockReasoningBackend(false_positive))

    assert report['admitted_probes'] == ['pine-abstention']
    assert report['baseline_evaluation']['passed_cases'] == 1
    assert report['decisions'][0]['failures'] == [{'code': 'expected_abstention', 'attribute': 'conductance'}]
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
