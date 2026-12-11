from evaluation.dataset import CASES, DOCUMENTS
from evaluation.runner import retrieval_metrics, run_evaluation


def test_dataset_is_labeled_and_referentially_valid():
    assert len(CASES) == 50
    assert len({case['id'] for case in CASES}) == 50
    valid = {item['id'] for item in DOCUMENTS}
    required = {'id', 'question', 'authorized_workspace', 'expected_relevant_documents',
                'expected_relevant_chunks', 'expected_answer_facts', 'expected_refusal',
                'expected_citation_references', 'category'}
    for case in CASES:
        assert required <= case.keys()
        assert case['question'] and case['category']
        assert set(case['expected_relevant_chunks']) <= valid
        assert set(case['expected_citation_references']) <= set(case['expected_relevant_chunks'])


def test_metric_denominators_and_empty_retrieval():
    empty = retrieval_metrics([], [1])
    assert all(value == 0 for value in empty.values())
    result = retrieval_metrics([2, 1], [1])
    assert result['precision_at_1'] == 0
    assert result['precision_at_3'] == 1 / 3
    assert result['recall_at_3'] == 1
    assert result['reciprocal_rank'] == 1 / 2


def test_runner_exposes_citation_identity_limitations_and_isolation():
    result = run_evaluation()
    assert result['summary']['case_count'] == 50
    assert result['summary']['cross_workspace_leakage_count'] == 0
    by_id = {case['id']: case for case in result['cases']}
    assert by_id['CO04']['retrieved'][0] == 7
    assert by_id['CI02']['mock_response_refusal']
    assert by_id['CI03']['mock_response_refusal']
    # A valid marker on an unsupported claim still passes identity validation.
    assert by_id['CI04']['cited_chunk_ids'] == [1]
    assert not by_id['CI04']['mock_response_refusal']
    assert by_id['WS01']['leakage_count'] == 0
