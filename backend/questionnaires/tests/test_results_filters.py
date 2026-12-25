import pytest
from django.urls import reverse
from django.utils import timezone

from groups.models import Group
from questionnaires.models import Questionnaire, ResponseSet
from users.models import User


@pytest.fixture
def t0_rows(db):
    q = Questionnaire.objects.create(title='Battery', assessment_type='PSYCHOMETRIC')
    g4 = Group.objects.create(name='Filter Test G4', description='')
    g1 = Group.objects.create(name='Filter Test G1', description='')
    specs = [('ali.khan', 'Ali Khan', g4), ('sara.b', 'Sara Baig', g4), ('omar', 'Omar Z', g1), ('noor', 'Noor Unassigned', None)]
    # 12 more in Group 1 so the unfiltered list spans two pages.
    specs += [(f'u{i}', f'User {i}', g1) for i in range(12)]
    for username, full_name, group in specs:
        u = User.objects.create_user(username=username, email=f'{username}@test.com', password='pw12345678',
                                     full_name=full_name, group=group)
        ResponseSet.objects.create(user=u, questionnaire=q, milestone='SIGNUP', status='COMPLETED',
                                   completed_at=timezone.now())


def _get(client, **params):
    return client.get(reverse('admin_t0_list'), params).data


@pytest.mark.django_db
def test_unfiltered_count_spans_pages(admin_client, t0_rows):
    data = _get(admin_client)
    assert data['count'] == 16
    assert len(data['results']) == 10 and data['next']


@pytest.mark.django_db
def test_group_filter_counts_across_all_pages(admin_client, t0_rows):
    data = _get(admin_client, group='Filter Test G4')
    assert data['count'] == 2
    assert {r['username'] for r in data['results']} == {'ali.khan', 'sara.b'}
    assert _get(admin_client, group='Filter Test G1')['count'] == 13
    assert _get(admin_client, group='All')['count'] == 16


@pytest.mark.django_db
def test_unassigned_group_filter(admin_client, t0_rows):
    data = _get(admin_client, group='Unassigned')
    assert [r['username'] for r in data['results']] == ['noor']


@pytest.mark.django_db
def test_search_matches_name_username_and_email(admin_client, t0_rows):
    assert _get(admin_client, search='baig')['count'] == 1           # full name
    assert _get(admin_client, search='ali.k')['count'] == 1          # username
    assert _get(admin_client, search='omar@test')['count'] == 1      # email
    assert _get(admin_client, search='khan', group='Filter Test G1')['count'] == 0
