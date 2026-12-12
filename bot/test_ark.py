import pytest

from kernel.ark import check_public, pairs


@pytest.mark.parametrize('name', ['/local/file', 'D:/dev/local', '<workspace>/cache', '~/work'])
def test_local_ark_references_are_not_publishable(name):
    with pytest.raises(ValueError, match='machine-local'):
        check_public({'items': [{'locator': name}]})
    check_public({'items': [{'locator': 'evidence/file'}]})


def test_pair_inventory_does_not_match_by_basename():
    with pytest.raises(ValueError, match='unpaired'):
        pairs(['a/x-ceg.json', 'b/x-decisions.json'])
