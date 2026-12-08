"""The chain repair runs on the leader; the counts of its run reach every node (#475)."""
import pytest

from tests.ha.cluster import create_ca, single_leader, wait_until

pytestmark = pytest.mark.ha


def test_the_counts_of_a_run_on_the_leader_reach_every_node(cluster, admin):
    leader = wait_until(lambda: single_leader(cluster.nodes), 60, 'one leader')
    follower = next(node for node in cluster.nodes if node is not leader)
    asker = admin.on(follower)
    create_ca(asker, 'HA chain repair root')

    r = asker.post('/api/v2/system/chain-repair/run')
    assert r.status_code == 200, f'{follower.name}: {r.status_code} {r.text[:500]}'
    data = r.json()['data']
    assert data['running'] is False, data
    listed = asker.get('/api/v2/cas').json()['data']
    assert data['stats'] and data['stats']['total_cas'] == len(listed) >= 1
    for node in cluster.nodes:
        shown = admin.on(node).get('/api/v2/system/chain-repair').json()['data']
        assert (shown['stats'], shown['stats_at']) == (data['stats'], data['stats_at']), node.name
