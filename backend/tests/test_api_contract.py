"""The shape check behind contracts/api: a stored key or type the server lacks fails, more on the server does not."""
import os

import pytest

from tests.api_contract import CONTRACTS, load_contract, shape_errors


@pytest.mark.parametrize('actual, stored, wrong', [
    ({'a': 'x', 'b': 1}, {'a': 'y'}, False),
    ({'a': {'cn': 'x'}}, {'a': 'CN=x'}, True),
    ({'a': 1}, {'a': 1, 'b': 2}, True),
    ({'a': [{'k': 1}, {'k': 2}]}, {'a': [{'k': 3}]}, False),
    ({'a': []}, {'a': [{'k': 3}]}, True),
    ({'a': [{'k': 'x'}]}, {'a': [{'k': 3}]}, True),
    ({'a': None}, {'a': 'x'}, True),
    ({'a': True}, {'a': 1}, True),
    ({'a': 1.5}, {'a': 2}, False),
])
def test_a_stored_answer_holds_only_what_the_server_gives(actual, stored, wrong):
    assert bool(shape_errors(actual, stored)) is wrong


def test_every_stored_answer_names_its_route():
    for name in os.listdir(CONTRACTS):
        contract = load_contract(name[:-len('.json')])
        assert contract['route'].split(' ')[0] in ('GET', 'POST', 'PUT', 'PATCH', 'DELETE') and 'response' in contract
